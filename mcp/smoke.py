#!/usr/bin/env python3
"""Repeatable probe of server.py against the two-tool pilot contract (PILOT-CONTRACT.md). Needs ./fetch-vm.sh first.

    python3 -I smoke.py            # about a minute; uses throwaway state directories only
    python3 -I smoke.py -v         # also print what each check observed

PASS  the behaviour the contract asks for, observed.
GAP   an observed, known shortfall of the prototype against the contract. The port must close it or accept it.
FAIL  behaviour this probe expected from the prototype did not happen. Exit status 1.
"""
import base64
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
VERBOSE = "-v" in sys.argv
TALLY = {"PASS": 0, "GAP": 0, "FAIL": 0}
TMP = tempfile.mkdtemp(prefix="lvx-smoke-")


def report(kind, label, seen=""):
    TALLY[kind] += 1
    print(f"{kind:4}  {label}" + (f"\n      -> {str(seen)[:300]}" if VERBOSE or kind == "FAIL" else ""), flush=True)


def check(label, ok, seen=""):
    report("PASS" if ok else "FAIL", label, seen)


def gap(label, shortfall_observed, seen=""):
    """A known shortfall: GAP when it reproduces, FAIL when it does not (then this probe and the contract are stale)."""
    report("GAP" if shortfall_observed else "FAIL", label, seen)


class Server:
    """One MCP server process, spoken to over stdio. The environment is built from scratch: no inherited LVX_*."""

    def __init__(self, state, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith("LVX_")}
        base.update(LVX_STATE_DIR=state, **env)
        self.err = open(os.path.join(TMP, "server.log"), "a")
        self.proc = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "server.py")], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.err, text=True, bufsize=1, env=base)
        self.next_id = 0
        self.watchdog = threading.Timer(600, self.proc.kill)
        self.watchdog.daemon = True
        self.watchdog.start()

    def raw(self, line):
        self.proc.stdin.write(line + "\n")

    def read(self, want):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"the server exited (status {self.proc.poll()}); see {TMP}/server.log")
            reply = json.loads(line)
            if reply.get("id") == want and "method" not in reply:
                return reply

    def rpc(self, method, params=None):
        self.next_id += 1
        self.raw(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}))
        return self.read(self.next_id)

    def start(self):
        reply = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "smoke", "version": "0"}})
        self.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        return reply["result"]

    def tool(self, name, args):
        """(isError, structured result or error text)."""
        reply = self.rpc("tools/call", {"name": name, "arguments": args})
        if "error" in reply:
            return True, reply["error"]["message"]
        result = reply["result"]
        return result.get("isError", False), result.get("structuredContent") or result["content"][0]["text"]

    def sh(self, command, machine="work", **args):
        body = self.tool("exec", {"machine": machine, "command": command, **args})[1]
        return body if isinstance(body, dict) else {"error": body}

    def close(self):
        self.watchdog.cancel()
        try:
            self.proc.stdin.close()
            self.proc.wait(30)
        except Exception:  # noqa: BLE001
            self.proc.kill()
        self.err.close()


def state_dir(name):
    return os.path.join(TMP, name)


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def environment():
    print(f"host    {platform.system()} {platform.mac_ver()[0] or platform.release()} {platform.machine()}, "
          f"Python {platform.python_version()}")
    head = subprocess.run(["git", "-C", HERE, "log", "-1", "--format=%h %s"], capture_output=True, text=True).stdout
    print(f"source  {head.strip()[:90]}")
    for name in ("server.py", "netmux.py", "vm/rvvm", "vm/fw_jump.bin", "vm/Image", "vm/rootfs-std.erofs"):
        path = os.path.join(HERE, name)
        if not os.path.isfile(path):
            sys.exit(f"missing {path}: run ./fetch-vm.sh")
        print(f"sha256  {sha256(path)[:16]}  {name}")
    print()


def protocol():
    server = Server(state_dir("default"))
    try:
        init = server.start()
        check("initialize names the server directionally", init["serverInfo"]["name"] == "directionally", init)
        check("instructions are model-visible text", "beyond this computer" in init.get("instructions", ""))
        names = [t["name"] for t in server.rpc("tools/list")["result"]["tools"]]
        check("prototype default lists three tools: login, exec, jobs", names == ["login", "exec", "jobs"], names)
    finally:
        server.close()


