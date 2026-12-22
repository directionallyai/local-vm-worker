#!/usr/bin/env python3
"""Acceptance probe of the installed bridge in local mode (`agent mcp serve --local`) against PILOT-CONTRACT.md.

    python3 -I bridge_smoke.py --agent /path/to/agent.py --vm /path/to/image-dir [-v]

The image directory holds rvvm, fw_jump.bin, Image and rootfs-std.erofs. The probe uses a throwaway HOME and state
directory only; it never touches ~/.directionally. About two minutes.

PASS    the contract's behaviour, observed.
CLOSED  a shortfall `smoke.py` reproduced in the prototype, now observed to be fixed.
ACCEPT  a shortfall the owner accepted for the pilot, observed to be as accepted.
FAIL    anything else. Exit status 1.
"""
import argparse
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

ARGS = None
TALLY = {"PASS": 0, "CLOSED": 0, "ACCEPT": 0, "FAIL": 0}
TMP = tempfile.mkdtemp(prefix="lvx-bridge-smoke-")


def report(kind, label, seen=""):
    TALLY[kind] += 1
    shown = kind == "FAIL" or ARGS.verbose
    print(f"{kind:6} {label}" + (f"\n         -> {str(seen)[:300]}" if shown and seen != "" else ""), flush=True)


def check(label, ok, seen="", kind="PASS"):
    report(kind if ok else "FAIL", label, seen)


class Bridge:
    def __init__(self, state, home=None):
        home = home or os.path.join(TMP, "home")
        os.makedirs(os.path.join(home, ".directionally"), exist_ok=True)
        link = os.path.join(home, ".directionally", "vm")
        if not os.path.islink(link) and not os.path.exists(link):
            os.symlink(os.path.abspath(ARGS.vm), link)
        env = {"PATH": os.environ["PATH"], "HOME": home, "DIRECTIONALLY_LOCAL_MACHINES": "1",
               "DIRECTIONALLY_MACHINES_DIR": state}
        self.err = open(os.path.join(TMP, "bridge.log"), "a")
        self.proc = subprocess.Popen([sys.executable, ARGS.agent, "mcp", "serve", "--local"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.err, text=True, bufsize=1, env=env)
        self.next_id = 0
        self.watchdog = threading.Timer(900, self.proc.kill)
        self.watchdog.daemon = True
        self.watchdog.start()

    def raw(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def read(self, want):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"the bridge exited (status {self.proc.poll()}); see {TMP}/bridge.log")
            reply = json.loads(line)
            if reply.get("id") == want and "method" not in reply:
                return reply

    def rpc(self, method, params=None):
        self.next_id += 1
        self.raw(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}))
        return self.read(self.next_id)

    def start(self):
        reply = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "bridge-smoke", "version": "0"}})
        self.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        return reply["result"]

    def tool(self, name, args):
        """(isError, text, raw reply)."""
        reply = self.rpc("tools/call", {"name": name, "arguments": args})
        if "error" in reply:
            return True, reply["error"]["message"], reply
        result = reply["result"]
        return result.get("isError", False), result["content"][0]["text"], reply

    def sh(self, command, machine="work", **args):
        error, text, _ = self.tool("exec", {"machine": machine, "command": command, **args})
        if error:
            return {"tool_error": text}
        return json.loads(text)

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


def current_tar(state):
    with open(os.path.join(state, "current")) as handle:
        revision = handle.read().split()[0]
    return os.path.join(state, f"work.{revision}.tar")


def protocol():
    bridge = Bridge(state_dir("proto"))
    try:
        init = bridge.start()
        check("initialize names the server directionally", init["serverInfo"]["name"] == "directionally", init)
        text = init.get("instructions", "")
        check("instructions are the contract text",
              text.startswith("Directionally gives you machines beyond this computer.") and text.endswith("discarded afterwards."), text)
        tools = bridge.rpc("tools/list")["result"]["tools"]
        check("local mode lists exactly login and exec", [t["name"] for t in tools] == ["login", "exec"], [t["name"] for t in tools])
        check("both tools carry anthropic/alwaysLoad",
              all(t.get("_meta", {}).get("anthropic/alwaysLoad") is True for t in tools))
        command = tools[1]["inputSchema"]["properties"]["command"]
        check("exec.command is a string or an argv array", [s["type"] for s in command["anyOf"]] == ["string", "array"], command)
        error, body, _ = bridge.tool("orient", {"what": "x"})
        check("cloud tools are not offered in local mode", error and "Unknown tool" in body, body)
    finally:
        bridge.close()


