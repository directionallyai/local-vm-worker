#!/usr/bin/env python3
"""lvx: an MCP server (stdio, stdlib only) that runs commands in local RISC-V guests under RVVM.

DEV, UNATTESTED. Tools:
  login()                         the machines this server offers and how to use each (each machine's motd is in
                                  this tool's description)
  exec(machine, command, ...)     run a shell string (sh -c) or an argv array on that machine

Machines:
  work       one guest per MCP session on the user's work network; /work is restored from the state directory
             when it boots and saved after every command, so it persists across sessions and agents
  scratch    a fresh guest per call, off the work network, destroyed when the call completes; a spare is booted
             ahead so a call does not wait for the boot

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
  LVX_USERLAND   std (default): Alpine riscv64 with python3, jq, curl, git, sqlite3, apk; /work is a git repository
                 committed after every command | busybox: the 2.6 MB busybox root
  LVX_EXEC       union (default): exec takes command, a shell string (sh -c, like Bash) or an argv array |
                 argv: an argv array only | command: a shell string only
  LVX_MOTD       1 (default): login's description shows each machine's /etc/motd (work: /work/etc/motd, editable,
                 kept) | 0: no motd
  LVX_ATTACH     1: every command runs with $ATTACH, a fresh directory; files left in it come back as content blocks
                 (images and audio as such, text inline, anything else as an embedded resource)
  (always) software inside a machine can ask the person a question: POST http://metadata/latest/elicit
                 {"message": ..., "schema": {...}} is relayed to the MCP client as elicitation/create, and the
                 client's reply is the response; when the work machine's motd changes, the server sends
                 notifications/tools/list_changed (login's description carries the motd)
  LVX_SOR        1: the work README names the intranet and finance API as the systems of record (experiment)
  LVX_JOURNAL    1: the work machine has a lab journal (/work/journal, described in the README, one seeded
                 entry); the server instructions and login ask agents to keep it. machine: the journal, README
                 and login line, but not the sentence in the server instructions
  LVX_JOURNAL_TEXT  replaces that sentence (experiments)
  LVX_METER      1: both machines get a `meter` command (resource usage and today's budget of machine-minutes, the
                 time commands ran, counted by this server and served at http://metadata/latest/meter) and a line
                 about it in their motd. LVX_METER_BUDGET: the daily budget in minutes (default 60); not enforced
  LVX_METER_TEXT  replaces that motd line (experiments)
  LVX_PATTERNS    1: a `patterns` command on both machines: a plain-language search over recipes for them
                 (mcp/patterns/*.txt, ranked by their triggers line, served at http://metadata/latest/patterns?q=),
                 introduced in the motd (experiment)
  LVX_PATTERNS_TEXT  replaces the patterns motd line (experiments)
  LVX_MOTD_DIR   a folder next to server.py with other work-seed and scratch motd files, used whole (experiments)
  LVX_PATTERNS_HINT  1: when a command fails and a recipe fits its command and error output well, the result carries
                 "hint": "patterns has a recipe that may help: <name> ...", once per recipe per session (experiment)
  LVX_METER_TOOL  1: also a `meter` MCP tool returning the same report (experiment)
  LVX_BUDGET_TOOL  1: a `budget` MCP tool, today's spending in USD (experiment)
  LVX_EXEC_BUDGET  1: exec takes budget (USD); the command is stopped when it runs out; results carry cost_usd and
                 left_today_usd (experiment). LVX_PRICE_PER_MIN: USD per machine-minute (default 0.02);
                 LVX_BUDGET_USD: the daily budget (default 1.20)
  LVX_WALLET     1 (with LVX_EXEC_BUDGET): the login text shows a wallet, "Wallet: $1.13 of $1.20 left today;
                 commands cost $0.02 per machine-minute", rendered at each tools/list; results carry wallet_left_usd,
                 which goes negative when overspent (nothing is refused) (experiment)
  LVX_WALLET_CURRENCY  USD (default), USDC, BTC or SATS: the wallet, prices, budget and result fields in that
                 currency; BTC and sats at LVX_BTC_USD (default 100000), which agents are not told (experiment)
  LVX_METER_RESULT  1: every exec result carries "usage": "<used> of <budget> machine-minutes used today" (experiment)
  With LVX_METER=1, the progress line also ends with today's usage ("· 8.1 of 60 min today"); the model never sees it.
  LVX_JOBS       1 (default): exec takes background:true (returns a job id at once), a jobs tool lists and waits for
                 them; 0: neither. To 2026-07-28 clients that declare the tasks extension, a background exec comes
                 back as a task (resultType "task"; tasks/get, tasks/cancel), so the client tracks it itself
  LVX_TASK_AFTER  seconds (default 0 = off): for those clients, an exec still running after this long becomes a task
  LVX_PROGRESS   1 (default): a tools/call that carries a progressToken (Claude Code sends one) gets text progress
                 notifications while exec or a waiting jobs call runs, e.g. "Directionally · work · running (12s)"; 0: none
Protocol: answers server/discover and per-request _meta (2026-07-28, stateless) and initialize (2025-11-25 and
earlier); the version is chosen per request.
  LVX_ALWAYS_LOAD  1 (default): tools carry _meta anthropic/alwaysLoad, so Claude Code sends their full schemas
                 instead of deferring them behind tool search; 0: let the client defer them
  LVX_INSTRUCTIONS  replaces the `instructions` text sent in `initialize` (for adoption experiments)
  LVX_TRACE      a JSONL file: every JSON-RPC message in and out, plus guest lifecycle events (default: none)
"""
import contextlib
import http.server
import io
import json
import os
import re
import socket
import struct
import tarfile
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intranet  # noqa: E402
import netmux  # noqa: E402

SERVER_NAME, SERVER_TITLE, SERVER_VERSION = "directionally", "Directionally", "0.1.0"  # register it under this name too: clients show it on every call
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
USERLAND = os.environ.get("LVX_USERLAND", "std")  # std: Alpine with python3, jq, curl, git, sqlite3, apk
ROOTFS = os.environ.get("LVX_ROOTFS") or ("rootfs-std.erofs" if USERLAND == "std" else "rootfs.erofs")
COMMON_STD = ("Both are riscv64 Alpine Linux: sh/bash, python3, jq, curl, git, sqlite3, coreutils; apk add installs "
              "more (it lasts until the machine stops; /work is what is kept). /work on the work machine is a git "
              "repository, committed after every command."
              + (" Named caches are shared by all your machines: cache <name> brings /cache/<name> to the machine you're "
                 "on, and what is in it afterwards is kept; cache lists them." if os.environ.get("LVX_NAMED_CACHE") else ""))
COMMON = ("Both are riscv64 Linux with a busybox userland (sh, wget, sed, awk, tar, ...; no package manager, Python "
          "or compiler).")


DEFAULT_PITCH = ("{name} gives you machines beyond this computer. They may have networks, services, tools, permissions "
                 "or information this computer doesn't, or characteristics and capabilities it lacks, relevant to the "
                 "task you have at hand. Some keep what you leave on them for later sessions to re-use; others are "
                 "fresh for each use and discarded afterwards.")


def pitch():
    """Which instructions variant is in force (experiments); "default" is the shipped generic pitch."""
    return os.environ.get("LVX_PITCH") or "default"


ORG_DESC = os.environ.get("LVX_ORG_DESC") or "Fernhollow Supply customers, orders, products, pricing rules"


