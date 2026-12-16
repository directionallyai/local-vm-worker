#!/usr/bin/env python3
"""lvx: an MCP server (stdio, stdlib only) that runs commands in local RISC-V guests under RVVM.

DEV, UNATTESTED. Tools:
  login()                         the machines this server offers and how to use each
  exec(machine, argv, ...)        run argv (no shell unless argv asks for one) in that machine

Machines:
  session    one guest that stays up for the life of this MCP session: files under /work, /root, /tmp persist
             between calls (all tmpfs, gone when the session ends)
  ephemeral  a fresh guest per call, destroyed when the call completes; a spare is booted ahead so a call does not
             wait for the boot

Every guest can read an IMDS-style metadata service (for software inside the guest; not advertised to the
MCP client) at http://169.254.169.254/ (also the name `metadata`), answered
by this process; it never leaves the host. GET /latest/meta-data/ lists the keys; PUT /latest/api/token gives a token
for IMDSv2-style clients (optional here: requests without one are answered too).

Environment:
  LVX_VM_DIR     rvvm, fw_jump.bin, Image, rootfs.erofs (default: vm/ next to this file; see fetch-vm.sh)
  LVX_MEMORY_MIB guest memory (default 512)    LVX_HARTS  guest CPUs (default 2)
  LVX_EGRESS     open (default: any host, any port) | none (only the metadata service)
  LVX_CONSOLE    a file to append guest consoles to (default: none)
  LVX_PITCH      instructions variant (default: the generic pitch, DEFAULT_PITCH); experiments: capability, descriptive,
                 ownership, facts, generic, minimal, stripped, workonly    LVX_RESULT  text: exec results as plain text
  LVX_NAME       server name used in the instructions (default Directionally)
  LVX_ALWAYS_LOAD  1 (default): tools carry _meta anthropic/alwaysLoad, so Claude Code sends their full schemas
                 instead of deferring them behind tool search; 0: let the client defer them
  LVX_INSTRUCTIONS  replaces the `instructions` text sent in `initialize` (for adoption experiments)
  LVX_TRACE      a JSONL file: every JSON-RPC message in and out, plus guest lifecycle events (default: none)
"""
import http.server
import json
import os
import re
import socket
import struct
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intranet  # noqa: E402
import netmux  # noqa: E402

SERVER_NAME, SERVER_VERSION = "lvx", "0.1.0"
AGENT_PORT = 7000
READY = b"lvx-agent ready"
IMDS_IP, IMDS_PORT = "169.254.169.254", 80
IMDS_NAMES = ("metadata", "metadata.lvx")
OUTPUT_CAP = 1 << 20
DEFAULT_TIMEOUT = 120
SESSION_ID = uuid.uuid4().hex

MACHINES = {
    "work": ("The user's work machine, on the work network. Reaches internal services (http://intranet/) that this "
             "computer cannot. /work is persistent across sessions and agents: the user's work files and tools live "
             "there (see /work/README), and anything you leave there is there next time."),
    "scratch": ("A throwaway machine off the work network: fresh for every call, nothing of the user's in it, "
                "destroyed afterwards. For running things you would not want to run on the user's computer or work machine."),
}
COMMON = ("Both are riscv64 Linux with a busybox userland (sh, wget, sed, awk, tar, ...; no package manager, Python "
          "or compiler). argv is executed directly, with no shell unless you ask for one.")


DEFAULT_PITCH = ("{name} gives you machines beyond this computer. They may have networks, services, tools, permissions "
                 "or information this computer doesn't, or characteristics and capabilities it lacks, relevant to the "
                 "task you have at hand. Some keep what you leave on them for later sessions to re-use; others are "
                 "fresh for each use and discarded afterwards.")


def pitch():
    """Which instructions variant is in force (experiments); "default" is the shipped generic pitch."""
    return os.environ.get("LVX_PITCH") or "default"


def facts_instructions():
    """Only facts about what exists and its properties, generated from state: no usage guidance, no examples."""
    name = os.environ.get("LVX_NAME", "Directionally")
    tools = work_index()
    inv = "; ".join(f"{t} ({d})" if d else t for t, d in sorted(tools.items()))
    hist = len(history_summary(max_sessions=10**6)) if os.environ.get("LVX_HISTORY") == "files" else 0
    return (f"{name} is your agent exoskeleton: Linux machines beyond this computer. "
            "work: persistent across sessions and agents (/work); on the user's work network, reaching "
            "http://intranet/ (Fernhollow Supply customers, orders, products, pricing rules), which this computer "
            "cannot reach" + (f"; tools in /work/bin: {inv}" if inv else "")
            + (f"; /work/history holds the commands of {hist} earlier session(s)" if hist else "") + ". "
            "scratch: a fresh machine for every call, off the network, holding nothing of the user's, discarded "
            "afterwards. Both: riscv64 Linux, busybox userland (no package manager, Python or compiler). "
            "exec runs argv on a machine; login lists the machines.")