def pilot():
    state = state_dir("pilot")
    bridge = Bridge(state)
    try:
        bridge.start()
        error, login, _ = bridge.tool("login", {})
        check("login lists work and scratch", not error and "work" in login and "scratch" in login, login[:200])
        check("login names the lifetimes and that the network is open",
              "lost when this session ends" in login and "Fresh for every call" in login and "not isolated" in login, login[:300])

        r = bridge.sh("echo $((6*7)) | tr -d '\\n'")
        check("command string runs through a shell", r.get("stdout") == "42" and r.get("exit_code") == 0, r)
        r = bridge.sh(["printf", "%s|", "a b", "$HOME"])
        check("argv runs without a shell", r.get("stdout") == "a b|$HOME|", r)
        r = bridge.sh(["cat"], stdin="from stdin\n")
        check("stdin reaches the command", r.get("stdout") == "from stdin\n", r)
        error, text, _ = bridge.tool("exec", {"machine": "work", "command": "exit 3"})
        check("a non-zero exit is a result, not a tool error", not error and json.loads(text)["exit_code"] == 3, text)
        r = bridge.sh("pwd; echo $PATH; for c in sh bash python3 jq curl git sqlite3 apk; do command -v $c >/dev/null "
                      "|| echo MISSING $c; done; test -f /work/README && echo README; ls /work/bin >/dev/null && echo bin; "
                      "git -C /work log --oneline | wc -l")
        out = r.get("stdout", "").split("\n")
        check("cwd is /work, /work/bin on PATH, userland, README, bin and git history present",
              out[0] == "/work" and out[1].startswith("/work/bin:") and out[2:5] == ["README", "bin", "1"], r)
        r = bridge.sh("ls -A /work; test ! -e /work/.config && echo no-fixture")
        check("the default install has no fixture, token or sample job",
              r.get("stdout") == "README\nbin\nno-fixture\n" or r.get("stdout", "").split("\n")[:3] == [".git", "README", "bin"], r)

        for label, args in (("unknown machine", {"machine": "moon", "command": "true"}),
                            ("missing machine", {"command": "true"}),
                            ("missing command", {"machine": "work"}),
                            ("empty argv", {"machine": "work", "command": []}),
                            ("numeric command", {"machine": "work", "command": 7}),
                            ("non-numeric timeout", {"machine": "work", "command": "true", "timeout_seconds": "soon"}),
                            ("unknown argument", {"machine": "work", "command": "true", "background": True}),
                            ("stdin over 1 MiB", {"machine": "work", "command": "true", "stdin": "x" * ((1 << 20) + 1)})):
            error, body, _ = bridge.tool("exec", args)
            check(f"{label} is a tool error", error and isinstance(body, str), body)
        for value in (0, 0.01, 3601):
            error, body, _ = bridge.tool("exec", {"machine": "work", "command": "echo ran", "timeout_seconds": value})
            check(f"timeout_seconds={value} is rejected, not run", error and "ran" not in body, body)
        error, body, _ = bridge.tool("nope", {})
        check("unknown tool is a protocol error", error and "Unknown tool" in body, body)
        bridge.raw("{not json")
        check("an unparseable line gets -32700", bridge.read(None)["error"]["code"] == -32700)
        check("the bridge still answers afterwards", bridge.sh("echo ok").get("stdout") == "ok\n")

        r = bridge.sh("sleep 30", timeout_seconds=2)
        check("timeout kills the command and says so", r.get("timed_out") is True and r.get("seconds", 99) < 10, r)
        r = bridge.sh("sh -c 'sleep 600 & echo $! > /tmp/bg.pid; sleep 600'", timeout_seconds=2)
        pid = bridge.sh("cat /tmp/bg.pid").get("stdout", "").strip()
        alive = bridge.sh(f"kill -0 {pid} 2>/dev/null && echo alive || echo gone").get("stdout", "").strip()
        check("a timed-out command's child processes are killed too, and the machine stays usable",
              r.get("timed_out") is True and pid.isdigit() and alive == "gone", (r.get("timed_out"), pid, alive))
        marker = os.path.join(TMP, "host-only-marker.txt")
        with open(marker, "w") as handle:
            handle.write("host secret")
        r = bridge.sh(f"cat {marker} 2>&1; ls /home /mnt /host 2>&1; mount | grep -ci -e 9p -e virtiofs -e fuse")
        out = r.get("stdout", "")
        check("host files are not visible in the guest: no host mount, no host path, empty /home",
              "host secret" not in out and "No such file" in out and out.strip().endswith("0"), out[:300])
        bridge.sh("echo w > /tmp/work-only")
        r = bridge.sh("cat /tmp/work-only 2>/dev/null || echo absent", "scratch")
        check("scratch cannot see work's processes or /tmp (no cross-machine access)", r.get("stdout") == "absent\n", r)
        error, text, _ = bridge.tool("exec", {"machine": "work", "command": "head -c 300000 /dev/zero | tr '\\0' x; "
                                              "head -c 300000 /dev/zero | tr '\\0' y >&2; exit 7"})
        r = json.loads(text)
        check("a large reply stays under 60,000 characters and keeps the exit status",
              not error and len(text) <= 60000 and r["exit_code"] == 7 and r["truncated"] == ["stderr", "stdout"],
              (len(text), r.get("exit_code"), r.get("truncated")))

        blob = bytes(range(256)) * 16
        r = bridge.sh("base64 -d > in.bin && base64 in.bin", stdin=base64.b64encode(blob).decode())
        check("binary round trip through stdin/stdout as base64", base64.b64decode(r.get("stdout", "")) == blob)
        r = bridge.sh("cat in.bin")
        check("raw binary on stdout is flagged as altered (was silent in the prototype)", r.get("lossy") == ["stdout"], r, "CLOSED")

        bridge.sh("echo kept > note; echo gone > /tmp/note; printf '#!/bin/sh\\n# say hi\\necho hi\\n' > bin/hi; chmod +x bin/hi")
        check("/tmp lasts while the work machine runs", bridge.sh("cat /tmp/note").get("stdout") == "gone\n")
        a = bridge.sh("echo s > /work/note; cat /work/note; test -e /work/README || echo blank", "scratch")
        b = bridge.sh("cat /work/note 2>/dev/null || echo fresh", "scratch")
        check("scratch starts without the work files", "blank" in a.get("stdout", ""), a)
        check("scratch is fresh on every call", b.get("stdout") == "fresh\n" and a.get("instance_id") != b.get("instance_id"), b)
        check("scratch writes do not reach work", bridge.sh("cat note").get("stdout") == "kept\n")
        r = bridge.sh("curl -s -m 20 -o /dev/null -w '%{http_code}' https://example.com", "scratch")
        check("scratch reaches the public internet", r.get("stdout") == "200", r)
        r = bridge.sh("id -u")
        check("commands run as guest root (accepted, stated in login)", r.get("stdout") == "0\n", r, "ACCEPT")
        error, login, _ = bridge.tool("login", {})
        check("login lists the kept tool with its line-2 comment", "hi: say hi" in login, login)
    finally:
        bridge.close()

    bridge = Bridge(state)
    try:
        bridge.start()
        r = bridge.sh("cat note; hi; git log --oneline | wc -l; cat /tmp/note 2>/dev/null || echo no-tmp")
        lines = r.get("stdout", "").split("\n")
        check("a new process reads the earlier file and runs the kept tool", lines[:2] == ["kept", "hi"], r)
        check("/work has its git history", lines[2].strip().isdigit() and int(lines[2]) >= 1, r)
        check("/tmp does not survive the process", lines[3] == "no-tmp", r)
    finally:
        bridge.close()


