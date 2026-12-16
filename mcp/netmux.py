# Vendored from directionallyai/backend packages/api/assets/setup/local_vm.py at 0866d87 (host side of RVVM -netmux).
# Only Mux, MuxSocket, EgressPolicy and VMError are used here; keep in sync by hand for now.
"""Host a local RISC-V guest (RVVM `-netmux`) inside this process and talk to it over its stdin/stdout.

DEV, UNATTESTED. The guest runs the same worker the TEE does, but nothing proves what code it runs; the trust
boundary is this machine plus the egress policy below.

The VM process has no listener and opens no host sockets. Everything crosses one pipe as frames
(u32 big-endian length N, then u8 type, u32 stream id, payload; N counts type+id+payload):

  1 HELLO    both     u8 version.            2 OPEN_IN  host->vm  u16 guest port (ids 1..0x7FFFFFFF)
  3 OPEN_OUT vm->host u8 4, ip4, u16 port (ids have the top bit)
  4 DATA     both     bytes (<= 65536); stream 0 is the guest console
  5 CREDIT   both     u32: the receiver of DATA allows that many more bytes (each direction starts at 65536)
  6 FIN      both     half close          7 RESET both  abort / refuse
  8 DNS_Q    vm->host id = handle, raw DNS query     9 DNS_R host->vm id = handle, raw DNS reply

The guest's only way out is `EgressPolicy`: a name allow-list. DNS is answered here (allowed names only, from this
host's resolver), and a guest connection is proxied only to an address that was just resolved for an allowed name
and port. There is no guest DNS, UDP or ICMP on the host network.

Rules this file keeps: the reader thread never writes to the VM (one writer thread owns stdin, so a VM that stops
reading cannot wedge the reader); nothing from the guest is buffered beyond its credit; secrets are never logged.
"""
import collections
import hashlib
import ipaddress
import os
import platform
import queue
import socket
import struct
import subprocess
import threading
import time
import zlib

HELLO, OPEN_IN, OPEN_OUT, DATA, CREDIT, FIN, RESET, DNS_Q, DNS_R = range(1, 10)
WINDOW = 65536
CHUNK = 16384
CONSOLE_KEEP = 256 * 1024
STDERR_KEEP = 64 * 1024
MAX_GUEST_STREAMS = 32
WORKER_PORT = 8700
READY_MARKER = b"warm worker ready"
RVVM_NAME = "rvvm.exe" if os.name == "nt" else "rvvm"
UNTESTED_ENV = "DIRECTIONALLY_LOCAL_VM_UNTESTED"  # "1": install an emulator build nobody has booted the guest on


class VMError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------------
# DNS: tiny, only what a guest resolver asks
# ---------------------------------------------------------------------------------------------------------

def parse_dns_question(packet):
    """(id, flags, qname lowercase without trailing dot, qtype, qclass, end_of_question) or None."""
    if len(packet) < 17:
        return None
    ident, flags, qd = struct.unpack(">HHH", packet[:6])
    if flags & 0x8000 or qd != 1:  # a response, or not exactly one question
        return None
    labels, pos = [], 12
    while True:
        if pos >= len(packet):
            return None
        n = packet[pos]
        if n == 0:
            pos += 1
            break
        if n & 0xC0 or pos + 1 + n > len(packet):
            return None
        labels.append(packet[pos + 1:pos + 1 + n].decode("ascii", "replace").lower())
        pos += 1 + n
    if pos + 4 > len(packet):
        return None
    qtype, qclass = struct.unpack(">HH", packet[pos:pos + 4])
    return ident, flags, ".".join(labels), qtype, qclass, pos + 4


def dns_reply(packet, question, rcode, addresses=(), ttl=60):
    ident, flags, _name, qtype, _qclass, end = question
    answers = b"".join(b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, ttl, 4) + socket.inet_aton(a) for a in addresses)
    rd = flags & 0x0100
    head = struct.pack(">HHHHHH", ident, 0x8000 | rd | 0x0080 | rcode, 1, len(addresses), 0, 0)
    return head + packet[12:end] + answers