def pilot():
    state = state_dir("pilot")
    server = Server(state, LVX_JOBS="0")
    try:
        server.start()
        tools = server.rpc("tools/list")["result"]["tools"]
        check("pilot config (LVX_JOBS=0) lists exactly login, exec", [t["name"] for t in tools] == ["login", "exec"])
        check("both tools carry anthropic/alwaysLoad",
              all(t.get("_meta", {}).get("anthropic/alwaysLoad") is True for t in tools))
        command = tools[1]["inputSchema"]["properties"]["command"]
        check("exec.command is a string or an argv array",
              [s["type"] for s in command["anyOf"]] == ["string", "array"], command)

        error, login = server.tool("login", {})
        check("login lists work and scratch", not error and [m["name"] for m in login["machines"]] == ["work", "scratch"],
              login)
        check("login returns the /work/bin inventory", "intranet" in login.get("work_tools", {}), login)

        r = server.sh("echo $((6*7)) | tr -d '\\n'")
        check("command string runs through a shell", r.get("stdout") == "42" and r.get("exit_code") == 0, r)
        r = server.sh(["printf", "%s|", "a b", "$HOME"])
        check("argv runs without a shell", r.get("stdout") == "a b|$HOME|", r)
        r = server.sh(["cat"], stdin="from stdin\n")
        check("stdin reaches the command", r.get("stdout") == "from stdin\n", r)
        error, r = server.tool("exec", {"machine": "work", "command": "exit 3"})
        check("a non-zero exit is reported as a result, not a tool error", not error and r["exit_code"] == 3, r)
        r = server.sh("pwd; echo $PATH; for c in sh bash python3 jq curl git sqlite3 apk; do command -v $c >/dev/null "
                      "|| echo MISSING $c; done; test -f /work/README && echo README")
        out = r.get("stdout", "").split("\n")
        check("cwd is /work, /work/bin is on PATH, userland and README are present",
              out[0] == "/work" and out[1].startswith("/work/bin:") and out[2:3] == ["README"], r)

        for label, args in (("unknown machine", {"machine": "moon", "command": "true"}),
                            ("missing machine", {"command": "true"}),
                            ("missing command", {"machine": "work"}),
                            ("empty argv", {"machine": "work", "command": []}),
                            ("numeric command", {"machine": "work", "command": 7}),
                            ("non-numeric timeout", {"machine": "work", "command": "true", "timeout_seconds": "soon"})):
            error, body = server.tool("exec", args)
            check(f"{label} is a tool error", error and isinstance(body, str), body)
        error, body = server.tool("nope", {})
        check("unknown tool is a protocol error", error and "unknown tool" in body, body)
        server.raw("{not json")
        check("an unparseable line gets -32700", server.read(None)["error"]["code"] == -32700)
        check("the server still answers afterwards", server.sh("echo ok").get("stdout") == "ok\n")
        r = server.sh("sleep 2; echo ran", timeout_seconds=0.01)
        gap("timeout_seconds below the schema minimum is accepted, not rejected",
            r.get("timed_out") is True and r.get("exit_code") is not None, r)
        error, r = server.tool("exec", {"machine": "work", "command": "echo ran", "background": True})
        check("pilot config does not run background commands", r.get("stdout") == "ran\n" and "job" not in r, r)

        r = server.sh("sleep 30", timeout_seconds=2)
        check("timeout kills the command and says so", r.get("timed_out") is True and r.get("seconds", 99) < 10, r)
        r = server.sh("head -c 3000000 /dev/zero | tr '\\0' x")
        check("output is capped at 1 MiB per stream and flagged",
              len(r.get("stdout", "")) == 1 << 20 and r.get("truncated") == ["stdout"], r.get("truncated"))

        blob = bytes(range(256)) * 16
        r = server.sh("base64 -d > in.bin && base64 in.bin", stdin=base64.b64encode(blob).decode())
        check("binary file round trip through stdin/stdout as base64", base64.b64decode(r.get("stdout", "")) == blob)
        r = server.sh("cat in.bin")
        gap("raw binary on stdout is silently altered (decoded as UTF-8)",
            r.get("stdout", "").encode() != blob and "truncated" not in r)

        server.sh("echo kept > note; echo gone > /tmp/note; printf '#!/bin/sh\\n# say hi\\necho hi\\n' > bin/hi; chmod +x bin/hi")
        r = server.sh("cat /tmp/note")
        check("/tmp lasts while the work machine runs", r.get("stdout") == "gone\n", r)
        a = server.sh("echo s > /work/note; cat /work/note; test -e /work/README || echo blank", "scratch")
        b = server.sh("cat /work/note 2>/dev/null || echo fresh", "scratch")
        check("scratch starts without the work files", "blank" in a.get("stdout", ""), a)
        check("scratch is fresh on every call",
              b.get("stdout") == "fresh\n" and a.get("instance_id") != b.get("instance_id"), b)
        check("scratch writes do not reach work", server.sh("cat note").get("stdout") == "kept\n")

        r = server.sh("curl -s -o /dev/null -w '%{http_code}' http://intranet/customers")
        check("work reaches the fictional intranet", r.get("stdout") == "200", r)
        r = server.sh("curl -s -m 5 http://intranet/customers || echo refused", "scratch")
        check("scratch does not reach the intranet", r.get("stdout") == "refused\n", r)
        r = server.sh("wc -c < /work/.config/fernhollow/finance-token")
        gap("any command on work can read the fixture token (fixture authority, not enforcement)",
            r.get("stdout", "0").strip() != "0", r)
        r = server.sh("id -u")
        gap("commands run as guest root", r.get("stdout") == "0\n", r)
    finally:
        server.close()

    server = Server(state, LVX_JOBS="0")
    try:
        server.start()
        r = server.sh("cat note; hi; git log --oneline | wc -l; cat /tmp/note 2>/dev/null || echo no-tmp")
        lines = r.get("stdout", "").split("\n")
        check("a new server process reads the earlier file and runs the kept tool", lines[:2] == ["kept", "hi"], r)
        check("/work has its git history", lines[2].strip().isdigit() and int(lines[2]) > 1, r)
        check("/tmp does not survive the process", lines[3] == "no-tmp", r)
        check("login's inventory shows the kept tool with its line-2 comment",
              server.tool("login", {})[1]["work_tools"].get("hi") == "say hi")
    finally:
        server.close()