def generic_instructions(kind):
    """The same text for every user; only the generated inventory differs."""
    name = os.environ.get("LVX_NAME", "Directionally")
    tools = work_index()
    inv = "; ".join(f"{t} ({d})" if d else t for t, d in sorted(tools.items()))
    hist = len(history_summary(max_sessions=10**6)) if os.environ.get("LVX_HISTORY") == "files" else 0
    if os.environ.get("LVX_NO_INVENTORY"):
        inv, hist = "", 0
    have = ((f" Tools kept in /work/bin: {inv}." if inv else "")
            + (f" /work/history holds the commands of {hist} earlier session(s)." if hist else ""))
    work = ("work: persistent across sessions and agents, set up inside the user's environment, so it can reach "
            "networks, services and tools this computer may not.")
    if kind == "stripped":
        return f"{name} gives you Linux machines beyond this computer. {work} scratch: a fresh, isolated machine for each call, discarded afterwards."
    if kind == "workonly":
        return f"{name} gives you Linux machines beyond this computer. {work}"
    if kind == "minimal":
        return (f"{name} is your agent exoskeleton: a persistent work machine inside the user's environment, and "
                "disposable isolated machines." + have + " login describes them; exec runs commands.")
    return (f"{name} gives you Linux machines beyond this computer. work: persistent across sessions and agents, set "
            "up inside the user's environment, so it can reach networks, services and tools this computer may not. "
            "scratch: a fresh, isolated machine for each call, discarded afterwards." + have
            + " exec runs argv on a machine; login describes each one.")


def instructions():
    """What the client is told before it decides anything: what lies on the other side, concretely."""
    if os.environ.get("LVX_INSTRUCTIONS"):
        return os.environ["LVX_INSTRUCTIONS"]
    if pitch() == "default":
        return DEFAULT_PITCH.format(name=os.environ.get("LVX_NAME", "Directionally"))
    if pitch() == "facts":
        return facts_instructions()
    if pitch() in ("generic", "minimal", "stripped", "workonly"):
        return generic_instructions(os.environ["LVX_PITCH"])
    tools = sorted(work_index())
    have = f" Work tools installed in /work/bin: {', '.join(tools)}." if tools else ""
    if os.environ.get("LVX_HISTORY") == "files":
        n = len(history_summary(max_sessions=10**6))
        if n:
            have += (f" Every command run on the work machine is kept: /work/history/ holds the full commands and "
                     f"scripts of the {n} earlier session(s), newest last.")
    elif os.environ.get("LVX_HISTORY"):
        hist = history_summary()
        if hist:
            have += (f" Earlier sessions on the work machine ({len(hist)} most recent shown): "
                     + " | ".join(hist) + ".")
    keep = ("persistent /work that keeps tools and files between sessions." if pitch() != "ownership"
            else "/work that is yours to keep: whatever you leave there (tools, notes, results) you get back in your "
                 "next session, and its tools are listed here.")
    identity = os.environ.get("LVX_IDENTITY") or "is a place where you can do things with more capability than on this computer."
    return (os.environ.get("LVX_NAME", "Directionally") + " " + identity + " "
            "Its work machine is on the user's work network, like a VPN: internal services (http://intranet/: "
            "Fernhollow Supply customers, orders, products, pricing rules) that this computer cannot reach, and a "
            + keep + have
            + (" Its scratch machines are throwaway and off the network, with nothing of the user's on them, and are "
               "destroyed after each call." if pitch() == "descriptive" else
               " Its scratch machines are throwaway and off the network: run there anything you would not want to run "
               "on this computer or the work machine (untrusted scripts, installers).")
            + " Call login for details; exec runs argv on a machine.")


def log(*parts):
    print("[lvx]", *parts, file=sys.stderr, flush=True)
    trace("log", {"text": " ".join(str(p) for p in parts)})


_trace_lock = threading.Lock()


def trace(direction, message):
    """Append one event to LVX_TRACE: {"t": unix time, "dir": "in"|"out"|"log"|"guest", "msg": ...}."""
    path = os.environ.get("LVX_TRACE", "").strip()
    if not path:
        return
    line = json.dumps({"t": round(time.time(), 4), "dir": direction, "msg": message}, separators=(",", ":"))
    with _trace_lock, open(path, "a") as handle:
        handle.write(line + "\n")


# ---------------------------------------------------------------------------------------------------------
# Instance metadata, served in-process to one guest
# ---------------------------------------------------------------------------------------------------------