ANY = "*"  # as a name: any host; as a port: any port


class EgressPolicy:
    """What the guest may reach: `allow` maps a host name to the set of TCP ports it may use. The name `*` matches any
    host and the port `*` any port, so `{"*": {"*"}}` with `allow_private=True` is "no filter at all".

    A name is answered (A records only, from `resolver`) and its addresses are remembered for `ttl` seconds; a
    guest connection is proxied only to a remembered address on an allowed port. Anything else is refused.
    `allow_private=False` drops loopback/private/link-local answers, so an allowed name cannot be turned into
    an attack on this machine's network (DNS rebinding). `static` maps (ip, port) -> (host, port) for tests."""

    def __init__(self, allow=None, resolver=None, allow_private=False, ttl=600, static=None, connect_timeout=10,
                 connector=None):
        self.allow = {name.lower().rstrip("."): set(ports) for name, ports in (allow or {}).items()}
        self.resolver = resolver or self._system_resolver
        self.allow_private = allow_private
        self.ttl = ttl
        self.static = dict(static or {})
        self.connect_timeout = connect_timeout
        self.connector = connector or (lambda ip, port: socket.create_connection((ip, port), connect_timeout))
        self._ips = {}  # ip -> (ports, expiry)
        self._lock = threading.Lock()
        self.denied = collections.deque(maxlen=50)  # what was refused, for diagnostics (names and addresses only)

    def permit(self, name, ports):
        """Allow `name` on `ports`, in addition to what is already allowed."""
        with self._lock:
            self.allow.setdefault(name.lower().rstrip("."), set()).update(ports)

    def _ports_for(self, name):
        """The ports allowed for `name` (its own entry together with the `*` entry), or None if neither exists."""
        own, wild = self.allow.get(name), self.allow.get(ANY)
        if own is None and wild is None:
            return None
        return set(own or ()) | set(wild or ())

    @staticmethod
    def _system_resolver(name):
        infos = socket.getaddrinfo(name, None, socket.AF_INET, socket.SOCK_STREAM)
        return sorted({info[4][0] for info in infos})

    def _usable(self, ip):
        if self.allow_private:
            return True
        address = ipaddress.ip_address(ip)
        return address.is_global

    def dns(self, packet):
        """Raw reply for a raw query, or None to stay silent."""
        question = parse_dns_question(packet)
        if question is None:
            return None
        _ident, _flags, name, qtype, qclass, _end = question
        if qclass != 1:
            return dns_reply(packet, question, 4)  # NOTIMP
        with self._lock:
            ports = self._ports_for(name)
        if ports is None:
            self.denied.append(("dns", name))
            return dns_reply(packet, question, 3)  # NXDOMAIN
        if qtype != 1:  # AAAA and the rest: the name exists, has no such records
            return dns_reply(packet, question, 0)
        try:
            ips = [ip for ip in self.resolver(name) if self._usable(ip)]
        except OSError:
            return dns_reply(packet, question, 2)  # SERVFAIL
        if not ips:
            return dns_reply(packet, question, 3)
        expiry = time.monotonic() + self.ttl
        with self._lock:
            for ip in ips:
                self._ips[ip] = (ports, expiry)
        return dns_reply(packet, question, 0, ips)

    def connect(self, ip, port):
        """A connected socket to proxy to, or None to refuse."""
        if (ip, port) in self.static:
            return socket.create_connection(self.static[(ip, port)], self.connect_timeout)
        now = time.monotonic()
        with self._lock:
            ports, expiry = self._ips.get(ip, (set(), 0))
            wild = self.allow.get(ANY, ())
        if ANY in wild and (port in wild or ANY in wild) and self._usable(ip):
            return self.connector(ip, port)  # `*` on any port: also a literal address the guest never resolved by name
        if now > expiry or not (port in ports or ANY in ports):
            self.denied.append(("tcp", f"{ip}:{port}"))
            return None
        return self.connector(ip, port)


