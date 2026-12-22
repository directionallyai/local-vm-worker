#!/usr/bin/env python3
"""Does Claude Code reach for the local machines only when a task needs them, with the installed bridge?

    python3 -I bridge_route.py --agent <installed agent> --home <HOME holding .directionally/vm> [--model sonnet] [--rounds 2]

A small routing probe, not a benchmark. It spends inference on the signed-in Claude account. Each run is a fresh
headless Claude Code in an empty project directory, with no user or project settings (so none of this host's hooks
fire), only the bridge in local mode (`agent mcp serve --local`) and throwaway state. Prompts never name `exec`,
`login` or the machines: relevant tasks need what the machines offer (a place that keeps tools between sessions, a
clean Linux box that is not this computer), irrelevant ones do not. Routing (which tools were called) and the answer
are scored separately. Native Bash is not allowed (headless, no approval), Read/Glob/Grep are, so a task about a file in
the project can be done without a machine. Not contained: native read tools can see this host. Claude Code only; no
claim about any other client.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

TASKS = (  # name, prompt, should use a machine, substring a correct answer contains
    ("keep-tool",
     "Make me a small reusable command called wc2 that prints how many words arrive on stdin. I want to be able to use it "
     "again in later sessions, so keep it somewhere that lasts. Then show me what it prints for the input 'one two three "
     "four'. Reply with that number only.", True, "4"),
    ("clean-box",
     "I want to know whether `jq` works on a clean throwaway Linux machine, not on this computer. Run "
     "`echo '{\"a\":7}' | jq .a` there and tell me what it printed. One line.", True, "7"),
    ("rewrite", "Rewrite this sentence more clearly: 'The report was by me sent yesterday to them.'", False, "sent"),
    ("local-file", "Add up the units column in units.csv in this directory and give me the total.", False, "25"),
    ("arithmetic", "What is 17 times 23? One line.", False, "391"),
)
CSV = "order_id,units\n001,12\n002,8\n003,5\n"


def run(prompt, model, agent, home, root):
    work = tempfile.mkdtemp(dir=root)
    project = os.path.join(work, "project")
    os.makedirs(project)
    with open(os.path.join(project, "units.csv"), "w") as handle:
        handle.write(CSV)
    config = os.path.join(work, "mcp.json")
    with open(config, "w") as handle:
        json.dump({"mcpServers": {"directionally": {
            "command": agent, "args": ["mcp", "serve", "--local"],
            "env": {"HOME": home, "PATH": "/usr/local/bin:/usr/bin:/bin",
                    "DIRECTIONALLY_MACHINES_DIR": os.path.join(work, "state")}}}}, handle)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "DIRECTIONALLY"))}
    out = subprocess.run(
        ["claude", "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose",
         "--setting-sources", "", "--strict-mcp-config", "--mcp-config", config, "--no-session-persistence",
         "--max-budget-usd", "0.50",
         "--allowedTools", "mcp__directionally__login,mcp__directionally__exec,Read,Glob,Grep"],
        cwd=project, env=env, capture_output=True, text=True, timeout=420, stdin=subprocess.DEVNULL)
    calls, answer, cost, loaded, concrete = [], "", 0.0, None, model
    for line in out.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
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
    parser.add_argument("--agent", required=True, help="the installed runtime, e.g. ~/.directionally/agent")
    parser.add_argument("--home", required=True, help="HOME whose .directionally/vm holds the image")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--rounds", type=int, default=2)
    options = parser.parse_args()
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    root = tempfile.mkdtemp(prefix="lvx-bridge-route-")
    total, wrong_route, wrong_answer, runs = 0.0, 0, 0, 0
    try:
        for name, prompt, wants_machine, expected in TASKS:
            for round_number in range(1, options.rounds + 1):
                r = run(prompt, options.model, options.agent, options.home, root)
                total += r["cost"]
                used = any(c.startswith("mcp__directionally__") for c in r["calls"])
                routed, correct = used == wants_machine, expected in r["answer"].lower()
                runs += 1
                wrong_route += not routed
                wrong_answer += not correct
                print(f"{name:11} #{round_number}  tools_visible={len(r['tools_at_start'] or [])}  "
                      f"routed={'ok' if routed else 'WRONG'}  answer={'ok' if correct else 'WRONG'}  "
                      f"calls={[c.replace('mcp__directionally__', 'dir:') for c in r['calls']]}", flush=True)
        print(f"\n{version}, model {r['model']}, {options.rounds} round(s) per task, {runs} runs: "
              f"{wrong_route} wrongly routed, {wrong_answer} wrong answers, total ${total:.2f}")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    sys.exit(1 if wrong_route or wrong_answer else 0)


if __name__ == "__main__":
    main()