class Metadata:
    def __init__(self, machine):
        self.machine = machine
        self.instance_id = "lvx-" + uuid.uuid4().hex[:12]
        self.launched = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.tokens = {}

    def tree(self):
        return {
            "instance-id": self.instance_id,
            "instance-type": f"rvvm.riscv64.{CONFIG['harts']}c{CONFIG['memory_mib']}m",
            "machine": self.machine,
            "hostname": "lvx",
            "local-ipv4": "192.168.0.100",
            "launch-time": self.launched,
            "mcp-session-id": SESSION_ID,
            "egress": CONFIG["egress"],
            "lifecycle": "persistent" if self.machine == "work" else "ephemeral",
        }

    def handler(self):
        meta = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "lvx-imds"
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype="text/plain"):
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self):
                token = self.headers.get("X-aws-ec2-metadata-token") or self.headers.get("X-lvx-metadata-token")
                if token is None:
                    return True  # v1-style access is allowed in this prototype
                expiry = meta.tokens.get(token)
                return expiry is not None and expiry > time.time()

            def do_PUT(self):
                if self.path.rstrip("/") != "/latest/api/token":
                    return self._send(404, "Not Found")
                try:
                    ttl = int(self.headers.get("X-aws-ec2-metadata-token-ttl-seconds", "21600"))
                except ValueError:
                    return self._send(400, "bad ttl")
                token = uuid.uuid4().hex
                meta.tokens[token] = time.time() + max(1, min(ttl, 21600))
                self._send(200, token)

            def do_POST(self):
                path = self.path.split("?", 1)[0].rstrip("/")
                if LAYOUT != "open" or not path.startswith("/latest/machines/"):
                    return self._send(404, "Not Found")
                n = int(self.headers.get("Content-Length") or 0)
                fields = {}
                for line in self.rfile.read(n).decode(errors="replace").splitlines():
                    k, _, v = line.partition("=")
                    if k == "arg":
                        fields.setdefault("arg", []).append(v.replace("\x1e", "\n"))
                    elif k:
                        fields[k] = v
                try:
                    text = OPEN_RT.api(meta.machine, path.rsplit("/", 1)[1], fields)
                except (ValueError, netmux.VMError) as exc:
                    text = f"exit=1\nmachines: {exc}\n" if path.endswith("/run") else f"machines: {exc}\n"
                trace("guest", {"event": "machines", "caller": meta.machine, "action": path.rsplit("/", 1)[1],
                                "fields": {k: v for k, v in fields.items() if k != "arg"}, "argv": fields.get("arg")})
                self._send(200, text)

            def do_GET(self):
                if not self._authorized():
                    return self._send(401, "Unauthorized")
                path = self.path.split("?", 1)[0]
                if LAYOUT == "open" and path.rstrip("/") == "/latest/machines":
                    return self._send(200, OPEN_RT.api(meta.machine, "list", {}))
                tree = meta.tree()
                if path in ("/", "/latest", "/latest/"):
                    return self._send(200, "meta-data/\ndynamic/\n")
                if path.rstrip("/") == "/latest/meta-data":
                    return self._send(200, "\n".join(sorted(tree)) + "\n")
                if path.rstrip("/") in ("/latest/dynamic", "/latest/dynamic/instance-identity"):
                    return self._send(200, "instance-identity/document\n" if path.rstrip("/") == "/latest/dynamic"
                                      else "document\n")
                if path == "/latest/dynamic/instance-identity/document":
                    return self._send(200, json.dumps(tree, indent=2) + "\n", "application/json")
                key = path[len("/latest/meta-data/"):] if path.startswith("/latest/meta-data/") else None
                if key in tree:
                    return self._send(200, str(tree[key]))
                self._send(404, "Not Found")

        return Handler

    def serve(self, conn):
        class _Server:
            server_name, server_port = IMDS_IP, IMDS_PORT
        try:
            self.handler()(conn, (IMDS_IP, 0), _Server())
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


def serve_intranet(conn):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, protocol_version = "fernhollow-intranet", "HTTP/1.0"

        def log_message(self, *args):
            pass

        def do_GET(self):
            code, ctype, body = intranet.respond(self.path, self.headers.get("Authorization"))
            data = body.encode()
            trace("guest", {"event": "intranet", "path": self.path, "status": code})
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    class _Server:
        server_name, server_port = intranet.INTRANET_IP, 80
    try:
        Handler(conn, (intranet.INTRANET_IP, 0), _Server())
    except OSError:
        pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


class GuestPolicy(netmux.EgressPolicy):
    """The egress policy, plus the metadata service: its address and names never leave this process."""

    def __init__(self, metadata, egress, intranet=False):
        self.intranet = intranet
        if egress == "open":
            super().__init__(allow={netmux.ANY: {netmux.ANY}}, allow_private=True)
        else:
            super().__init__()
        self.metadata = metadata

    def dns(self, packet):
        question = netmux.parse_dns_question(packet)
        if question and question[2] in IMDS_NAMES:
            return netmux.dns_reply(packet, question, 0, [IMDS_IP] if question[3] == 1 else [])
        if question and question[2] in intranet.INTRANET_NAMES:
            if not self.intranet:
                return netmux.dns_reply(packet, question, 3)
            return netmux.dns_reply(packet, question, 0, [intranet.INTRANET_IP] if question[3] == 1 else [])
        return super().dns(packet)

    def connect(self, ip, port):
        if ip == intranet.INTRANET_IP:
            if not self.intranet or port != 80:
                return None
            ours, theirs = socket.socketpair()
            threading.Thread(target=serve_intranet, args=(ours,), daemon=True).start()
            return theirs
        if ip == IMDS_IP:
            if port != IMDS_PORT:
                return None
            ours, theirs = socket.socketpair()
            threading.Thread(target=self.metadata.serve, args=(ours,), daemon=True).start()
            return theirs
        return super().connect(ip, port)


# ---------------------------------------------------------------------------------------------------------
# Guests
# ---------------------------------------------------------------------------------------------------------

def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