# ---------------------------------------------------------------------------------------------------------
# Streams and the mux
# ---------------------------------------------------------------------------------------------------------

class _Stream:
    def __init__(self, mux, sid):
        self.mux, self.id = mux, sid
        self.cv = threading.Condition()
        self.buf = bytearray()   # received, not yet consumed (never more than WINDOW: that is the credit we gave)
        self.fin = self.reset = False
        self.send_credit = WINDOW
        self.local_closed = False


class MuxSocket:
    """A guest stream as a blocking socket-like object: sendall, recv, settimeout, shutdown_write, close."""

    def __init__(self, stream):
        self._s = stream
        self._timeout = None

    def settimeout(self, timeout):
        self._timeout = timeout

    def sendall(self, data):
        s = self._s
        view = memoryview(data)
        for off in range(0, len(view), CHUNK):
            chunk = bytes(view[off:off + CHUNK])
            deadline = None if self._timeout is None else time.monotonic() + self._timeout
            with s.cv:
                while s.send_credit < len(chunk) and not s.reset and not s.mux.dead:
                    wait = None if deadline is None else deadline - time.monotonic()
                    if wait is not None and wait <= 0:
                        raise socket.timeout("timed out sending to the guest")
                    s.cv.wait(wait if wait is None else min(wait, 1.0))
                if s.reset or s.mux.dead:
                    raise ConnectionResetError("the guest stream was reset")
                s.send_credit -= len(chunk)
            s.mux._send(DATA, s.id, chunk)

    def recv(self, n):
        s = self._s
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        with s.cv:
            while not s.buf and not s.fin and not s.reset and not s.mux.dead:
                wait = None if deadline is None else deadline - time.monotonic()
                if wait is not None and wait <= 0:
                    raise socket.timeout("timed out waiting for the guest")
                s.cv.wait(wait if wait is None else min(wait, 1.0))
            if s.buf:
                data = bytes(s.buf[:n])
                del s.buf[:len(data)]
            elif s.reset or s.mux.dead:
                raise ConnectionResetError("the guest stream was reset")
            else:
                return b""
        s.mux._send(CREDIT, s.id, struct.pack(">I", len(data)))  # room for more, now that it is consumed
        return data

    def shutdown_write(self):
        if not self._s.local_closed:
            self._s.local_closed = True
            self._s.mux._send(FIN, self._s.id)

    def close(self):
        s = self._s
        if not s.reset and not s.mux.dead and not (s.fin and s.local_closed):
            s.mux._send(RESET, s.id)
        s.mux._forget(s)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Mux:
    """The VM process and its framed channel. `console_sink(bytes)` sees the guest console as it arrives."""

    def __init__(self, argv, policy=None, console_sink=None, env=None):
        self.policy = policy or EgressPolicy()
        self.console_sink = console_sink
        self.console = bytearray()
        self.stderr = bytearray()
        self.hello = threading.Event()
        self.dead = False
        self.exit_reason = None
        self._streams = {}
        self._lock = threading.Lock()
        self._next_id = 1
        self._out = queue.Queue()
        self._console_cv = threading.Condition()
        self._proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      bufsize=0, env=env, start_new_session=True)
        for target in (self._write_loop, self._read_loop, self._stderr_loop):
            threading.Thread(target=target, daemon=True).start()

    # -- plumbing

    def _send(self, kind, sid, payload=b""):
        if not self.dead:
            self._out.put(struct.pack(">IBI", len(payload) + 5, kind, sid) + payload)

    def _write_loop(self):
        try:
            while True:
                frame = self._out.get()
                if frame is None:
                    return
                self._proc.stdin.write(frame)
        except (BrokenPipeError, ValueError, OSError):
            self._die("the VM stopped reading")

    def _exact(self, n):
        out = bytearray()
        while len(out) < n:
            chunk = self._proc.stdout.read(n - len(out))
            if not chunk:
                raise EOFError
            out.extend(chunk)
        return bytes(out)

    def _read_loop(self):
        try:
            while True:
                (length,) = struct.unpack(">I", self._exact(4))
                if length < 5 or length > 65536 + 5:
                    raise VMError(f"bad frame length {length}")
                body = self._exact(length)
                kind, sid = body[0], struct.unpack(">I", body[1:5])[0]
                self._frame(kind, sid, body[5:])
        except (EOFError, OSError, VMError) as exc:
            self._die(f"the VM closed its channel ({exc})" if str(exc) else "the VM exited")

    def _stderr_loop(self):
        try:
            for chunk in iter(lambda: self._proc.stderr.read(4096), b""):
                self.stderr.extend(chunk)
                del self.stderr[:-STDERR_KEEP]
        except (OSError, ValueError):
            pass

    def _die(self, reason):
        with self._lock:
            if self.dead:
                return
            self.dead, self.exit_reason = True, reason
            streams = list(self._streams.values())
        self._out.put(None)
        for s in streams:
            with s.cv:
                s.cv.notify_all()
        with self._console_cv:
            self._console_cv.notify_all()
        self.hello.set()

    def _frame(self, kind, sid, payload):
        if kind == HELLO:
            self.hello.set()
        elif kind == DATA and sid == 0:
            with self._console_cv:
                self.console.extend(payload)
                del self.console[:-CONSOLE_KEEP]
                self._console_cv.notify_all()
            if self.console_sink:
                try:
                    self.console_sink(payload)
                except Exception:  # noqa: BLE001 - a broken sink must not stop the channel
                    pass
        elif kind == OPEN_OUT:
            self._open_out(sid, payload)
        elif kind == DNS_Q:
            threading.Thread(target=self._answer_dns, args=(sid, payload), daemon=True).start()
        else:
            s = self._streams.get(sid)
            if s is None:
                return
            with s.cv:
                if kind == DATA:
                    s.buf.extend(payload)
                elif kind == FIN:
                    s.fin = True
                elif kind == RESET:
                    s.reset = True
                elif kind == CREDIT and len(payload) == 4:
                    s.send_credit += struct.unpack(">I", payload)[0]
                s.cv.notify_all()

    def _forget(self, s):
        with self._lock:
            self._streams.pop(s.id, None)

    # -- DNS and guest-initiated connections (the egress policy decides both)

    def _answer_dns(self, handle, query):
        try:
            reply = self.policy.dns(query)
        except Exception:  # noqa: BLE001 - never answer from a half-state
            reply = None
        if reply:
            self._send(DNS_R, handle, reply)

    def _open_out(self, sid, payload):
        if len(payload) < 7 or payload[0] != 4:
            self._send(RESET, sid)
            return
        ip, port = socket.inet_ntoa(payload[1:5]), struct.unpack(">H", payload[5:7])[0]
        with self._lock:
            guest_streams = sum(1 for k in self._streams if k & 0x80000000)
            if guest_streams >= MAX_GUEST_STREAMS:
                self._send(RESET, sid)
                return
            s = self._streams[sid] = _Stream(self, sid)
        threading.Thread(target=self._proxy, args=(s, ip, port), daemon=True).start()

    def _proxy(self, s, ip, port):
        try:
            target = self.policy.connect(ip, port)
        except OSError:
            target = None
        if target is None:
            self._send(RESET, s.id)
            self._forget(s)
            return
        sock = MuxSocket(s)

        def up():  # guest -> real
            try:
                while True:
                    data = sock.recv(CHUNK)
                    if not data:
                        try:
                            target.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        return
                    target.sendall(data)
            except OSError:
                pass
            finally:
                try:
                    target.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        threading.Thread(target=up, daemon=True).start()
        try:
            while True:
                data = target.recv(CHUNK)
                if not data:
                    sock.shutdown_write()
                    break
                sock.sendall(data)
        except OSError:
            self._send(RESET, s.id)
        finally:
            # leave the stream open for the guest's remaining data; once both sides are done it is forgotten
            def reap():
                with s.cv:
                    s.cv.wait_for(lambda: (s.fin and s.local_closed) or s.reset or self.dead, 120)
                try:
                    target.close()
                except OSError:
                    pass
                self._forget(s)
            threading.Thread(target=reap, daemon=True).start()

    # -- host-initiated connections into the guest

    def open(self, port):
        """A MuxSocket to a TCP port inside the guest."""
        if self.dead:
            raise VMError(f"the VM is not running: {self.exit_reason}")
        with self._lock:
            sid = self._next_id
            self._next_id = self._next_id % 0x7FFFFFFF + 1
            s = self._streams[sid] = _Stream(self, sid)
        self._send(OPEN_IN, sid, struct.pack(">H", port))
        return MuxSocket(s)

    def wait_console(self, marker, timeout):
        """True once `marker` has appeared on the guest console (a later call finds it too, within CONSOLE_KEEP)."""
        deadline = time.monotonic() + timeout
        with self._console_cv:
            while marker not in self.console:
                left = deadline - time.monotonic()
                if self.dead or left <= 0:
                    return False
                self._console_cv.wait(min(left, 1.0))
        return True

    def close(self, grace=5):
        self.dead = True
        self._out.put(None)
        try:
            self._proc.stdin.close()  # EOF on the control channel makes RVVM exit
        except (OSError, ValueError):
            pass
        try:
            self._proc.wait(grace)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
        for pipe in (self._proc.stdout, self._proc.stderr):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass


# ---------------------------------------------------------------------------------------------------------
# The VM: configuration, lazy start, one worker request
# ---------------------------------------------------------------------------------------------------------

class VMConfig:
    """Where the pieces are. `directory` holds `rvvm`, `fw_jump.bin`, `Image`, `rootfs.erofs` unless overridden."""

    def __init__(self, directory=None, rvvm=None, firmware=None, kernel=None, rootfs=None, memory_mib=1536,
                 harts=1, extra_cmdline="", boot_timeout=120):
        d = directory or ""
        self.rvvm = rvvm or os.path.join(d, RVVM_NAME)
        self.firmware = firmware or os.path.join(d, "fw_jump.bin")
        self.kernel = kernel or os.path.join(d, "Image")
        self.rootfs = rootfs or os.path.join(d, "rootfs.erofs")
        self.memory_mib = memory_mib
        self.harts = harts
        self.extra_cmdline = extra_cmdline
        self.boot_timeout = boot_timeout

    def argv(self):
        cmdline = (f"console=ttyS0 earlycon=sbi root=/dev/nvme0n1 rootfstype=erofs ro init=/usr/sbin/rvvm-init "
                   f"now={int(time.time())} loglevel=6 {self.extra_cmdline}").strip()
        return [self.rvvm, self.firmware, "-k", self.kernel, "-i", self.rootfs, "-m", f"{self.memory_mib}M",
                "-ro", "-s", str(self.harts), "-nogui", "-netmux", "-cmdline", cmdline]

    def missing(self):
        return [p for p in (self.rvvm, self.firmware, self.kernel, self.rootfs) if not os.path.isfile(p)]