def lan_address():
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        return probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()


def egress():
    ip = lan_address()
    if not ip or ip.startswith("127."):
        print("SKIP   host-reachability checks: no non-loopback IPv4 address")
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
    bridge = Bridge(state_dir("egress"))
    try:
        bridge.start()
        for machine in ("work", "scratch"):
            r = bridge.sh(f"curl -s -m 5 http://{ip}:{port}/ || echo refused", machine)
            check(f"{machine} reaches a service on this host's network address (accepted: full egress)",
                  r.get("stdout") == "host-only", r, "ACCEPT")
    finally:
        bridge.close()
        listener.close()


def state_safety():
    state = state_dir("race")
    first, second = Bridge(state), Bridge(state)
    try:
        first.start()
        second.start()
        first.sh("true")
        second.sh("true")
        first.sh("echo 1 > from-first")
        second.sh("echo 2 > from-second")  # restores what the first kept, then adds its own
    finally:
        first.close()
        second.close()
    third = Bridge(state)
    try:
        third.start()
        r = third.sh("ls from-* 2>/dev/null")
        check("two processes on one state directory: neither one's file is lost (was silent loss)",
              r.get("stdout") == "from-first\nfrom-second\n", r, "CLOSED")
    finally:
        third.close()

    state = state_dir("unwritable")
    bridge = Bridge(state)
    try:
        bridge.start()
        bridge.sh("echo good > note")
        before = sha256(current_tar(state))
        os.chmod(state, 0o500)
        error, body, _ = bridge.tool("exec", {"machine": "work", "command": "echo newer > note"})
        check("a failed save is a tool error that says it was not saved", error and "not saved" in body, body)
        check("a failed save keeps the last good state", sha256(current_tar(state)) == before)
        os.chmod(state, 0o700)
        r = bridge.sh("cat note")
        check("the next call after a failed save starts from the last kept state", r.get("stdout") == "good\n", r)
    finally:
        if os.path.isdir(state):
            os.chmod(state, 0o700)
        bridge.close()

    state = state_dir("corrupt")
    bridge = Bridge(state)
    try:
        bridge.start()
        bridge.sh("echo good > note")
    finally:
        bridge.close()
    path = current_tar(state)
    with open(path, "wb") as handle:
        handle.write(b"not a tar archive" * 100)
    before = sha256(path)
    bridge = Bridge(state)
    try:
        init = bridge.start()
        check("a corrupt state file does not stop the server", bool(init), init)
        error, body, _ = bridge.tool("exec", {"machine": "work", "command": "ls"})
        check("a corrupt state file fails work calls with a message (was a silent startup stop)",
              error and "corrupt" in body, body, "PASS")
        r = bridge.sh("echo still-works", "scratch")
        check("scratch keeps working with corrupt work state", r.get("stdout") == "still-works\n", r)
        check("a corrupt state file is left as it was and never seeded over", sha256(path) == before)
    finally:
        bridge.close()


def main():
    global ARGS
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", required=True, help="path to agent.py (the installed runtime)")
    parser.add_argument("--vm", required=True, help="image directory (rvvm, fw_jump.bin, Image, rootfs-std.erofs)")
    parser.add_argument("-v", "--verbose", action="store_true")
    ARGS = parser.parse_args()
    for name in ("rvvm", "fw_jump.bin", "Image", "rootfs-std.erofs"):
        path = os.path.join(ARGS.vm, name)
        if not os.path.isfile(path):
            sys.exit(f"missing {path}")
        print(f"sha256  {sha256(path)[:16]}  {name}")
    print(f"host    {platform.system()} {platform.release()} {platform.machine()}, Python {platform.python_version()}\n")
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
    print("\n" + ", ".join(f"{n} {k}" for k, n in TALLY.items()) + (f" (logs kept in {TMP})" if TALLY["FAIL"] else ""))
    sys.exit(1 if TALLY["FAIL"] else 0)


if __name__ == "__main__":
    main()
