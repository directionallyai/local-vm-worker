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

Every guest can read an IMDS-style metadata service at http://169.254.169.254/ (also the name `metadata`), answered
by this process; it never leaves the host. GET /latest/meta-data/ lists the keys; PUT /latest/api/token gives a token
for IMDSv2-style clients (optional here: requests without one are answered too).

Environment:
  LVX_VM_DIR     rvvm, fw_jump.bin, Image, rootfs.erofs (default: vm/ next to this file; see fetch-vm.sh)
  LVX_MEMORY_MIB guest memory (default 512)    LVX_HARTS  guest CPUs (default 2)
  LVX_EGRESS     open (default: any host, any port) | none (only the metadata service)
  LVX_CONSOLE    a file to append guest consoles to (default: none)
  LVX_TRACE      a JSONL file: every JSON-RPC message in and out, plus guest lifecycle events (default: none)
"""
import http.server
import json
import os
import socket
import struct
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
    "session": ("A guest that stays up for this whole MCP session. State persists between exec calls: /work (the "
                "default cwd), /root, /tmp and /var are writable tmpfs; / is read-only. Use it for multi-step work."),
    "ephemeral": ("A fresh guest for each exec call, destroyed when the call completes. Nothing persists between "
                  "calls. Use it for one-off or untrusted commands; chain steps with argv [\"sh\", \"-c\", \"...\"]."),
}
COMMON = ("Linux 6.18 on riscv64 under RVVM (emulated, slow: expect seconds, not milliseconds). Userland is busybox "
          "only (sh, wget, vi, tar, ...); there is no package manager, Python or compiler. argv is executed directly, "
          "with no shell unless you ask for one. Instance metadata: wget -qO- http://169.254.169.254/latest/meta-data/")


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
            "lifecycle": "session" if self.machine == "session" else "ephemeral",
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

            def do_GET(self):
                if not self._authorized():
                    return self._send(401, "Unauthorized")
                path = self.path.split("?", 1)[0]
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


class GuestPolicy(netmux.EgressPolicy):
    """The egress policy, plus the metadata service: its address and names never leave this process."""

    def __init__(self, metadata, egress):
        if egress == "open":
            super().__init__(allow={netmux.ANY: {netmux.ANY}}, allow_private=True)
        else:
            super().__init__()
        self.metadata = metadata

    def dns(self, packet):
        question = netmux.parse_dns_question(packet)
        if question and question[2] in IMDS_NAMES:
            return netmux.dns_reply(packet, question, 0, [IMDS_IP] if question[3] == 1 else [])
        return super().dns(packet)

    def connect(self, ip, port):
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

    def __init__(self, machine):
        self.machine = machine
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
        self.mux = netmux.Mux(argv, GuestPolicy(self.metadata, CONFIG["egress"]),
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
                    room = OUTPUT_CAP - len(target)
                    target.extend(payload[:max(room, 0)])
                    truncated[name] = truncated[name] or len(payload) > room
                elif kind == 3:
                    result["exit_code"] = struct.unpack(">i", payload[:4])[0]
                    result["timed_out"] = bool(payload[4])
                    break
                elif kind == 4:
                    result["error"] = payload.decode(errors="replace")
                    break
        result.update(stdout=out.decode(errors="replace"), stderr=err.decode(errors="replace"),
                      seconds=round(time.monotonic() - started, 2), instance_id=self.metadata.instance_id)
        if truncated["stdout"] or truncated["stderr"]:
            result["truncated"] = [k for k, v in truncated.items() if v]
        return result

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
        with self.session_lock:
            if self.session is None or not self.session.alive:
                if self.session is not None:
                    self.session.close()
                self.session = Guest("session")
            return self.session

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
                    guest = Guest("ephemeral")
                except Exception as exc:  # noqa: BLE001
                    self.spare_error = str(exc)
                    log("ephemeral boot failed:", exc)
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
            guest = Guest("ephemeral")
        self._boot_spare()
        return guest

    def status(self):
        def state(guest):
            return {"state": "running", "instance_id": guest.metadata.instance_id,
                    "boot_seconds": guest.boot_seconds} if guest and guest.alive else {"state": "not running"}
        with self.lock:
            spare = self.spare
        return {"session": state(self.session), "ephemeral_spare": state(spare)}

    def close(self):
        for guest in (self.session, self.spare):
            if guest is not None:
                guest.close()


MACHINES_RT = Machines()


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
                "machine": {"type": "string", "enum": sorted(MACHINES), "description": "A name from login."},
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


def tool_login(_args):
    MACHINES_RT.warm()
    return {
        "machines": [{"name": name, "instructions": text} for name, text in MACHINES.items()],
        "common": COMMON,
        "status": MACHINES_RT.status(),
    }


def tool_exec(args):
    machine, argv = args.get("machine"), args.get("argv")
    if machine not in MACHINES:
        raise ValueError(f"unknown machine {machine!r}; call login for the list")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ValueError("argv must be a non-empty array of strings")
    timeout = float(args.get("timeout_seconds") or DEFAULT_TIMEOUT)
    stdin = str(args.get("stdin") or "").encode()
    cwd = str(args.get("cwd") or "")
    if machine == "session":
        return {"machine": machine, **MACHINES_RT.get_session().exec(argv, stdin, cwd, timeout)}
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


def call_tool(mid, params):
    name, args = params.get("name"), params.get("arguments") or {}
    handler = HANDLERS.get(name)
    if handler is None:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
    try:
        result = handler(args)
        failed = name == "exec" and (result.get("error") or result.get("exit_code") != 0)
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
            "instructions": "Call login to see the machines (session, ephemeral), then exec argv in one. " + COMMON,
        }})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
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


if __name__ == "__main__":
    main()