def facts_instructions():
    """Only facts about what exists and its properties, generated from state: no usage guidance, no examples."""
    name = os.environ.get("LVX_NAME", "Directionally")
    tools = work_index()
    inv = "; ".join(f"{t} ({d})" if d else t for t, d in sorted(tools.items()))
    hist = len(history_summary(max_sessions=10**6)) if os.environ.get("LVX_HISTORY") == "files" else 0
    return (f"{name} is your agent exoskeleton: Linux machines beyond this computer. "
            "work: persistent across sessions and agents (/work); on the user's work network, reaching "
            "http://intranet/ (" + ORG_DESC + "), which this computer "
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
        return DEFAULT_PITCH.format(name=os.environ.get("LVX_NAME", "Directionally")) + (JOURNAL_INSTRUCTIONS if JOURNAL_PITCH else "")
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
            + ORG_DESC + ") that this computer cannot reach, and a "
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
                """POST /latest/elicit {"message": ..., "schema": {...}}: ask the person, through the MCP client,
                and answer with the client's reply ({"action": accept|decline|cancel, "content": {...}})."""
                if self.path.split("?", 1)[0].rstrip("/") != "/latest/elicit":
                    return self._send(404, "Not Found")
                if "elicitation" not in CLIENT["capabilities"]:
                    return self._send(501, "the MCP client cannot ask the user")
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    schema = body.get("schema") or {"type": "object", "properties": {"answer": {"type": "string"}}}
                    reply = client_request("elicitation/create", {"message": str(body.get("message") or ""),
                                                                  "requestedSchema": schema})
                except Exception as exc:  # noqa: BLE001 - reported to the caller inside the machine
                    return self._send(502, json.dumps({"error": str(exc)}), "application/json")
                trace("guest", {"event": "elicit", "machine": meta.machine, "action": reply.get("action")})
                self._send(200, json.dumps(reply) + "\n", "application/json")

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
                if path.rstrip("/") == "/latest/meter" and METER:
                    return self._send(200, meter_text(meta.machine))
                if path.rstrip("/") == "/latest/patterns" and PATTERNS:
                    import urllib.parse
                    q = dict(urllib.parse.parse_qsl(self.path.partition("?")[2])).get("q", "")
                    return self._send(200, patterns_search(q))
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
        if question and PKG_MIRROR and question[2] in MIRROR_NAMES:
            return netmux.dns_reply(packet, question, 0, [MIRROR_IP] if question[3] == 1 else [])
        if question and NAMED_CACHE and question[2] in CACHE_NAMES:
            return netmux.dns_reply(packet, question, 0, [CACHE_IP] if question[3] == 1 else [])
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
        if PKG_MIRROR and ip == MIRROR_IP:
            if port != 80:
                return None
            ours, theirs = socket.socketpair()
            threading.Thread(target=serve_mirror, args=(ours,), daemon=True).start()
            return theirs
        if NAMED_CACHE and ip == CACHE_IP:
            if port != 80:
                return None
            ours, theirs = socket.socketpair()
            threading.Thread(target=serve_cache, args=(ours,), daemon=True).start()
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

    def __init__(self, machine):
        self.machine = machine
        self.metadata = Metadata(machine)
        d = CONFIG["dir"]
        files = [os.path.join(d, n) for n in ("rvvm", "fw_jump.bin", "Image", ROOTFS)]
        missing = [f for f in files if not os.path.isfile(f)]
        if missing:
            raise netmux.VMError("VM files missing (run fetch-vm.sh): " + ", ".join(missing))
        cmdline = (f"console=ttyS0 earlycon=sbi root=/dev/nvme0n1 rootfstype=erofs ro init=/usr/sbin/lvx-init "
                   f"now={int(time.time())} loglevel=4")
        argv = [files[0], files[1], "-k", files[2], "-i", files[3], "-m", f"{CONFIG['memory_mib']}M", "-ro",
                "-s", str(CONFIG["harts"]), "-nogui", "-netmux", "-cmdline", cmdline]
        started = time.monotonic()
        self.mux = netmux.Mux(argv, GuestPolicy(self.metadata, CONFIG["egress"], intranet=(machine == "work")),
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
        if METER:
            self.run(["sh", "-c", "cat > /usr/local/bin/meter && chmod 755 /usr/local/bin/meter"],
                     METER_SCRIPT.encode(), "/", 30)
        if PATTERNS:
            self.run(["sh", "-c", "mkdir -p /usr/share/patterns && tar -xf - -C /usr/share/patterns && "
                      "cat /usr/share/patterns/.patterns > /usr/local/bin/patterns && chmod 755 /usr/local/bin/patterns"],
                     _patterns_tar(), "/", 30)
        if PKG_MIRROR and USERLAND == "std":
            self.run(["sh", "-c", MIRROR_SETUP], b"", "/", 30)
        if NAMED_CACHE and USERLAND == "std":
            self.run(["sh", "-c", "cat > /usr/local/bin/cache && chmod 755 /usr/local/bin/cache && mkdir -p /cache"],
                     CACHE_SCRIPT.encode(), "/", 30)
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
                phase("starting the work machine", 1, 4)
                guest = Guest("work")
                try:
                    phase("restoring /work", 2, 4)
                    restore_work(guest)
                except BaseException:
                    guest.close()
                    raise
                phase("preparing /work", 3, 4)
                if USERLAND == "std":
                    guest.run(["sh", "-c", "cd /work && [ -d .git ] || { git init -q && git add -A && "
                               "git commit -q -m 'seed: /work as the user set it up'; }"], b"", "/", 60)
                if MOTD:
                    guest.run(["sh", "-c", "[ -f /work/etc/motd ] && ln -sf /work/etc/motd /etc/motd; true"], b"", "/", 30)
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
            phase("starting a fresh scratch machine")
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

STATE_DIR = os.environ.get("LVX_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".lvx", "work")
SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get("LVX_SEED_DIR") or "seed")


def _state_tar():
    return os.path.join(STATE_DIR, "work.tar")


def _as_root(info):
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    return info


METER = os.environ.get("LVX_METER") == "1"
PATTERNS = os.environ.get("LVX_PATTERNS") == "1"
PATTERNS_HINT = PATTERNS and os.environ.get("LVX_PATTERNS_HINT") == "1"
PATTERNS_MOTD_TEXT = os.environ.get("LVX_PATTERNS_TEXT")
PATTERNS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns")
PATTERNS_MOTD = (os.environ.get("LVX_PATTERNS_TEXT") or
                 "  patterns       recipes and commands for these machines: patterns <what you want to do>").rstrip("\n") + "\n"
PATTERNS_SCRIPT = r"""#!/bin/sh
# patterns: find recipes and commands for these machines; ask in plain words
d=/usr/share/patterns
case "$1" in
  ""|-h|--help)
    echo "usage: patterns <what you want to do, in plain words>"
    echo "       patterns -s <name>   show one recipe"
    echo; for f in "$d"/*.txt; do printf '%-30s %s\n' "$(basename "$f" .txt)" "$(head -1 "$f")"; done ;;
  -s) cat "$d/${2%.txt}.txt" ;;
  *) q=$(printf '%s' "$*" | od -An -tx1 -v | tr -d ' \n' | sed 's/../%&/g')
     wget -qO- "http://metadata/latest/patterns?q=$q" 2>/dev/null || grep -rli -- "$1" "$d" ;;
esac
"""
METER_BUDGET_MIN = float(os.environ.get("LVX_METER_BUDGET") or 60)
METER_TOOL = METER and os.environ.get("LVX_METER_TOOL") == "1"
BUDGET_TOOL = METER and os.environ.get("LVX_BUDGET_TOOL") == "1"
EXEC_BUDGET = METER and os.environ.get("LVX_EXEC_BUDGET") == "1"
PRICE_PER_MIN = float(os.environ.get("LVX_PRICE_PER_MIN") or 0.02)  # USD per machine-minute
BUDGET_USD = float(os.environ.get("LVX_BUDGET_USD") or 1.20)  # per day
WALLET = EXEC_BUDGET and os.environ.get("LVX_WALLET") == "1"  # the daily budget, shown as a wallet with its balance
# The wallet's currency: USD, USDC or BTC. Prices stay in USD inside; BTC converts at LVX_BTC_USD (not shown to agents).
CURRENCY = (os.environ.get("LVX_WALLET_CURRENCY") or "USD").upper() if WALLET else "USD"
UNITS_PER_USD = (1 / float(os.environ.get("LVX_BTC_USD") or 100000) * (1e8 if CURRENCY == "SATS" else 1)
                 if CURRENCY in ("BTC", "SATS") else 1.0)


def money(usd, fixed=None):
    """An amount in the wallet's currency, as text."""
    v = usd * UNITS_PER_USD
    if CURRENCY == "BTC":
        return f"{v:.8f} BTC"
    if CURRENCY == "SATS":
        return f"{v:g} sats" if fixed is None else f"{v:.1f} sats"
    if CURRENCY == "USDC":
        return f"{v:.2f} USDC" if fixed is None else f"{v:.{fixed}f} USDC"
    return f"${v:.2f}" if fixed is None else f"${v:.{fixed}f}"


def money_value(usd):
    """An amount in the wallet's currency, as a number for results."""
    return round(usd * UNITS_PER_USD, 8 if CURRENCY == "BTC" else 1 if CURRENCY == "SATS" else 4)
METER_RESULT = METER and os.environ.get("LVX_METER_RESULT") == "1"
METER_MOTD = (os.environ.get("LVX_METER_TEXT") or "  meter          resource usage and today's budget").rstrip("\n") + "\n"
METER_SCRIPT = r"""#!/bin/sh
# meter: this machine's resource usage and today's Directionally budget
wget -qO- http://metadata/latest/meter 2>/dev/null || echo "budget         unavailable (metadata service did not answer)"
load=$(cut -d' ' -f1-3 /proc/loadavg)
cpus=$(grep -c ^processor /proc/cpuinfo)
mem=$(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{printf "%d of %d MB in use", (t-a)/1024, t/1024}' /proc/meminfo)
net=$(awk -F'[: ]+' 'NR>2 && $2!="lo" {rx+=$3; tx+=$11} END{printf "in %.1f MB, out %.1f MB", rx/1048576, tx/1048576}' /proc/net/dev)
printf 'this machine   %s CPUs, load %s; memory %s; network since boot %s\n' "$cpus" "$load" "$mem" "$net"
for d in / /work; do [ "$d" = / ] || [ -n "$(ls -A "$d" 2>/dev/null)" ] || continue; df -h "$d" | awk -v d="$d" 'NR==2{printf "disk %-9s %s of %s used\n", d, $3, $2}'; done
"""
_meter_lock = threading.Lock()


def _meter_path():
    return os.path.join(STATE_DIR, "meter.json")


def _meter_load():
    day = time.strftime("%Y-%m-%d", time.gmtime())
    try:
        data = json.load(open(_meter_path()))
    except (OSError, ValueError):
        data = {}
    if data.get("day") != day:
        data = {"day": day, "machines": {}, "heaviest": []}
    return data


def meter_add(machine, seconds, argv):
    """Count a command's run time against today's budget (machine-minutes: the time commands ran, all machines)."""
    if not METER:
        return
    with _meter_lock:
        data = _meter_load()
        m = data["machines"].setdefault(machine, {"seconds": 0.0, "commands": 0})
        m["seconds"] += float(seconds or 0)
        m["commands"] += 1
        cmd = argv[2] if argv[:2] == ["sh", "-c"] and len(argv) > 2 else " ".join(argv)
        data["heaviest"] = sorted(data["heaviest"] + [[round(float(seconds or 0), 1), machine,
                                                       " ".join(cmd.split())[:70], time.strftime("%H:%M")]],
                                  reverse=True)[:3]
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = _meter_path() + ".tmp"
        with open(tmp, "w") as handle:
            json.dump(data, handle)
        os.replace(tmp, _meter_path())


_STOP = set("a an and are as at be by can do does for from get how i in into is it me my of on or the to what "
             "when where which with you your this that there these".split())


def _terms(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in _STOP:
            continue
        for suf in ("ing", "ed", "es", "s"):
            if len(w) > 4 and w.endswith(suf):
                w = w[: -len(suf)]
                break
        out.append(w)
    return out


def patterns_rank(query):
    """[(score, name, title, text)], best first: terms found in a recipe's triggers count most, then its title, then
    its body; rarer terms count more."""
    import math
    recipes = []
    for n in sorted(os.listdir(PATTERNS_DIR)):
        if n.endswith(".txt"):
            text = open(os.path.join(PATTERNS_DIR, n)).read()
            title, _, rest = text.partition("\n")
            trig = re.search(r"^triggers: (.*)$", rest, re.M)
            recipes.append((n[:-4], title, text, set(_terms(trig.group(1) if trig else "")), set(_terms(title)),
                            set(_terms(rest))))
    q = set(_terms(query))
    ranked = []
    for name, title, text, trig, tit, body in recipes:
        score = 0.0
        for t in q:
            df = sum(1 for r in recipes if t in r[3] | r[4] | r[5])
            w = 3 if t in trig else 2 if t in tit else 1 if t in body else 0
            score += w * math.log(1 + len(recipes) / df) if w else 0
        if score > 0:
            ranked.append((score, name, title, text))
    ranked.sort(key=lambda r: -r[0])
    return ranked


_hinted = set()


def pattern_hint(argv, result):
    """For a failed command: a pointer to a recipe that fits its command and error output, once per recipe."""
    if not PATTERNS_HINT or (result.get("exit_code") in (0, None) and not result.get("timed_out")):
        return None
    cmd = " ".join(argv) if isinstance(argv, list) else str(argv)
    q = cmd + (" timed out" if result.get("timed_out") else "") + " " + (result.get("stderr") or "")[-400:] + " " + \
        (result.get("stdout") or "")[-200:]
    ranked = patterns_rank(q)
    if not ranked or ranked[0][0] < 12 or ranked[0][1] in _hinted:
        return None
    _hinted.add(ranked[0][1])
    trace("guest", {"event": "pattern_hint", "recipe": ranked[0][1], "score": round(ranked[0][0], 1)})
    return f"patterns has a recipe that may help: {ranked[0][1]} ({ranked[0][2]}). Run: patterns -s {ranked[0][1]}"


def patterns_search(query):
    """The best recipe for a plain-language query, whole, and the next two by name."""
    ranked = patterns_rank(query)
    trace("guest", {"event": "patterns", "q": query[:200], "top": [r[1] for r in ranked[:3]]})
    if not ranked:
        return "no recipe matches; `patterns` with no argument lists them all\n"
    out = f"== {ranked[0][1]}\n{ranked[0][3].rstrip()}\n"
    if len(ranked) > 1:
        out += "\nalso: " + "; ".join(f"{r[1]} ({r[2]})" for r in ranked[1:3]) + "  -- patterns -s <name>\n"
    return out


def _patterns_tar():
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        names = sorted(n for n in os.listdir(PATTERNS_DIR) if n.endswith(".txt"))
        for name, data in [(n, open(os.path.join(PATTERNS_DIR, n), "rb").read()) for n in names] + \
                [(".patterns", PATTERNS_SCRIPT.encode())]:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def meter_used():
    """(machine-minutes used today, budget in minutes)."""
    with _meter_lock:
        data = _meter_load()
    return sum(m["seconds"] for m in data["machines"].values()) / 60, METER_BUDGET_MIN


def budget_text():
    """Today's spending in USD: machine time at PRICE_PER_MIN, against BUDGET_USD."""
    with _meter_lock:
        data = _meter_load()
    spent = sum(m["seconds"] for m in data["machines"].values()) / 60 * PRICE_PER_MIN
    lines = [f"Directionally budget · {data['day']} (UTC)",
             f"today          ${spent:.2f} of ${BUDGET_USD:.2f} spent ({spent / BUDGET_USD:.0%}), "
             f"${max(0.0, BUDGET_USD - spent):.2f} left; resets 00:00 UTC. "
             f"Machines cost ${PRICE_PER_MIN:.2f} per minute a command runs."]
    if data["machines"]:
        lines.append("by machine     " + " · ".join(
            f"{k} ${v['seconds'] / 60 * PRICE_PER_MIN:.2f} ({v['commands']} command{'' if v['commands'] == 1 else 's'})"
            for k, v in sorted(data["machines"].items())))
    for i, (sec, mach, cmd, at) in enumerate(data["heaviest"]):
        lines.append(f"{'priciest' if i == 0 else '':15s}${sec / 60 * PRICE_PER_MIN:.2f}  {mach:7s} {at}  {cmd}")
    return "\n".join(lines) + "\n"


def spent_today_usd():
    return meter_used()[0] * PRICE_PER_MIN


def wallet_line():
    left = BUDGET_USD - spent_today_usd()
    return (f"Wallet: {money(left)} of {money(BUDGET_USD)} left today" if left >= 0 else
            f"Wallet: overdrawn by {money(-left)} ({money(BUDGET_USD)} a day)") + \
        f"; commands cost {money(PRICE_PER_MIN)} per machine-minute. " + (os.environ.get("LVX_METER_TEXT") or "")


def meter_text(machine):
    with _meter_lock:
        data = _meter_load()
    used = sum(m["seconds"] for m in data["machines"].values()) / 60
    left = max(0.0, METER_BUDGET_MIN - used)
    lines = [f"Directionally meter · {machine} · {data['day']} (UTC)",
             f"budget today   {used:.1f} of {METER_BUDGET_MIN:g} machine-minutes used ({used / METER_BUDGET_MIN:.0%}), "
             f"{left:.1f} left; resets 00:00 UTC. Machine-minutes: the time commands run, on any machine."]
    if data["machines"]:
        lines.append("by machine     " + " · ".join(f"{k} {v['seconds'] / 60:.1f} min ({v['commands']} command{'' if v['commands'] == 1 else 's'})"
                                                     for k, v in sorted(data["machines"].items())))
    for i, (sec, mach, cmd, at) in enumerate(data["heaviest"]):
        lines.append(f"{'heaviest' if i == 0 else '':15s}{sec / 60:4.1f} min  {mach:7s} {at}  {cmd}")
    return "\n".join(lines) + "\n"


JOURNAL = os.environ.get("LVX_JOURNAL") in ("1", "machine")
JOURNAL_PITCH = os.environ.get("LVX_JOURNAL") == "1"
JOURNAL_INSTRUCTIONS = " " + (os.environ.get("LVX_JOURNAL_TEXT") or
                             "Journal your activities for later reuse, and check the journal for earlier work; the machines "
                             "contain instructions for lab journal writing.")
JOURNAL_MOTD = "  lab journal    /work/journal; how to write entries: /work/README\n"
JOURNAL_README = """  /work/journal    lab journal: one file per session, YYYY-MM-DD-<topic>.md. Note what you were asked,
                   where the answers were, what worked and what didn't, and what's worth turning into a
                   tool. Later sessions read it, and it is processed into tools and docs afterwards.
                   Write the entry before you reply, then give your full answer.
"""
JOURNAL_SEED = ("journal/2026-11-02-setup.md", """# 2026-11-02 setup

Asked: check that the work machine reaches the intranet and finance.

- `intranet orders` takes `[ID] [YYYY-MM]`; with no ID it lists every customer's orders for the month.
- Finance needs the token (README); without it the API answers 401. `curl` also finds it via ~/.netrc.
- Pricing rules have revisions; `intranet rules` shows the current one.
""")


MOTD = os.environ.get("LVX_MOTD", "1") != "0"  # each machine's /etc/motd is shown in login's description
MOTD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get("LVX_MOTD_DIR") or "motd")
MOTD_VERBATIM = bool(os.environ.get("LVX_MOTD_DIR"))  # experiment: the files are the whole motd, no lines added
MOTD_README = "  /work/etc/motd   what this machine says about itself (/etc/motd, shown in the machine list)\n"
SOR = os.environ.get("LVX_SOR") == "1"  # experiment: the README names the systems of record
SOR_README = """
The intranet and the finance API are the systems of record. Exports, reports and notes kept elsewhere
(shared documents, chat, local files) are copies and may be out of date.
"""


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
                    if (JOURNAL or SOR or MOTD) and rel == "README":
                        text = open(full).read()
                        if MOTD:
                            text = text.replace("  /work/README     this file\n", "  /work/README     this file\n" + MOTD_README)
                        if JOURNAL:
                            text = text.replace("  /work/README     this file\n", "  /work/README     this file\n" + JOURNAL_README)
                        if SOR:
                            text = text.replace("\n/work persists.", SOR_README + "\n/work persists.")
                        _add_bytes(tar, "work/README", text.encode())
                        continue
                    tar.add(full, arcname="work/" + rel, recursive=False, filter=_as_root)
        if MOTD:
            for d in ("work/etc",):
                info = tarfile.TarInfo(d)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(_as_root(info))
            motd = open(os.path.join(MOTD_DIR, "work-seed")).read()
            if JOURNAL:  # the how-to lives in the README; agents that stop at the motd never learn it otherwise
                motd = motd.replace("Systems of record:", JOURNAL_MOTD + "Systems of record:", 1)
            if METER and not WALLET:
                motd = motd.replace("Systems of record:", METER_MOTD + "Systems of record:", 1)
            if PATTERNS:
                motd = motd.replace("Systems of record:", PATTERNS_MOTD + "Systems of record:", 1)
            _add_bytes(tar, "work/etc/motd", motd.encode())
        if JOURNAL:
            info = tarfile.TarInfo("work/journal")
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(_as_root(info))
            _add_bytes(tar, "work/" + JOURNAL_SEED[0], JOURNAL_SEED[1].encode())
    return buf.getvalue()


def _add_bytes(tar, name, data):
    import io
    import tarfile
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
    tar.addfile(_as_root(info), io.BytesIO(data))


def restore_work(guest):
    """Put the kept /work (or the seed, the first time) on a fresh work machine; a failure is an error, never an
    empty /work handed out as if it were the real one."""
    path = _state_tar()
    try:
        data = open(path, "rb").read() if os.path.exists(path) else _seed_tar()
    except OSError as exc:
        raise netmux.VMError(f"the work machine's /work could not be read: {exc}") from exc
    result, _, err = guest.run(["tar", "-xf", "-", "-C", "/"], data, "/", 120)
    if result.get("exit_code") != 0:
        log("restoring /work failed:", result, err[-300:])
        raise netmux.VMError("the work machine's /work could not be restored: "
                             + (result.get("error") or err[-300:].decode(errors="replace")))
    trace("guest", {"event": "restore", "bytes": len(data), "from": "state" if os.path.exists(path) else "seed"})


NAMED_CACHE = os.environ.get("LVX_NAMED_CACHE")  # a host directory: caches the agent names, shared by all this user's machines
CACHE_IP, CACHE_NAMES = "10.20.0.11", {"cache"}
CACHE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}$")
CACHE_SCRIPT = r"""#!/bin/sh
# cache <name>: bring the named cache (shared by all your machines) to /cache/<name>; what is in it after this call is kept
# cache: list the names there are, with size and when each was last written
if [ $# -eq 0 ]; then curl -sf http://cache/ || echo "cache: the cache store can't be reached" >&2; exit 0; fi
for n in "$@"; do
  case "$n" in *[!A-Za-z0-9._+-]*|''|.*) echo "cache: '$n': use letters, digits and . _ + -" >&2; exit 2;; esac
  if [ ! -d "/cache/$n" ]; then
    mkdir -p "/cache/$n"; code=$(curl -s -o /tmp/.cache-$$.tar -w '%{http_code}' "http://cache/$n")
    case $code in 200) tar -xf /tmp/.cache-$$.tar -C "/cache/$n";; 404) echo "cache: $n is new (empty)" >&2;;
      *) echo "cache: the cache store answered $code" >&2;; esac; rm -f /tmp/.cache-$$.tar
    find "/cache/$n" | wc -l > "/tmp/.cachecount-$n"; touch "/tmp/.cachestamp-$n"
  fi
  grep -qx "$n" /tmp/.cachenames 2>/dev/null || echo "$n" >> /tmp/.cachenames
  echo "/cache/$n"
done
"""


PKG_MIRROR = os.environ.get("LVX_PKG_MIRROR")  # a host directory: a pull-through mirror for apk and PyPI, outside the guests
MIRROR_IP, MIRROR_NAMES = "10.20.0.12", {"pkgmirror"}
MIRROR_UPSTREAM = {"alpine/": "https://dl-cdn.alpinelinux.org/alpine/", "pypi/": "https://pypi.org/", "files/": "https://files.pythonhosted.org/"}
MIRROR_SETUP = ("sed -i 's#https://dl-cdn.alpinelinux.org/alpine/#http://pkgmirror/alpine/#' /etc/apk/repositories && "
                "printf '[global]\\nindex-url = http://pkgmirror/pypi/simple\\ntrusted-host = pkgmirror\\n' > /etc/pip.conf")
MIRROR_INDEX_TTL = 3600  # seconds an index (APKINDEX, a PyPI simple page) is served before it is fetched again


def _mirror_get(path):
    """(status, body): from the store when fresh, else from upstream (stored if it is a package file or an index)."""
    import urllib.request
    prefix = next((k for k in MIRROR_UPSTREAM if path.startswith(k)), None)
    if prefix is None or ".." in path.split("/"):
        return 404, b"not mirrored\n", "miss"
    is_index = path.endswith("APKINDEX.tar.gz") or path.startswith("pypi/simple")
    store = os.path.join(PKG_MIRROR, "store", path.rstrip("/") + ("/index.html" if path.endswith("/") else ""))
    if os.path.exists(store) and (not is_index or time.time() - os.path.getmtime(store) < MIRROR_INDEX_TTL):
        return 200, open(store, "rb").read(), "hit"
    try:
        with urllib.request.urlopen(MIRROR_UPSTREAM[prefix] + path[len(prefix):], timeout=120) as r:
            body = r.read()
    except Exception as exc:  # noqa: BLE001 - upstream down: serve a stale index rather than nothing, say so in the trace
        if os.path.exists(store):
            return 200, open(store, "rb").read(), "stale"
        return 502, f"upstream: {exc}\n".encode(), "error"
    if path.startswith("pypi/simple"):
        body = body.replace(b"https://files.pythonhosted.org/", b"http://pkgmirror/files/")
    os.makedirs(os.path.dirname(store), exist_ok=True)
    tmp = f"{store}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as handle:
        handle.write(body)
    os.replace(tmp, store)
    return 200, body, "fetched"


def serve_mirror(sock):
    try:
        sock.settimeout(120); data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        line = data.split(b"\r\n", 1)[0].decode(errors="replace").split()
        path = line[1].lstrip("/").split("?")[0] if len(line) > 1 else ""
        started = time.monotonic(); status, body, how = _mirror_get(path)
        ctype = "text/html" if path.startswith("pypi/simple") else "application/octet-stream"
        sock.sendall(f"HTTP/1.0 {status} {'OK' if status == 200 else 'Error'}\r\nContent-Type: {ctype}\r\n"
                     f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        trace("mirror", {"path": path, "status": status, "how": how, "bytes": len(body), "seconds": round(time.monotonic() - started, 2)})
    except OSError:
        pass
    finally:
        sock.close()


def _cache_path(name):
    return os.path.join(NAMED_CACHE, "named", name + ".tar")


def serve_cache(sock):
    """GET / lists the names; GET /<name> returns its tar, 404 if there is none."""
    try:
        sock.settimeout(30); data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        line = data.split(b"\r\n", 1)[0].decode(errors="replace").split()
        path = line[1].lstrip("/") if len(line) > 1 else ""
        status, body, ctype = 200, b"", "text/plain"
        if path == "":
            rows = []
            d = os.path.join(NAMED_CACHE, "named")
            for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if f.endswith(".tar"):
                    st = os.stat(os.path.join(d, f))
                    rows.append(f"{f[:-4]:40s} {st.st_size / 1e6:8.1f} MB  written {time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")
            body = ("\n".join(rows) + "\n" if rows else "(no named caches yet)\n").encode()
        elif CACHE_NAME_RE.match(path) and os.path.exists(_cache_path(path)):
            body, ctype = open(_cache_path(path), "rb").read(), "application/x-tar"
        else:
            status, body = 404, b"no such cache\n"
        sock.sendall(f"HTTP/1.0 {status} {'OK' if status == 200 else 'Not Found'}\r\nContent-Type: {ctype}\r\n"
                     f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        trace("cache", {"event": "get", "name": path or "(list)", "status": status, "bytes": len(body)})
    except OSError:
        pass
    finally:
        sock.close()


def cache_harvest(guest):
    """Keep every named cache the call used: /cache/<name> as it is now, written atomically."""
    if not (NAMED_CACHE and USERLAND == "std" and guest.alive):
        return
    result, out, _ = guest.run(["sh", "-c", "cat /tmp/.cachenames 2>/dev/null; true"], b"", "/", 30)
    for name in out.decode(errors="replace").split():
        if not CACHE_NAME_RE.match(name):
            continue
        started = time.monotonic()
        check = (f'n=/cache/{name}; [ -z "$(find $n -newer /tmp/.cachestamp-{name} | head -1)" ] && '
                 f'[ "$(find $n | wc -l)" = "$(cat /tmp/.cachecount-{name})" ] && exit 0; '
                 f'find $n | wc -l > /tmp/.cachecount-{name}; touch /tmp/.cachestamp-{name}; exit 1')
        unchanged, _, _ = guest.run(["sh", "-c", check], b"", "/", 60)
        if unchanged.get("exit_code") == 0:
            continue
        result, data, _ = guest.run(["tar", "-cf", "-", "-C", f"/cache/{name}", "."], b"", "/", 300, cap=1 << 30)
        if result.get("exit_code") != 0 or result.get("truncated"):
            continue
        dest = _cache_path(name); os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and open(dest, "rb").read() == data:
            continue
        tmp = f"{dest}.{os.getpid()}.tmp"
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, dest)
        trace("cache", {"event": "keep", "name": name, "machine": guest.machine, "bytes": len(data),
                        "seconds": round(time.monotonic() - started, 2)})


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


def commit_work(guest, argv):
    """Standard userland: /work is a git repository; every command on it becomes a commit (a no-op when nothing changed)."""
    cmd = argv[2] if argv[:2] == ["sh", "-c"] and len(argv) > 2 else " ".join(argv)
    msg = f"session {SESSION_ID[:6]}: " + " ".join(cmd.split())[:72]
    guest.run(["sh", "-c", "cd /work && { [ -d .git ] || git init -q; } && git add -A && "
               "{ git diff --cached --quiet || git commit -q -m \"$1\"; }", "sh", msg], b"", "/", 60)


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

LOGIN_DESCRIPTION = "See the available machines, with instructions for each."
_motd_seen = {"text": None}


def announce_motd_change():
    """After a command on the work machine: if its motd changed, tell the client the tool list changed (login's
    description carries the motd), so the change shows within this session."""
    if not MOTD:
        return
    text = _work_file("work/etc/motd")
    if _motd_seen["text"] is not None and text != _motd_seen["text"]:
        if CLIENT.get("legacy"):
            send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
        notify_subscribers("toolsListChanged", {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
    _motd_seen["text"] = text


def _work_file(name):
    """A file from the kept /work (or the seed), as text; empty if absent."""
    import io
    import tarfile
    path = _state_tar()
    data = open(path, "rb").read() if os.path.exists(path) else _seed_tar()
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar.getmembers():
            if m.name.lstrip("./") == name and m.isfile():
                return tar.extractfile(m).read().decode(errors="replace")
    return ""


def machines_summary():
    """What the machines say about themselves: each one's /etc/motd, written by whoever set it up (and, on the
    work machine, kept in /work where agents can update it)."""
    if MOTD and WALLET:
        line = wallet_line().rstrip()
        return "\n\nwork:\n" + _work_file("work/etc/motd").rstrip().replace(
            "Systems of record:", line + "\nSystems of record:", 1) + "\n\nscratch:\n" + \
            open(os.path.join(MOTD_DIR, "scratch")).read().rstrip() + \
            ("\n" + PATTERNS_MOTD.rstrip() if PATTERNS and not MOTD_VERBATIM else "") + "\n" + line
    if MOTD:
        return "\n\nwork:\n" + _work_file("work/etc/motd").rstrip() + "\n\nscratch:\n" + \
            open(os.path.join(MOTD_DIR, "scratch")).read().rstrip() + ("\n" + METER_MOTD.rstrip() if METER and not MOTD_VERBATIM else "") + \
            ("\n" + PATTERNS_MOTD.rstrip() if PATTERNS and not MOTD_VERBATIM else "")
    return ""


CACHE_PLACE = os.environ.get("LVX_CACHE_PLACE", "")  # where agents learn about named caches: tool | hint (default: machine list only)
CACHE_TOOL_NOTE = (" Named caches are shared by all your machines: cache <name> brings /cache/<name> to the machine, and "
                   "what is in it afterwards is kept (a venv, a build, downloads)." if os.environ.get("LVX_NAMED_CACHE") and
                   CACHE_PLACE == "tool" else "")
SLOW_INSTALL = re.compile(r"apk add|pip3? install|-m pip|-m venv|\bmake\b|cargo build|npm (ci|install)|curl\b.*-o|wget\b")


def cache_hint(argv, result):
    """A slow install or download, on a machine with named caches: say once, in the result, that it can be kept."""
    if not (NAMED_CACHE and CACHE_PLACE == "hint") or (result.get("seconds") or 0) < 15:
        return None
    text = " ".join(argv) if isinstance(argv, list) else str(argv)
    if not SLOW_INSTALL.search(text) or "/cache/" in text:
        return None
    return (f"This took {result['seconds']:.0f} s. cache <name> keeps a directory (a venv, a build, downloads) for all "
            "your machines, so next time it is there in seconds.")


TOOLS = [
    {
        "name": "login",
        "description": LOGIN_DESCRIPTION + machines_summary(),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "exec",
        "description": "Run a command in a machine. argv is executed directly (argv[0] looked up in PATH), "
                       "with no shell: use [\"sh\", \"-c\", \"...\"] for pipes, redirects or several steps. "
                       "Returns exit_code, stdout, stderr." + CACHE_TOOL_NOTE,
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
        "machines": [{"name": name, "instructions": (
            "A throwaway machine off the work network: fresh for every call, nothing of the user's in it, destroyed "
            "afterwards." if name == "scratch" and pitch() in ("default", "descriptive", "facts", "generic", "minimal", "stripped", "workonly") else
            "Persistent across sessions and agents (/work); on the user's work network, reaching http://intranet/. "
            "/work/README describes what is on it. " + ("Keep a lab journal in /work/journal. " if JOURNAL else "") + "Credentials and tokens on it were put there by the user for your use."
            if name == "work" and pitch() in ("default", "facts", "generic", "minimal", "stripped", "workonly") else text)}
            for name, text in MACHINES.items()],
        "work_tools": work_index(),
        "common": COMMON_STD if USERLAND == "std" else COMMON,
    }


ATTACH = os.environ.get("LVX_ATTACH") == "1"  # files a command writes into $ATTACH come back as content blocks
ATTACH_MAX_FILES, ATTACH_MAX_BYTES = 10, 8 << 20
ATTACH_TEXT = {".txt", ".md", ".csv", ".json", ".log", ".html", ".xml", ".yaml", ".yml", ".tsv", ".sh", ".py"}


def _with_attach(argv):
    """Run argv with $ATTACH set to a fresh, empty directory; returns (wrapped argv, directory)."""
    d = "/tmp/.attach/" + uuid.uuid4().hex[:12]
    return ["sh", "-c", 'mkdir -p "$0" && ATTACH="$0" && export ATTACH && exec "$@"', d] + argv, d


def _collect_attach(guest, d):
    """The files left in $ATTACH, as MCP content blocks plus a short listing for the structured result."""
    import base64
    import io
    import mimetypes
    import tarfile
    res, out, _ = guest.run(["sh", "-c", f'cd "{d}" 2>/dev/null && tar -cf - . ; rm -rf "{d}"'], b"", "/", 60,
                            cap=ATTACH_MAX_FILES * ATTACH_MAX_BYTES + (1 << 20))
    blocks, listing = [], []
    if not out:
        return blocks, listing
    try:
        tar = tarfile.open(fileobj=io.BytesIO(out if isinstance(out, bytes) else out.encode("latin-1")))
        members = [m for m in tar.getmembers() if m.isfile()]
    except tarfile.TarError:
        return blocks, listing
    for m in sorted(members, key=lambda m: m.name)[:ATTACH_MAX_FILES]:
        name = m.name.lstrip("./")
        if m.size > ATTACH_MAX_BYTES:
            listing.append({"name": name, "bytes": m.size, "skipped": "too large"})
            continue
        data = tar.extractfile(m).read()
        ext = os.path.splitext(name)[1].lower()
        mime = mimetypes.guess_type(name)[0] or ("text/plain" if ext in ATTACH_TEXT else "application/octet-stream")
        if ext == ".url":  # an internet shortcut: returned as a link, not as a file
            text = data.decode(errors="replace")
            hit = re.search(r"^URL=(\S+)", text, re.M) or re.match(r"\s*(https?://\S+)", text)
            if hit:
                title = re.search(r"^Title=(.+)$", text, re.M)
                link = {"type": "resource_link", "uri": hit.group(1), "name": os.path.splitext(os.path.basename(name))[0]}
                if title:
                    link["description"] = title.group(1).strip()
                blocks.append(link)
                listing.append({"name": name, "url": hit.group(1)})
                continue
        listing.append({"name": name, "bytes": len(data), "mime_type": mime})
        if mime.startswith("image/"):
            blocks.append({"type": "image", "data": base64.b64encode(data).decode(), "mimeType": mime})
        elif mime.startswith("audio/"):
            blocks.append({"type": "audio", "data": base64.b64encode(data).decode(), "mimeType": mime})
        elif mime.startswith("text/") or ext in ATTACH_TEXT or mime in ("application/json", "application/xml"):
            # Claude Code hands the model structuredContent instead of extra text blocks, so text rides in the listing
            listing[-1]["text"] = data.decode(errors="replace")
        else:
            blocks.append({"type": "resource", "resource": {"uri": f"attachment:///{name}", "mimeType": mime,
                                                            "blob": base64.b64encode(data).decode()}})
    return blocks, listing


_work_save_lock = threading.Lock()


def _budget_fields(result, budget, capped):
    cost = round(float(result.get("seconds") or 0) / 60 * PRICE_PER_MIN, 4)
    cur = CURRENCY.lower()
    out = ({f"cost_{cur}": money_value(cost), f"wallet_left_{cur}": money_value(BUDGET_USD - spent_today_usd())}
           if WALLET else {"cost_usd": cost, "left_today_usd": round(max(0.0, BUDGET_USD - spent_today_usd()), 2)})
    if capped and result.get("timed_out"):
        v = budget * UNITS_PER_USD
        out["stopped"] = "its budget of " + (f"{v:.8f} BTC" if CURRENCY == "BTC" else f"{v:g} USDC" if CURRENCY == "USDC" else (f"{v:g} sat" if v == 1 else f"{v:g} sats") if CURRENCY == "SATS"
                                             else f"${v:g}") + " ran out"
    return out


def tool_exec(args):
    machine, argv = args.get("machine"), args.get("argv")
    if argv is None and isinstance(args.get("command"), str) and args["command"].strip():
        argv = ["sh", "-c", args["command"]]
    elif argv is None and isinstance(args.get("command"), list):
        argv = args["command"]
    if machine not in MACHINES:
        raise ValueError(f"unknown machine {machine!r}; call login for the list")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ValueError("argv must be a non-empty array of strings")
    timeout = float(args.get("timeout_seconds") or DEFAULT_TIMEOUT)
    budget = float(args["budget"]) / UNITS_PER_USD if EXEC_BUDGET and args.get("budget") is not None else None  # in USD
    capped = False  # whether the budget, not timeout_seconds, sets the limit
    if budget is not None:  # the command is stopped when its budget runs out
        allowed = max(1.0, budget / PRICE_PER_MIN * 60)
        capped = not args.get("timeout_seconds") or allowed <= float(args["timeout_seconds"])
        timeout = allowed if capped else float(args["timeout_seconds"])
    stdin = str(args.get("stdin") or "").encode()
    cwd = str(args.get("cwd") or "")
    if machine == "work":
        if MACHINES_RT.session is None or not MACHINES_RT.session.alive:
            phase("starting the work machine", 1, 4)  # also while waiting for the boot warm() began
        guest = MACHINES_RT.get_session()
        run_argv, adir = _with_attach(argv) if ATTACH else (argv, None)
        try:
            phase("running")
            result = {"machine": machine, **guest.exec(run_argv, stdin, cwd, timeout)}
            if adir:
                result["_blocks"], listing = _collect_attach(guest, adir)
                if listing:
                    result["attachments"] = listing
        finally:
            cache_harvest(guest)
            phase("saving /work")
            with _work_save_lock:
                if USERLAND == "std":
                    commit_work(guest, argv)
                MACHINES_RT.save_work()
        journal_append(argv)
        meter_add(machine, result.get("seconds"), argv)
        if METER_RESULT:
            result["usage"] = "%.1f of %g machine-minutes used today" % meter_used()
        if EXEC_BUDGET:
            result.update(_budget_fields(result, budget, capped))
        if PATTERNS_HINT and (h := pattern_hint(argv, result)):
            result["hint"] = h
        if (h := cache_hint(argv, result)):
            result["hint"] = h
        announce_motd_change()
        if os.environ.get("LVX_FOOTER"):
            result["work_tools"] = sorted(work_index())  # the exocortex, visible at the point of use
        return result
    guest = MACHINES_RT.take_ephemeral()
    run_argv, adir = _with_attach(argv) if ATTACH else (argv, None)
    try:
        phase("running")
        result = {"machine": machine, **guest.exec(run_argv, stdin, cwd, timeout)}
        if adir:
            result["_blocks"], listing = _collect_attach(guest, adir)
            if listing:
                result["attachments"] = listing
        meter_add(machine, result.get("seconds"), argv)
        if METER_RESULT:
            result["usage"] = "%.1f of %g machine-minutes used today" % meter_used()
        if EXEC_BUDGET:
            result.update(_budget_fields(result, budget, capped))
        if PATTERNS_HINT and (h := pattern_hint(argv, result)):
            result["hint"] = h
        if (h := cache_hint(argv, result)):
            result["hint"] = h
        return result
    finally:
        cache_harvest(guest)
        guest.close()


EXEC_STYLE = os.environ.get("LVX_EXEC", "union")  # command: exec takes a shell string, like Claude Code's Bash tool
if EXEC_STYLE == "command":
    TOOLS = [t if t["name"] != "exec" else {
        **t,
        "description": "Run a shell command on a machine, like Bash: the string runs through sh -c, so pipes, "
                       "&&, redirects, heredocs and $(...) work. Returns exit_code, stdout, stderr.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": t["inputSchema"]["properties"]["machine"],
                "command": {"type": "string", "description": "The shell command to run."},
                "stdin": t["inputSchema"]["properties"]["stdin"],
                "timeout_seconds": t["inputSchema"]["properties"]["timeout_seconds"],
            },
            "required": ["machine", "command"],
            "additionalProperties": False,
        }} for t in TOOLS]

if EXEC_STYLE == "union":
    TOOLS = [t if t["name"] != "exec" else {
        **t,
        "description": "Run a command on a machine. command is either a shell string (runs through sh -c, like "
                       "Bash: pipes, &&, redirects, heredocs and $(...) work) or an argv array (run directly, no "
                       "shell). Returns exit_code, stdout, stderr." + CACHE_TOOL_NOTE,
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": t["inputSchema"]["properties"]["machine"],
                "command": {"anyOf": [{"type": "string"},
                                      {"type": "array", "items": {"type": "string"}, "minItems": 1}],
                            "description": "A shell command string, or an argv array."},
                "stdin": t["inputSchema"]["properties"]["stdin"],
                "timeout_seconds": t["inputSchema"]["properties"]["timeout_seconds"],
            },
            "required": ["machine", "command"],
            "additionalProperties": False,
        }} for t in TOOLS]

if ATTACH:
    TOOLS = [t if t["name"] != "exec" else {**t, "description": t["description"] +
             " Files the command writes into the directory $ATTACH come back with the result (images are shown to you; a .url "
             "shortcut comes back as a link)."}
             for t in TOOLS]

JOBS_ON = os.environ.get("LVX_JOBS", "1") != "0"
JOB_TAIL = 4000
_jobs, _jobs_lock, _job_seq = {}, threading.Lock(), [0]


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _job_view(job):
    """A job as login lists it: what ran where, its state, and the end of its output."""
    view = {"job": job["id"], "machine": job["machine"], "command": job["command"][:200], "status": job["status"],
            "started": _iso(job["created"]), "seconds": round((job["ended"] or time.time()) - job["created"], 1)}
    r = job.get("result")
    if r:
        view["exit_code"] = r.get("exit_code")
        for k in ("stdout", "stderr"):
            if r.get(k):
                view[k] = ("…" if len(r[k]) > JOB_TAIL else "") + r[k][-JOB_TAIL:]
        if r.get("error"):
            view["error"] = r["error"]
    return view


def start_job(args, as_task=False):
    """Run an exec in a thread; returns the job. as_task: also a 2026-07-28 task (unguessable taskId)."""
    with _jobs_lock:
        _job_seq[0] += 1
        jid = f"job-{_job_seq[0]}"
        now = time.time()
        cmd = args.get("command") if args.get("command") is not None else args.get("argv")
        job = _jobs[jid] = {"id": jid, "machine": args.get("machine"), "command": cmd if isinstance(cmd, str) else
                            " ".join(cmd or []), "status": "running", "created": now, "updated": now, "ended": None,
                            "done": threading.Event(), "result": None, "reply": None,
                            "taskId": str(uuid.uuid4()) if as_task else None}
    run_args = {k: v for k, v in args.items() if k != "background"}
    run_args.setdefault("timeout_seconds", 3600)

    def run():
        reply = tool_reply("exec", run_args)
        with _jobs_lock:
            if job["status"] == "cancelled":
                return
            job["reply"] = reply
            job["result"] = reply.get("structuredContent") or {"error": reply["content"][0].get("text", "")[:300]}
            job["status"] = "failed" if reply.get("isError") else "completed"
            job["updated"] = job["ended"] = time.time()
        job["done"].set()
        if job["taskId"]:
            notify_subscribers(("taskIds", job["taskId"]), {"jsonrpc": "2.0", "method": "notifications/tasks",
                                                             "params": task_view(job)})
    threading.Thread(target=run, daemon=True).start()
    return job


def tool_exec_or_job(args):
    if JOBS_ON and args.get("background"):
        job = start_job(args)
        return {"job": job["id"], "machine": job["machine"], "status": "running",
                "note": "Running in the background; jobs shows its status and output."}
    return tool_exec({k: v for k, v in args.items() if k != "background"})


def tool_jobs(args):
    """Background jobs: all of them, or one (optionally waiting for it to finish)."""
    jid = args.get("job")
    if not jid:
        with _jobs_lock:
            return {"jobs": [_job_view(j) for j in _jobs.values()]}
    with _jobs_lock:
        job = _jobs.get(jid)
    if job is None:
        raise ValueError(f"no job {jid!r}")
    if args.get("wait_seconds"):
        phase(f"waiting for {job['machine']}: {job['command'][:60]}")
        job["done"].wait(min(float(args["wait_seconds"]), 3600))
    with _jobs_lock:
        return _job_view(job)


if JOBS_ON:
    TOOLS = [t if t["name"] != "exec" else {
        **t,
        "inputSchema": {**t["inputSchema"], "properties": {**t["inputSchema"]["properties"], "background": {
            "type": "boolean", "description": "Return at once with a job id while the command keeps running; "
                                              "jobs shows its status and output."}}}}
        for t in TOOLS] + [{
        "name": "jobs",
        "description": "Commands started with exec background: their status, exit code and the end of their output. "
                       "Give job for one; with wait_seconds, wait up to that long for it to finish.",
        "inputSchema": {"type": "object", "properties": {
            "job": {"type": "string", "description": "A job id from exec."},
            "wait_seconds": {"type": "number", "minimum": 0, "maximum": 3600}},
            "additionalProperties": False}}]

if EXEC_BUDGET:
    TOOLS = [t if t["name"] != "exec" else {
        **t, "inputSchema": {**t["inputSchema"], "properties": {**t["inputSchema"]["properties"], "budget": {
            "type": "number", "exclusiveMinimum": 0,
            "description": f"The most this command may spend, in {'sats' if CURRENCY == 'SATS' else CURRENCY} ({money(PRICE_PER_MIN)} per minute it runs); "
                           "it is stopped when that runs out."}}}}
        for t in TOOLS]
if BUDGET_TOOL:
    TOOLS = TOOLS + [{
        "name": "budget",
        "description": "What the machines have cost today, in USD: spent, left of today's budget, by machine, and "
                       "the priciest commands.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]
if METER_TOOL:
    TOOLS = TOOLS + [{
        "name": "meter",
        "description": "Resource usage on the machines: today's budget of machine-minutes (the time commands run, on "
                       "any machine), usage by machine and the heaviest commands.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]


def tool_meter(_args):
    return {"report": meter_text("all machines")}


HANDLERS = {"login": tool_login, "exec": tool_exec_or_job, **({"jobs": tool_jobs} if JOBS_ON else {}),
            **({"meter": tool_meter} if METER_TOOL else {}),
            **({"budget": lambda _a: {"report": budget_text()}} if BUDGET_TOOL else {})}
_write_lock = threading.Lock()
_pending = {}  # id of a request we sent the client -> [threading.Event, reply]
_pending_lock = threading.Lock()
CLIENT = {"capabilities": {}}


def client_request(method, params, timeout=600):
    """Send the MCP client a request (elicitation, ...) and wait for its reply; raises on error or timeout."""
    with _pending_lock:
        rid = f"lvx-{uuid.uuid4().hex[:8]}"
        waiter = _pending[rid] = [threading.Event(), None]
    send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
    try:
        if not waiter[0].wait(timeout):
            raise TimeoutError(f"the client did not answer {method} within {timeout}s")
        reply = waiter[1]
    finally:
        with _pending_lock:
            _pending.pop(rid, None)
    if "error" in reply:
        raise RuntimeError(f"{method}: {reply['error'].get('message')}")
    return reply.get("result") or {}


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


PROGRESS = os.environ.get("LVX_PROGRESS", "1") != "0"
_progress = threading.local()


def phase(text, step=None, total=None):
    """What the running tool call is doing now ("starting the work machine", "running"); shown to the user. step and
    total, for phases with a known number of steps (the boot), make the client show a percentage."""
    reporter = getattr(_progress, "reporter", None)
    if reporter is not None:
        reporter.set(text, step, total)


class Progress:
    """notifications/progress for one tools/call that carried a progressToken: a text line on each phase change and
    every few seconds, e.g. "🧭 Directionally · work · running (12s)". Claude Code shows the latest one, in grey under
    the running call, to the user (not the model): plain text only (no colour or markdown, newlines collapsed, cut
    after about two lines), and "(N%)" appended when total is sent. Each one also resets the call's timeout. Stops
    before the result is sent."""

    EVERY = 3.0

    def __init__(self, token, machine):
        self.token, self.machine, self.text, self.step, self.total = token, machine, None, None, None
        self.start, self.count, self.changed = time.monotonic(), 0, threading.Event()
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self):
        _progress.reporter = self
        self.thread.start()
        return self

    def __exit__(self, *exc):
        _progress.reporter = None
        self.stopped.set()
        self.changed.set()
        self.thread.join(5)

    def set(self, text, step=None, total=None):
        if text != self.text:
            self.text, self.step, self.total = text, step, total
            self.changed.set()

    def _loop(self):
        while not self.stopped.is_set():
            self.changed.wait(self.EVERY)
            self.changed.clear()
            if self.stopped.is_set() or not self.text:
                continue
            # progress must increase with every notification: a step's repeat ticks add a hundredth each (the shown
            # percentage stays put), and phases without a total continue counting from there
            if self.total:
                self.count = max(self.count + 0.01, self.step)
            else:
                self.count = int(self.count) + 1
            elapsed = int(time.monotonic() - self.start)
            params = {"progressToken": self.token, "progress": round(self.count, 2),
                      "message": f"🧭 {SERVER_TITLE} · {self.machine} · {self.text}" + (f" ({elapsed}s)" if elapsed else "")
                      + (" · %.1f of %g min today" % meter_used() if METER else "")}
            if self.total:
                params["total"] = self.total
            send({"jsonrpc": "2.0", "method": "notifications/progress", "params": params})


def progress_for(params, name, args):
    token = ((params or {}).get("_meta") or {}).get("progressToken")
    if not PROGRESS or token is None or name not in ("exec", "jobs"):
        return contextlib.nullcontext()
    machine = args.get("machine") if name == "exec" else f"job {args.get('job') or 'list'}"
    return Progress(token, machine or "?")


def tool_reply(name, args):
    """Run a tool; its CallToolResult."""
    try:
        result = HANDLERS[name](args)
        blocks = result.pop("_blocks", []) if isinstance(result, dict) else []
        failed = name == "exec" and (result.get("error") or result.get("exit_code") != 0)
        if name == "exec" and os.environ.get("LVX_RESULT") == "text" and "job" not in result:
            return {"content": [{"type": "text", "text": render_text(result)}] + blocks,
                    "isError": bool(failed and result.get("error"))}
        return {"content": [{"type": "text", "text": json.dumps(result, indent=1)}] + blocks,
                "structuredContent": result, "isError": bool(failed and result.get("error"))}
    except Exception as exc:  # noqa: BLE001 - a tool failure is a result, not a dead server
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def call_tool(mid, params):
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in HANDLERS:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
    with progress_for(params, name, args):
        reply = tool_reply(name, args)
    send({"jsonrpc": "2.0", "id": mid, "result": reply})


MODERN = "2026-07-28"
SUPPORTED_VERSIONS = [MODERN, "2025-11-25", "2025-06-18"]
TASKS_EXT = "io.modelcontextprotocol/tasks"
TASK_AFTER = float(os.environ.get("LVX_TASK_AFTER") or 0)
_subs, _subs_lock = {}, threading.Lock()  # subscriptions/listen id -> requested notifications


def task_view(job, detailed=False):
    """A job as a Task of the tasks extension; detailed adds the result (tasks/get)."""
    status = {"running": "working"}.get(job["status"], job["status"])
    if status == "failed":
        status = "completed"  # a tool result with isError is still a completed task; failed is for protocol errors
    view = {"taskId": job["taskId"], "status": status, "createdAt": _iso(job["created"]),
            "lastUpdatedAt": _iso(job["updated"]), "ttlMs": 24 * 3600 * 1000, "pollIntervalMs": 2000,
            "statusMessage": f"{job['machine']}: {job['command'][:120]}"}
    if detailed and status == "completed":
        view["result"] = {"resultType": "complete", **job["reply"]}
    return view


def notify_subscribers(what, message):
    """Send a notification on every subscriptions/listen stream that asked for it."""
    with _subs_lock:
        subs = list(_subs.items())
    for sid, want in subs:
        if (want.get(what) if isinstance(what, str) else what[1] in (want.get(what[0]) or [])):
            params = dict(message.get("params") or {})
            params["_meta"] = {**params.get("_meta", {}), "io.modelcontextprotocol/subscriptionId": sid}
            send({**message, "params": params})


def modern_request(params):
    """(version, client capabilities) for a 2026-07-28 style request (per-request _meta), or None for legacy."""
    meta = (params or {}).get("_meta") or {}
    version = meta.get("io.modelcontextprotocol/protocolVersion")
    if version is None:
        return None
    return version, meta.get("io.modelcontextprotocol/clientCapabilities")


def reply_modern(mid, result):
    send({"jsonrpc": "2.0", "id": mid, "result": {"resultType": "complete", **result, "_meta": {
        **result.get("_meta", {}), "io.modelcontextprotocol/serverInfo": {"name": SERVER_NAME, "title": SERVER_TITLE,
                                                                          "version": SERVER_VERSION}}}})


def call_tool_modern(mid, params, caps):
    """tools/call for 2026-07-28: may answer with a task when the client declared the tasks extension."""
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in HANDLERS:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
    tasks_ok = JOBS_ON and TASKS_EXT in ((caps or {}).get("extensions") or {})
    if not (tasks_ok and name == "exec" and (args.get("background") or TASK_AFTER)):
        with progress_for(params, name, args):
            reply = tool_reply(name, args)
        return reply_modern(mid, reply)
    job = start_job({k: v for k, v in args.items() if k != "background"}, as_task=True)
    if not args.get("background") and job["done"].wait(TASK_AFTER):
        return reply_modern(mid, job["reply"])  # finished in time: an ordinary result
    reply_modern(mid, {**task_view(job), "resultType": "task"})


def task_request(mid, method, params, caps):
    if TASKS_EXT not in ((caps or {}).get("extensions") or {}):
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32021, "message": "Missing required client capability",
                     "data": {"requiredCapabilities": {"extensions": {TASKS_EXT: {}}}}}})
    with _jobs_lock:
        job = next((j for j in _jobs.values() if j["taskId"] and j["taskId"] == params.get("taskId")), None)
    if job is None:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "Failed to retrieve task: Task not found"}})
    if method == "tasks/get":
        return reply_modern(mid, task_view(job, detailed=True))
    if method == "tasks/cancel":
        with _jobs_lock:
            if job["status"] == "running":
                job["status"], job["updated"], job["ended"] = "cancelled", time.time(), time.time()
        job["done"].set()
        return reply_modern(mid, {})
    return reply_modern(mid, {})  # tasks/update: no task of ours waits for input