class LocalVM:
    """Starts the guest on first use (and again if it died), and hands out worker connections."""

    def __init__(self, config, policy=None, console_sink=None, worker_port=WORKER_PORT):
        self.config, self.policy, self.console_sink, self.worker_port = config, policy, console_sink, worker_port
        self._mux = None
        self._lock = threading.Lock()
        self.boot_seconds = None

    def ensure_started(self):
        with self._lock:
            if self._mux is not None and not self._mux.dead:
                return self._mux
            if self._mux is not None:
                self._mux.close(1)
                self._mux = None
            missing = self.config.missing()
            if missing:
                raise VMError("the local VM is not installed: missing " + ", ".join(missing))
            started = time.monotonic()
            mux = Mux(self.config.argv(), self.policy, self.console_sink)
            try:
                if not mux.hello.wait(30) or mux.dead:
                    raise VMError(f"the VM did not start: {mux.exit_reason or 'no HELLO'}; "
                                  f"{bytes(mux.stderr[-300:]).decode(errors='replace')}")
                if not mux.wait_console(READY_MARKER, self.config.boot_timeout):
                    raise VMError("the guest did not report its worker ready; console tail: "
                                  + bytes(mux.console[-400:]).decode(errors="replace"))
            except BaseException:
                mux.close(1)
                raise
            self.boot_seconds = round(time.monotonic() - started, 2)
            self._mux = mux
            return mux

    def connect(self):
        """A MuxSocket to the worker; the VM is started if needed."""
        return self.ensure_started().open(self.worker_port)

    def close(self):
        with self._lock:
            if self._mux is not None:
                self._mux.close()
                self._mux = None