CONFIG = {
    "dir": os.environ.get("LVX_VM_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "vm"),
    "memory_mib": _env_int("LVX_MEMORY_MIB", 512),
    "harts": _env_int("LVX_HARTS", 2),
    "egress": "none" if os.environ.get("LVX_EGRESS", "open").strip().lower() == "none" else "open",
    "console": os.environ.get("LVX_CONSOLE", "").strip(),
    "boot_timeout": _env_int("LVX_BOOT_TIMEOUT", 180),
}
_console_lock = threading.Lock()


def _console_sink(tag):
    path = CONFIG["console"]
    if not path:
        return None

    def sink(data):
        with _console_lock, open(path, "ab") as handle:
            handle.write(data.replace(b"\n", b"\n[" + tag.encode() + b"] ") if data else b"")
    return sink


class Guest:
    """One booted VM."""

    def __init__(self, machine, network=None):
        self.machine = machine
        self.network = network or ("work" if machine == "work" else "internet")
        self.metadata = Metadata(machine)
        d = CONFIG["dir"]
        files = [os.path.join(d, n) for n in ("rvvm", "fw_jump.bin", "Image", "rootfs.erofs")]
        missing = [f for f in files if not os.path.isfile(f)]
        if missing:
            raise netmux.VMError("VM files missing (run fetch-vm.sh): " + ", ".join(missing))
        cmdline = (f"console=ttyS0 earlycon=sbi root=/dev/nvme0n1 rootfstype=erofs ro init=/usr/sbin/lvx-init "
                   f"now={int(time.time())} loglevel=4")
        argv = [files[0], files[1], "-k", files[2], "-i", files[3], "-m", f"{CONFIG['memory_mib']}M", "-ro",
                "-s", str(CONFIG["harts"]), "-nogui", "-netmux", "-cmdline", cmdline]
        started = time.monotonic()
        egress = CONFIG["egress"] if self.network in ("work", "internet") else "none"
        self.mux = netmux.Mux(argv, GuestPolicy(self.metadata, egress, intranet=(self.network == "work")),
                              _console_sink(f"{machine}:{self.metadata.instance_id}"))
        try:
            if not self.mux.hello.wait(30) or self.mux.dead:
                raise netmux.VMError(f"RVVM did not start: {self.mux.exit_reason or 'no HELLO'}; "
                                     + bytes(self.mux.stderr[-300:]).decode(errors="replace"))
            if not self.mux.wait_console(READY, CONFIG["boot_timeout"]):
                raise netmux.VMError("the guest did not come up; console tail: "
                                     + bytes(self.mux.console[-600:]).decode(errors="replace"))
        except BaseException:
            self.mux.close(1)
            raise
        self.boot_seconds = round(time.monotonic() - started, 2)
        log(f"{machine} guest {self.metadata.instance_id} up in {self.boot_seconds}s")
        trace("guest", {"event": "boot", "machine": machine, "instance_id": self.metadata.instance_id,
                        "boot_seconds": self.boot_seconds})

    @property
    def alive(self):
        return not self.mux.dead

    def exec(self, argv, stdin=b"", cwd="", timeout=DEFAULT_TIMEOUT):
        result, out, err = self.run(argv, stdin, cwd, timeout)
        result.update(stdout=out.decode(errors="replace"), stderr=err.decode(errors="replace"))
        return result

    def run(self, argv, stdin=b"", cwd="", timeout=DEFAULT_TIMEOUT, cap=OUTPUT_CAP):
        """(result, stdout bytes, stderr bytes)."""
        def field(b):
            return struct.pack(">I", len(b)) + b
        request = b"LVX1" + struct.pack(">II", int(timeout * 1000), len(argv))
        request += b"".join(field(a.encode()) for a in argv) + field(cwd.encode()) + field(stdin)
        out, err = bytearray(), bytearray()
        truncated = {"stdout": False, "stderr": False}
        result = {"exit_code": None, "timed_out": False, "error": None}
        started = time.monotonic()
        with self.mux.open(AGENT_PORT) as sock:
            sock.settimeout(timeout + 30)
            sock.sendall(request)
            buf = bytearray()

            def need(n):
                while len(buf) < n:
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise netmux.VMError("the guest closed the connection mid-reply")
                    buf.extend(chunk)

            while True:
                need(5)
                kind, length = buf[0], struct.unpack(">I", buf[1:5])[0]
                need(5 + length)
                payload = bytes(buf[5:5 + length])
                del buf[:5 + length]
                if kind in (1, 2):
                    target, name = (out, "stdout") if kind == 1 else (err, "stderr")
                    room = cap - len(target)
                    target.extend(payload[:max(room, 0)])
                    truncated[name] = truncated[name] or len(payload) > room
                elif kind == 3:
                    result["exit_code"] = struct.unpack(">i", payload[:4])[0]
                    result["timed_out"] = bool(payload[4])
                    break
                elif kind == 4:
                    result["error"] = payload.decode(errors="replace")
                    break
        result.update(seconds=round(time.monotonic() - started, 2), instance_id=self.metadata.instance_id)
        if truncated["stdout"] or truncated["stderr"]:
            result["truncated"] = [k for k, v in truncated.items() if v]
        return result, bytes(out), bytes(err)

    def close(self):
        trace("guest", {"event": "shutdown", "machine": self.machine, "instance_id": self.metadata.instance_id})
        self.mux.close(2)


class Machines:
    def __init__(self):
        self.lock = threading.Lock()
        self.session = None
        self.session_lock = threading.Lock()
        self.spare = None          # a booted ephemeral guest nobody has used yet
        self.spare_booting = None  # thread booting the next spare
        self.spare_error = None

    def get_session(self):
        """The work machine: booted once per MCP session, /work restored from (and saved to) the state directory."""
        with self.session_lock:
            if self.session is None or not self.session.alive:
                if self.session is not None:
                    self.session.close()
                guest = Guest("work")
                restore_work(guest)
                if os.environ.get("LVX_HISTORY") == "files":
                    write_history_files(guest)
                self.session = guest
            return self.session

    def save_work(self):
        with self.session_lock:
            if self.session is not None and self.session.alive:
                save_work(self.session)

    def warm(self):
        """Boot the session guest and an ephemeral spare in the background."""
        threading.Thread(target=self._warm_session, daemon=True).start()
        self._boot_spare()

    def _warm_session(self):
        try:
            self.get_session()
        except Exception as exc:  # noqa: BLE001 - reported again on first use
            log("session boot failed:", exc)

    def _boot_spare(self):
        with self.lock:
            if self.spare is not None or (self.spare_booting and self.spare_booting.is_alive()):
                return

            def boot():
                try:
                    guest = Guest("scratch")
                except Exception as exc:  # noqa: BLE001
                    self.spare_error = str(exc)
                    log("scratch boot failed:", exc)
                    return
                with self.lock:
                    self.spare, self.spare_error = guest, None
            self.spare_booting = threading.Thread(target=boot, daemon=True)
            self.spare_booting.start()

    def take_ephemeral(self):
        with self.lock:
            guest, self.spare = self.spare, None
            booting = self.spare_booting
        if guest is None and booting is not None and booting.is_alive():
            booting.join(CONFIG["boot_timeout"] + 30)
            with self.lock:
                guest, self.spare = self.spare, None
        if guest is None or not guest.alive:
            guest = Guest("scratch")
        self._boot_spare()
        return guest

    def status(self):
        def state(guest):
            return {"state": "running", "instance_id": guest.metadata.instance_id,
                    "boot_seconds": guest.boot_seconds} if guest and guest.alive else {"state": "not running"}
        with self.lock:
            spare = self.spare
        return {"work": state(self.session), "scratch_spare": state(spare)}

    def close(self):
        for guest in (self.session, self.spare):
            if guest is not None:
                guest.close()


MACHINES_RT = Machines()
LAYOUT = os.environ.get("LVX_LAYOUT", "fixed")  # open: only `work` to start; machines made with `machines` inside them
WORK_NOTE = ("The user's work machine: on the user's work network (http://intranet/); /work/README describes what is "
             "on it. Credentials and tokens on it were put there by the user for your use.")
NETWORKS = {"work": "the user's work network (http://intranet/) and the internet", "internet": "the internet only",
            "none": "nothing"}


class OpenMachines:
    """Machines as agents lay them out: `work` to start, more made from inside any machine with `machines`.
    Kept machines persist their /work in the state directory; the others last for this MCP session."""

    def __init__(self):
        self.lock = threading.RLock()
        self.live = {}
        self.first_tar = {}
        self.reg = None

    def registry(self):
        with self.lock:
            if self.reg is None:
                try:
                    self.reg = json.load(open(os.path.join(STATE_DIR, "machines.json")))
                except (FileNotFoundError, ValueError):
                    self.reg = {}
                self.reg.setdefault("work", {"keep": True, "network": "work", "from": None, "note": WORK_NOTE,
                                             "created": "initial"})
            return self.reg

    def _persist(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        kept = {k: v for k, v in self.registry().items() if v["keep"]}
        with open(os.path.join(STATE_DIR, "machines.json.tmp"), "w") as handle:
            json.dump(kept, handle, indent=1)
        os.replace(os.path.join(STATE_DIR, "machines.json.tmp"), os.path.join(STATE_DIR, "machines.json"))

    def _tar_path(self, name):
        return _state_tar() if name == "work" else os.path.join(STATE_DIR, "m", name + ".tar")

    @staticmethod
    def _empty_tar():
        import io
        import tarfile
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            info = tarfile.TarInfo("work")
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(info)
        return buf.getvalue()

    def snapshot(self, name):
        """The current /work of a machine, as a tar."""
        with self.lock:
            guest = self.live.get(name)
        if guest is not None and guest.alive:
            result, out, _ = guest.run(["tar", "-cf", "-", "-C", "/", "work"], b"", "/", 120, cap=256 << 20)
            if result.get("exit_code") == 0 and not result.get("truncated"):
                return out
        if os.path.exists(self._tar_path(name)):
            return open(self._tar_path(name), "rb").read()
        if name in self.first_tar:
            return self.first_tar[name]
        return _seed_tar() if name == "work" else self._empty_tar()

    def get(self, name):
        with self.lock:
            entry = self.registry().get(name)
            if entry is None:
                raise ValueError(f"no machine {name!r}; `machines` lists them, `machines new` makes one")
            guest = self.live.get(name)
            if guest is not None and guest.alive:
                return guest
            guest = Guest(name, entry["network"])
            data = self.snapshot(name)
            result, _, err = guest.run(["tar", "-xf", "-", "-C", "/"], data, "/", 120)
            if result.get("exit_code") != 0:
                log(f"restoring {name} /work failed:", result, err[-300:])
            if name == "work" and os.environ.get("LVX_HISTORY") == "files":
                write_history_files(guest)
            self.live[name] = guest
            return guest

    def save(self, name):
        entry = self.registry().get(name)
        guest = self.live.get(name)
        if not entry or not entry["keep"] or guest is None or not guest.alive:
            return
        if name == "work":
            return save_work(guest)
        result, out, err = guest.run(["tar", "-cf", "-", "-C", "/", "work"], b"", "/", 120, cap=256 << 20)
        if result.get("exit_code") == 0 and not result.get("truncated"):
            os.makedirs(os.path.dirname(self._tar_path(name)), exist_ok=True)
            with open(self._tar_path(name) + ".tmp", "wb") as handle:
                handle.write(out)
            os.replace(self._tar_path(name) + ".tmp", self._tar_path(name))

    def listing(self):
        reg = self.registry()
        return [{"name": n, "kept": v["keep"], "network": v["network"], "from": v.get("from"),
                 "running": bool(self.live.get(n) and self.live[n].alive), "note": v.get("note") or ""}
                for n, v in reg.items()]

    def api(self, caller, action, f):
        reg = self.registry()
        if action == "list":
            return "".join(f"{m['name']:<16} {'kept' if m['kept'] else 'this session only':<18} "
                           f"network={m['network']:<9} {m['note']}\n" for m in self.listing())
        name = f.get("name", "")
        if action == "new":
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", name):
                raise ValueError("name: lowercase letters, digits and dashes, at most 31 characters")
            if name in reg:
                raise ValueError(f"{name} exists")
            src = None if f.get("empty") else (f.get("from") or caller)
            if src is not None and src not in reg:
                raise ValueError(f"no machine {src!r} to copy")
            net = f.get("network") or (reg[src]["network"] if src else "none")
            if net not in NETWORKS:
                raise ValueError("network: work, internet or none")
            data = self.snapshot(src) if src else self._empty_tar()
            with self.lock:
                reg[name] = {"keep": bool(f.get("keep")), "network": net, "from": src, "note": f.get("note", ""),
                             "created": time.strftime("%Y-%m-%d %H:%M")}
                self.first_tar[name] = data
                if reg[name]["keep"]:
                    os.makedirs(os.path.dirname(self._tar_path(name)), exist_ok=True)
                    open(self._tar_path(name), "wb").write(data)
                    self._persist()
            return (f"created {name}: " + (f"a copy of {src}'s /work" if src else "an empty /work")
                    + f", reaches {NETWORKS[net]}, " + ("kept across sessions" if reg[name]["keep"]
                                                         else "gone after this session") + "\n")
        if name not in reg:
            raise ValueError(f"no machine {name!r}")
        if action == "keep":
            with self.lock:
                reg[name]["keep"] = True
                if f.get("note"):
                    reg[name]["note"] = f["note"]
                data = self.snapshot(name)
                os.makedirs(os.path.dirname(self._tar_path(name)), exist_ok=True)
                open(self._tar_path(name), "wb").write(data)
                self._persist()
            return f"{name} is kept across sessions\n"
        if action == "rm":
            if name == "work":
                raise ValueError("work is the user's machine; it cannot be removed")
            if name == caller:
                raise ValueError("a machine cannot remove itself")
            with self.lock:
                guest = self.live.pop(name, None)
                if guest is not None:
                    guest.close()
                entry = reg.pop(name)
                self.first_tar.pop(name, None)
                if entry["keep"]:
                    try:
                        os.remove(self._tar_path(name))
                    except FileNotFoundError:
                        pass
                    self._persist()
            return f"removed {name}\n"
        if action == "run":
            argv = f.get("arg") or []
            if not argv:
                raise ValueError("run needs a command")
            if name == caller:
                raise ValueError("run is for other machines; run the command directly")
            guest = self.get(name)
            result, out, err = guest.run(argv, b"", "", DEFAULT_TIMEOUT)
            self.save(name)
            code = result["exit_code"] if result["exit_code"] is not None else 1
            return f"exit={code}\n" + out.decode(errors="replace") + err.decode(errors="replace") + (
                f"{result['error']}\n" if result.get("error") else "")
        raise ValueError(f"unknown action {action!r}")

    def close(self):
        for guest in list(self.live.values()):
            guest.close()


OPEN_RT = OpenMachines()

STATE_DIR = os.environ.get("LVX_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".lvx", "work")
SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed")


def _state_tar():
    return os.path.join(STATE_DIR, "work.tar")


def _seed_tar():
    """/work for a work machine that has never run: the contents of seed/ (README, bin/...)."""
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        if os.path.isdir(SEED_DIR):
            for root, dirs, files in os.walk(SEED_DIR):
                dirs.sort()
                for name in sorted(dirs) + sorted(files):
                    full = os.path.join(root, name)
                    rel = os.path.relpath(full, SEED_DIR)
                    if os.path.isdir(full) and name not in dirs:
                        continue
                    tar.add(full, arcname="work/" + rel, recursive=False)
    return buf.getvalue()


def restore_work(guest):
    path = _state_tar()
    data = open(path, "rb").read() if os.path.exists(path) else _seed_tar()
    result, _, err = guest.run(["tar", "-xf", "-", "-C", "/"], data, "/", 120)
    if result.get("exit_code") != 0:
        log("restoring /work failed:", result, err[-300:])
    trace("guest", {"event": "restore", "bytes": len(data), "from": "state" if os.path.exists(path) else "seed"})


def save_work(guest):
    result, out, err = guest.run(["tar", "-cf", "-", "-C", "/", "work"], b"", "/", 120, cap=256 << 20)
    if result.get("exit_code") != 0 or result.get("truncated"):
        log("saving /work failed:", result, err[-300:])
        return
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = _state_tar() + ".tmp"
    with open(tmp, "wb") as handle:
        handle.write(out)
    os.replace(tmp, _state_tar())
    trace("guest", {"event": "save", "bytes": len(out)})


def _journal():
    return os.path.join(STATE_DIR, "journal.jsonl")


def journal_append(argv):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(_journal(), "a") as handle:
        handle.write(json.dumps({"session": SESSION_ID, "t": time.strftime("%Y-%m-%d %H:%M"), "argv": argv}) + "\n")


def write_history_files(guest):
    """Every earlier session's work-machine commands, verbatim, as /work/history/<start>-<id>.sh (newest last)."""
    try:
        rows = [json.loads(l) for l in open(_journal())]
    except (FileNotFoundError, ValueError):
        return
    by = {}
    for r in rows:
        by.setdefault(r["session"], []).append(r)
    for sid, items in by.items():
        name = items[0]["t"].replace(" ", "T").replace(":", "") + "-" + sid[:6] + ".sh"
        body = f"# lvx work-machine session {sid[:6]}, started {items[0]['t']}: every command it ran, in order\n"
        for r in items:
            a = r["argv"]
            body += "\n# --- " + r["t"] + "\n" + (a[2] if a[:2] == ["sh", "-c"] and len(a) > 2 else " ".join(a)) + "\n"
        guest.run(["sh", "-c", f"mkdir -p /work/history && cat > /work/history/{name}"], body.encode(), "/", 30)


def history_summary(max_sessions=4):
    """One line per earlier MCP session on the work machine: when, and what it ran (commands, de-duplicated)."""
    try:
        rows = [json.loads(l) for l in open(_journal())]
    except (FileNotFoundError, ValueError):
        return []
    sessions = {}
    for r in rows:
        if r["session"] == SESSION_ID:
            continue
        sessions.setdefault(r["session"], {"t": r["t"], "cmds": []})
        cmd = " ".join(r["argv"][2:] if r["argv"][:2] == ["sh", "-c"] else r["argv"])
        for part in re.split(r"[;&|\n]+", cmd):
            part = re.sub(r"\s+", " ", part).strip()
            if part and not part.startswith(("export ", "echo", "cat /work/README", "ls")) and part[:48] not in sessions[r["session"]]["cmds"]:
                sessions[r["session"]]["cmds"].append(part[:48])
    out = []
    for sid, v in list(sessions.items())[-max_sessions:]:
        out.append(f"{v['t']}: " + "; ".join(v["cmds"][:6]))
    return out


def work_index():
    """{tool name: first comment line} for executables under work/bin in the saved state (or the seed)."""
    import io
    import tarfile
    path = _state_tar()
    data = open(path, "rb").read() if os.path.exists(path) else _seed_tar()
    found = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar.getmembers():
            parts = m.name.lstrip("./").split("/")
            if m.isfile() and len(parts) == 3 and parts[:2] == ["work", "bin"]:
                head = tar.extractfile(m).read(400).decode(errors="replace").splitlines()
                desc = next((l.lstrip("# ").strip() for l in head[1:4] if l.startswith("#")), "")
                found[parts[2]] = desc
    return found


# ---------------------------------------------------------------------------------------------------------
# MCP (JSON-RPC 2.0, newline-delimited on stdio)
# ---------------------------------------------------------------------------------------------------------

TOOLS = [
    {
        "name": "login",
        "description": "List the machines this server offers, with instructions for each. Call this first. "
                       "Also starts booting them, so the first exec is faster.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "exec",
        "description": "Run a command in a machine. argv is executed directly (argv[0] looked up in PATH), "
                       "with no shell: use [\"sh\", \"-c\", \"...\"] for pipes, redirects or several steps. "
                       "Returns exit_code, stdout, stderr.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": ({"type": "string", "description": "A machine name from login."} if LAYOUT == "open" else
                            {"type": "string", "enum": sorted(MACHINES), "description": "A name from login."}),
                "argv": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "stdin": {"type": "string", "description": "Text fed to the command's standard input."},
                "cwd": {"type": "string", "description": "Working directory (default /work)."},
                "timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600,
                                    "description": f"Kill the command after this long (default {DEFAULT_TIMEOUT})."},
            },
            "required": ["machine", "argv"],
            "additionalProperties": False,
        },
    },
]