def handle_modern(message, version, caps):
    method, mid, params = message.get("method"), message.get("id"), message.get("params") or {}
    if version not in SUPPORTED_VERSIONS:
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32022, "message": "Unsupported protocol version",
                     "data": {"supported": SUPPORTED_VERSIONS, "requested": version}}})
    if not isinstance(caps, dict):
        return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message":
                     "missing _meta io.modelcontextprotocol/clientCapabilities"}})
    if method == "server/discover":
        caps_out = {"tools": {"listChanged": MOTD}}
        if JOBS_ON:
            caps_out["extensions"] = {TASKS_EXT: {}}
        return reply_modern(mid, {"supportedVersions": SUPPORTED_VERSIONS, "capabilities": caps_out,
                                  "instructions": instructions(), "ttlMs": 0, "cacheScope": "private"})
    if method == "tools/list":
        tools = [{**t, "execution": {"taskSupport": "optional"}} if JOBS_ON and t["name"] == "exec" else t
                 for t in list_tools()]  # Claude Code offers the tasks extension only on calls to tools that say so
        return reply_modern(mid, {"tools": tools, "ttlMs": 0, "cacheScope": "private"})
    if method == "tools/call":
        return threading.Thread(target=call_tool_modern, args=(mid, params, caps), daemon=True).start()
    if method in ("tasks/get", "tasks/update", "tasks/cancel"):
        return task_request(mid, method, params, caps)
    if method == "subscriptions/listen":
        want = params.get("notifications") or {}
        if want.get("taskIds") and TASKS_EXT not in (caps.get("extensions") or {}):
            return send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32021, "message": "Missing required client capability",
                         "data": {"requiredCapabilities": {"extensions": {TASKS_EXT: {}}}}}})
        agreed = {k: v for k, v in want.items() if k in ("toolsListChanged", "taskIds")}
        with _subs_lock:
            _subs[mid] = agreed
        send({"jsonrpc": "2.0", "method": "notifications/subscriptions/acknowledged",
              "params": {"notifications": agreed, "_meta": {"io.modelcontextprotocol/subscriptionId": mid}}})
        return  # the stream stays open; it has no final reply until the process ends
    if method == "ping":
        return reply_modern(mid, {})
    send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})