# ---------------------------------------------------------------------------------------------------------
# Getting the image: every file is hashed while it downloads, and only a file that matches is put in place.
# Nothing re-hashes at run time (that costs ~1.6 s for the rootfs on every start).
# ---------------------------------------------------------------------------------------------------------

def _decompressor(kind):
    import bz2
    import lzma
    if kind == "xz":
        return lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    if kind == "bz2":
        return bz2.BZ2Decompressor()
    if kind == "gzip":
        return zlib.decompressobj(16 + zlib.MAX_WBITS)
    raise VMError(f"unsupported compression {kind!r} (xz, gzip and bz2 are in Python's standard library)")


def _expand(decompressor, kind, data, step=1 << 20):
    """Yield the output for `data` in pieces of at most `step` bytes, so a small input cannot balloon in memory."""
    try:
        if kind == "gzip":
            yield decompressor.decompress(data, step)
            while decompressor.unconsumed_tail:
                yield decompressor.decompress(decompressor.unconsumed_tail, step)
        else:
            yield decompressor.decompress(data, step)
            while not decompressor.needs_input and not decompressor.eof:
                yield decompressor.decompress(b"", step)
    except (EOFError, OSError, ValueError, zlib.error) as exc:  # trailing data after the stream, or a corrupt stream
        raise VMError(f"bad {kind} data: {exc}") from exc