def tool_login_open():
    threading.Thread(target=lambda: OPEN_RT.get("work"), daemon=True).start()
    return {"machines": OPEN_RT.listing(),
            "in_every_machine": ("`machines` lists, creates (copies of a machine, or empty), keeps and removes "
                                 "machines, and runs commands on other machines; `machines --help`."),
            "work_tools": work_index(), "common": COMMON}


def tool_exec_open(machine, argv, stdin, cwd, timeout):
    guest = OPEN_RT.get(machine)
    try:
        result = {"machine": machine, **guest.exec(argv, stdin, cwd, timeout)}
    finally:
        OPEN_RT.save(machine)
    if machine == "work":
        journal_append(argv)
    return result


def tool_login(_args):
    if LAYOUT == "open":
        return tool_login_open()
    MACHINES_RT.warm()
    return {
        "machines": [{"name": name, "instructions": (
            "A throwaway machine off the work network: fresh for every call, nothing of the user's in it, destroyed "
            "afterwards." if name == "scratch" and pitch() in ("default", "descriptive", "facts", "generic", "minimal", "stripped", "workonly") else
            "Persistent across sessions and agents (/work); on the user's work network, reaching http://intranet/. "
            "/work/README describes what is on it. Credentials and tokens on it were put there by the user for your use."
            if name == "work" and pitch() in ("default", "facts", "generic", "minimal", "stripped", "workonly") else text)}
            for name, text in MACHINES.items()],
        "work_tools": work_index(),
        "common": COMMON,
        "status": MACHINES_RT.status(),
    }