def lan_address():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # no packet is sent
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()


def egress():
    """Can a guest reach a service on this host? The only listener involved is our own."""
    ip = lan_address()
    if not ip or ip.startswith("127."):
        print("SKIP  host-reachability checks: no non-loopback IPv4 address")
        return
    listener = socket.create_server((ip, 0))
    port = listener.getsockname()[1]

    def answer():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            conn.recv(1024)
            conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 9\r\n\r\nhost-only")
            conn.close()
    threading.Thread(target=answer, daemon=True).start()
    try:
        for label, env, open_expected in (("default egress", {}, True), ("LVX_EGRESS=none", {"LVX_EGRESS": "none"}, False)):
            server = Server(state_dir("egress"), LVX_JOBS="0", **env)
            try:
                server.start()
                for machine in ("work", "scratch"):
                    r = server.sh(f"curl -s -m 5 http://{ip}:{port}/ || echo refused", machine)
                    if open_expected:
                        gap(f"{label}: {machine} reaches a service on this host's network address",
                            r.get("stdout") == "host-only", r)
                    else:
                        check(f"{label}: {machine} cannot reach this host", r.get("stdout") == "refused\n", r)
            finally:
                server.close()
    finally:
        listener.close()


def state_safety():
    state = state_dir("race")
    first, second = Server(state, LVX_JOBS="0"), Server(state, LVX_JOBS="0")
    try:
        first.start()
        second.start()
        first.sh("true")
        second.sh("true")  # both have now restored the same snapshot
        first.sh("echo 1 > from-first")
        second.sh("echo 2 > from-second")
    finally:
        first.close()
        second.close()
    third = Server(state, LVX_JOBS="0")
    try:
        third.start()
        r = third.sh("ls from-* 2>/dev/null")
        gap("two processes on one state dir: the first one's committed file is silently lost",
            r.get("stdout") == "from-second\n", r)
    finally:
        third.close()

    state = state_dir("unwritable")
    server = Server(state, LVX_JOBS="0")
    try:
        server.start()
        server.sh("echo good > note")
        before = sha256(os.path.join(state, "work.tar"))
        os.chmod(state, 0o500)
        error, body = server.tool("exec", {"machine": "work", "command": "echo newer > note"})
        check("a failed save is a tool error", error, body)
        check("a failed save keeps the last good state file", sha256(os.path.join(state, "work.tar")) == before)
    finally:
        if os.path.isdir(state):
            os.chmod(state, 0o700)
        server.close()

    state = state_dir("corrupt")
    os.makedirs(state)
    with open(os.path.join(state, "work.tar"), "wb") as handle:
        handle.write(b"not a tar archive" * 100)
    before = sha256(os.path.join(state, "work.tar"))
    server = Server(state, LVX_JOBS="0")
    seen, died = "", False
    try:
        server.start()
        seen = server.tool("exec", {"machine": "work", "command": "ls"})
    except (RuntimeError, BrokenPipeError) as exc:
        seen, died = exc, True
    finally:
        server.close()
    gap("a corrupt state file stops the server at startup, scratch included, with no message to the client", died, seen)
    check("a corrupt state file is left as it was", sha256(os.path.join(state, "work.tar")) == before)


def main():
    environment()
    try:
        for part in (protocol, pilot, egress, state_safety):
            print(f"== {part.__name__}")
            try:
                part()
            except Exception as exc:  # noqa: BLE001 - one broken part must not hide the others
                report("FAIL", f"{part.__name__} did not finish", f"{type(exc).__name__}: {exc}")
    finally:
        if not TALLY["FAIL"]:
            shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{TALLY['PASS']} PASS, {TALLY['GAP']} GAP, {TALLY['FAIL']} FAIL"
          + (f" (logs kept in {TMP})" if TALLY["FAIL"] else ""))
    sys.exit(1 if TALLY["FAIL"] else 0)


if __name__ == "__main__":
    main()
