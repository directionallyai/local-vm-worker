#!/usr/bin/env python3
"""End-to-end check: start server.py over stdio, log in, exec in both machines, read the metadata service."""
import json
import os
import subprocess
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
proc = subprocess.Popen([sys.executable, "-I", os.path.join(here, "server.py")], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, text=True, bufsize=1)
next_id = 0


def rpc(method, params=None):
    global next_id
    next_id += 1
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": next_id, "method": method, "params": params or {}}) + "\n")
    while True:
        reply = json.loads(proc.stdout.readline())
        if reply.get("id") == next_id:
            return reply


def call(name, **args):
    started = time.monotonic()
    result = rpc("tools/call", {"name": name, "arguments": args})["result"]
    body = result.get("structuredContent") or result["content"][0]["text"]
    print(f"--- {name} {json.dumps(args)} ({time.monotonic() - started:.1f}s)\n{json.dumps(body, indent=1)}\n")
    return body


failures = []


def check(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        failures.append(label)


init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "smoke", "version": "0"}})
check("initialize", init["result"]["serverInfo"]["name"] == "lvx")
proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
check("tools/list", [t["name"] for t in rpc("tools/list")["result"]["tools"]] == ["login", "exec"])

login = call("login")
check("login lists session and ephemeral", [m["name"] for m in login["machines"]] == ["session", "ephemeral"])

r = call("exec", machine="session", argv=["uname", "-a"])
check("session uname", r.get("exit_code") == 0 and "riscv64" in r.get("stdout", ""))
call("exec", machine="session", argv=["sh", "-c", "echo kept > /work/note"])
r = call("exec", machine="session", argv=["cat", "/work/note"])
check("session state persists", r.get("stdout") == "kept\n")
r = call("exec", machine="session", argv=["sh", "-c", "wget -qO- http://169.254.169.254/latest/meta-data/machine"])
check("imds machine (session)", r.get("stdout") == "session")
r = call("exec", machine="session",
         argv=["sh", "-c", "T=$(wget -qO- --method=PUT http://metadata/latest/api/token 2>/dev/null || true); "
                           "wget -qO- http://metadata/latest/dynamic/instance-identity/document"])
check("imds document by name", '"mcp-session-id"' in r.get("stdout", ""))
r = call("exec", machine="session", argv=["cat"], stdin="from stdin\n")
check("stdin", r.get("stdout") == "from stdin\n")
r = call("exec", machine="session", argv=["no-such-command"])
check("exec failure reported", bool(r.get("error")))
r = call("exec", machine="session", argv=["sleep", "30"], timeout_seconds=2)
check("timeout kills", r.get("timed_out") is True)

r1 = call("exec", machine="ephemeral", argv=["sh", "-c", "echo hi > /work/note; wget -qO- http://169.254.169.254/latest/meta-data/instance-id"])
r2 = call("exec", machine="ephemeral", argv=["sh", "-c", "cat /work/note 2>&1; true"])
check("ephemeral is fresh each call", r1.get("stdout") != r2.get("instance_id") and "No such file" in r2.get("stdout", ""))

proc.stdin.close()
proc.wait(30)
print("\nFAILED: " + ", ".join(failures) if failures else "\nALL PASS")
sys.exit(1 if failures else 0)
