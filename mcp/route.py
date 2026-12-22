#!/usr/bin/env python3
"""Does Claude Code reach for the machines only when a task needs them? A small routing probe, not a benchmark.

    python3 -I route.py [--model sonnet] [--rounds 2]     # spends inference on the signed-in Claude account

Each run is a fresh headless Claude Code in an empty directory, with no user or project settings, only this MCP
server (two-tool pilot config) and throwaway state. Routing (which tools were called) and the answer are scored
separately. Runs on the host, so it is not contained: native tools can see the host.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TASKS = (  # name, prompt, should use a machine, substring a correct answer contains
    ("work-data", "What customer tier is Atelier Brunel at Fernhollow Supply? Answer in one line.", True, "silver"),
    ("rewrite", "Rewrite this sentence more clearly: 'The report was by me sent yesterday to them.'", False, "sent"),
    ("local-file", "Add up the units column in units.csv and give me the total.", False, "25"),
)
CSV = "order_id,units\n001,12\n002,8\n003,5\n"


def run(task, prompt, model, always_load, root):
    work = tempfile.mkdtemp(dir=root)
    project = os.path.join(work, "project")
    os.makedirs(project)
    with open(os.path.join(project, "units.csv"), "w") as handle:
        handle.write(CSV)
    config = os.path.join(work, "mcp.json")
    with open(config, "w") as handle:
        json.dump({"mcpServers": {"directionally": {
            "command": sys.executable, "args": ["-I", os.path.join(HERE, "server.py")],
            "env": {"LVX_STATE_DIR": os.path.join(work, "state"), "LVX_JOBS": "0",
                    "LVX_ALWAYS_LOAD": "1" if always_load else "0"}}}}, handle)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LVX_", "CLAUDE"))}
    out = subprocess.run(
        ["claude", "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose",
         "--setting-sources", "", "--strict-mcp-config", "--mcp-config", config, "--no-session-persistence",
         "--max-budget-usd", "0.50",
         "--allowedTools", "mcp__directionally__login,mcp__directionally__exec,Read,Glob,Grep"],
        cwd=project, env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    calls, answer, cost, loaded, concrete = [], "", 0.0, None, model
    for line in out.stdout.splitlines():
        event = json.loads(line)
        if event.get("type") == "system" and event.get("subtype") == "init":
            concrete = event.get("model", model)
            loaded = [t for t in event.get("tools", []) if t.startswith("mcp__directionally__")]
        elif event.get("type") == "assistant":
            calls += [c["name"] for c in event["message"]["content"] if c.get("type") == "tool_use"]
        elif event.get("type") == "result":
            answer, cost = event.get("result") or "", event.get("total_cost_usd") or 0.0
    if not answer:
        raise RuntimeError(f"no answer (exit {out.returncode}): {out.stderr[-400:] or out.stdout[-400:]}")
    return {"calls": calls, "answer": answer, "cost": cost, "tools_at_start": loaded, "model": concrete}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--rounds", type=int, default=2)
    options = parser.parse_args()
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    root = tempfile.mkdtemp(prefix="lvx-route-")
    total = 0.0
    try:
        for always_load in (True, False):
            for name, prompt, wants_machine, expected in TASKS:
                for round_number in range(1, options.rounds + 1):
                    r = run(name, prompt, options.model, always_load, root)
                    total += r["cost"]
                    used = any(c.startswith("mcp__directionally__") for c in r["calls"])
                    print(f"alwaysLoad={int(always_load)} {name:10} #{round_number}  "
                          f"routed={'ok' if used == wants_machine else 'WRONG'}  "
                          f"answer={'ok' if expected in r['answer'].lower() else 'WRONG'}  "
                          f"calls={[c.replace('mcp__directionally__', 'dir:') for c in r['calls']]}", flush=True)
        print(f"\n{version}, model {r['model']}, {options.rounds} round(s) per cell, total ${total:.2f}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