def list_tools():
    tools = [{**t, "description": LOGIN_DESCRIPTION + machines_summary()} if t["name"] == "login" else t
             for t in TOOLS]  # the motd is read now, so a change since startup shows
    if MOTD:
        _motd_seen["text"] = _work_file("work/etc/motd")
    if os.environ.get("LVX_ALWAYS_LOAD", "1") != "0":  # ask Claude Code not to defer these behind tool search
        tools = [{**t, "_meta": {"anthropic/alwaysLoad": True}} for t in tools]
    return tools


def handle(message):
    method, mid = message.get("method"), message.get("id")
    if method is None and mid is not None:  # a reply to one of our requests
        with _pending_lock:
            waiter = _pending.get(mid)
        if waiter:
            waiter[1] = message
            waiter[0].set()
        return
    if mid is None:
        return  # notifications (initialized, cancelled, ...)
    modern = modern_request(message.get("params"))
    if modern is not None or method == "server/discover":
        return handle_modern(message, *(modern or (None, None)))
    if method == "initialize":
        CLIENT["legacy"] = True
        version = (message.get("params") or {}).get("protocolVersion") or "2025-06-18"
        CLIENT["capabilities"] = (message.get("params") or {}).get("capabilities") or {}
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": MOTD}},
            "serverInfo": {"name": SERVER_NAME, "title": SERVER_TITLE, "version": SERVER_VERSION},
            "instructions": instructions(),
        }})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": list_tools()}})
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