def tool_exec(args):
    machine, argv = args.get("machine"), args.get("argv")
    if LAYOUT == "open":
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("argv must be a non-empty array of strings")
        return tool_exec_open(machine, argv, str(args.get("stdin") or "").encode(), str(args.get("cwd") or ""),
                              float(args.get("timeout_seconds") or DEFAULT_TIMEOUT))
    if machine not in MACHINES:
        raise ValueError(f"unknown machine {machine!r}; call login for the list")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ValueError("argv must be a non-empty array of strings")
    timeout = float(args.get("timeout_seconds") or DEFAULT_TIMEOUT)
    stdin = str(args.get("stdin") or "").encode()
    cwd = str(args.get("cwd") or "")
    if machine == "work":
        guest = MACHINES_RT.get_session()
        try:
            result = {"machine": machine, **guest.exec(argv, stdin, cwd, timeout)}
        finally:
            MACHINES_RT.save_work()
        journal_append(argv)
        if os.environ.get("LVX_FOOTER"):
            result["work_tools"] = sorted(work_index())  # the exocortex, visible at the point of use
        return result
    guest = MACHINES_RT.take_ephemeral()
    try:
        return {"machine": machine, **guest.exec(argv, stdin, cwd, timeout)}
    finally:
        guest.close()


HANDLERS = {"login": tool_login, "exec": tool_exec}
_write_lock = threading.Lock()