def download_image(directory, files, opener=None, progress=None, max_expand=4 << 30):
    """Fetch `files` into `directory`. Each entry maps a name to `(url, sha256)` for a file used as downloaded, or to
    `{"url", "sha256", "compression": "xz"|"gzip"|"bz2", "sha256_out", "size"}` for a compressed download that is
    decompressed here, once, so what boots is plain and starts at full speed.

    A file is streamed to a .part file, hashed as it arrives, and renamed into place only if the digest matches; for a
    compressed one both the download (`sha256`) and the result (`sha256_out`) must match, and the output may not grow
    past `size` (or `max_expand`), so a small hostile download cannot fill the disk. A mismatch deletes it and raises
    VMError, leaving any earlier good copy alone. Executables (rvvm) get mode 0755. Returns the names written."""
    import urllib.request
    opener = opener or urllib.request.urlopen
    os.makedirs(directory, exist_ok=True)
    written = []
    for name, spec in files.items():
        if os.sep in name or name.startswith("."):
            raise VMError(f"refusing to write {name!r} outside the image directory")
        if isinstance(spec, dict):
            url, want = spec["url"], spec["sha256"]
            kind, want_out, limit = spec.get("compression"), spec.get("sha256_out"), min(int(spec.get("size") or max_expand), max_expand)
            if kind and not want_out:
                raise VMError(f"{name}: a compressed download needs sha256_out, the hash of what it unpacks to")
        else:
            (url, want), kind, want_out, limit = spec, None, None, None
        target = os.path.join(directory, name)
        part = target + f".part-{os.getpid()}"
        digest_in, digest_out = hashlib.sha256(), hashlib.sha256()
        decompressor = _decompressor(kind) if kind else None
        produced = 0
        try:
            with opener(url) as response, open(part, "wb") as handle:
                for block in iter(lambda: response.read(1 << 20), b""):
                    digest_in.update(block)
                    if progress:
                        progress(name, len(block))
                    if decompressor is None:
                        handle.write(block)
                        continue
                    for chunk in _expand(decompressor, kind, block):
                        produced += len(chunk)
                        if produced > limit:
                            raise VMError(f"{name} expands past {limit} bytes; discarded")
                        digest_out.update(chunk)
                        handle.write(chunk)
                if decompressor is not None:
                    if kind == "gzip":
                        tail = decompressor.flush()
                        produced += len(tail)
                        digest_out.update(tail)
                        handle.write(tail)
                    if not decompressor.eof:
                        raise VMError(f"{name} is a truncated {kind} download; discarded")
                    if decompressor.unused_data:  # bytes after the end of the stream are never silently dropped
                        raise VMError(f"{name} has data after the end of its {kind} stream; discarded")
            if digest_in.hexdigest() != want.lower():
                raise VMError(f"{name} downloaded from {url} does not match its expected SHA-256; discarded")
            if decompressor is not None and digest_out.hexdigest() != want_out.lower():
                raise VMError(f"{name} unpacked from {url} does not match its expected SHA-256; discarded")
            os.chmod(part, 0o755 if name == RVVM_NAME else 0o644)
            os.replace(part, target)
            written.append(name)
        finally:
            try:
                os.remove(part)
            except OSError:
                pass
    return written


# ---------------------------------------------------------------------------------------------------------
# What to install on this host. The guest files (firmware, kernel, root filesystem) are riscv64 and the same for every
# host; the emulator is native code, so the manifest carries one `rvvm` entry per host and this picks ours.
# ---------------------------------------------------------------------------------------------------------

def host_key(system=None, machine=None):
    """"linux-x86_64", "linux-arm64", "macos-arm64", "macos-x86_64" or "windows-x86_64" for this machine."""
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    os_name = {"linux": "linux", "darwin": "macos", "windows": "windows"}.get(system)
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "x64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if not os_name or not arch:
        raise VMError(f"no local VM build for {platform.system()} on {platform.machine()}")
    return f"{os_name}-{arch}"


def plan_from_manifest(manifest, host=None, url_for=None, allow_untested=None):
    """The `files` argument of download_image for `manifest` (version 2, see rootfs/make-manifest.py in
    local-vm-worker). `url_for(sha256)` names where one file's bytes come from. The emulator is the entry for
    `host`; a host with no entry, or one nobody has booted the guest on (unless allowed), is refused, never given
    another host's binary."""
    if not isinstance(manifest, dict) or manifest.get("version") != 2:
        raise VMError("unsupported local VM manifest")
    host = host or host_key()
    allow_untested = os.environ.get(UNTESTED_ENV, "").strip() == "1" if allow_untested is None else allow_untested
    entry = (manifest.get("rvvm") or {}).get(host)
    if not entry:
        raise VMError(f"this release has no emulator for {host} (it has: {', '.join(sorted(manifest.get('rvvm') or {})) or 'none'})")
    if not entry.get("tested") and not allow_untested:
        raise VMError(f"the {host} emulator has not been tested with the guest; set {UNTESTED_ENV}=1 to install it anyway")
    files = {RVVM_NAME: {"url": url_for(entry["sha256"]), "sha256": entry["sha256"]}}
    for name, spec in sorted((manifest.get("files") or {}).items()):
        if spec.get("compression"):
            files[name] = {"url": url_for(spec["sha256"]), "sha256": spec["sha256"], "compression": spec["compression"],
                           "sha256_out": spec["sha256_out"], "size": spec.get("size_out")}
        else:
            files[name] = (url_for(spec["sha256"]), spec["sha256"])
    return files