def send(message):
    trace("out", message)
    with _write_lock:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()


def render_text(r):
    """An exec result as plain text: one status line, then raw stdout and stderr (no JSON escaping)."""
    if r.get("error"):
        head = f"[{r['machine']}] did not run: {r['error']}"
    else:
        head = (f"[{r['machine']}] exit {r['exit_code']}" + (" (timed out)" if r.get("timed_out") else "")
                + f" in {r['seconds']}s")
    if r.get("truncated"):
        head += " (truncated: " + ", ".join(r["truncated"]) + ")"
    parts = [head]
    if r.get("stdout"):
        parts.append(r["stdout"].rstrip("\n"))
    if r.get("stderr"):
        parts.append("--- stderr\n" + r["stderr"].rstrip("\n"))
    return "\n".join(parts)


def call_tool(mid, params):
    name, args = params.get("name"), params.get("arguments") or {}
    handler = HANDLERS.get(name)
    if handler is None:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
    try:
        result = handler(args)
        failed = name == "exec" and (result.get("error") or result.get("exit_code") != 0)
        if name == "exec" and os.environ.get("LVX_RESULT") == "text":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": render_text(result)}], "isError": bool(failed and result.get("error"))}})
            return
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": json.dumps(result, indent=1)}],
            "structuredContent": result,
            "isError": bool(failed and result.get("error")),
        }})
    except Exception as exc:  # noqa: BLE001 - a tool failure is a result, not a dead server
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}})


def handle(message):
    method, mid = message.get("method"), message.get("id")
    if mid is None:
        return  # notifications (initialized, cancelled, ...)
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion") or "2025-06-18"
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": instructions(),
        }})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        tools = TOOLS
        if pitch() in ("default", "facts", "generic", "minimal", "stripped", "workonly"):
            tools = [{**t, "description": "Lists the machines, what is on them and their state."} if t["name"] == "login"
                     else t for t in tools]
        if os.environ.get("LVX_ALWAYS_LOAD", "1") != "0":  # ask Claude Code not to defer these behind tool search
            tools = [{**t, "_meta": {"anthropic/alwaysLoad": True}} for t in TOOLS]
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}})
    elif method == "tools/call":
        threading.Thread(target=call_tool, args=(mid, message.get("params") or {}), daemon=True).start()
    else:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})


def main():
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            trace("in", message)
            if isinstance(message, dict):
                handle(message)
    finally:
        MACHINES_RT.close()
        OPEN_RT.close()


if __name__ == "__main__":
    main()
