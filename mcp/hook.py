#!/usr/bin/env python3
"""Claude Code Stop hook for the directionally MCP server (stdlib only; install.py registers it).

`hook.py stop`: after a response whose turn used tools, ask Claude once for a lab journal entry. It blocks the stop
with a reason, so Claude continues for one more turn after its answer is already on screen; `stop_hook_active`
keeps it from asking twice. A turn without tool calls ("what is 2+2?") is left alone. Any failure is silent: a
hook must never disturb a session.

In the evaluation (AGENT-USAGE.md §6.5, §6.6) this hook started a journal in every long session, journaled more work
tasks than the journal sentence in the server instructions alone, and had Haiku and Sonnet journal most of their
local tasks too. install.py keeps the sentence as well: it costs a few tokens and hurt nothing measurable.
"""
import json
import sys

REASON = ("Journal your activities for later reuse; the machines contain instructions for lab journal writing. "
          "If nothing from this task is worth keeping, just stop.")
MAX_STDIN = 262144


def tool_calls_this_turn(transcript_path):
    """Tool calls since the last prompt the user typed (a user message whose content is a plain string)."""
    count = 0
    with open(transcript_path, encoding="utf-8") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") or {}
            if entry.get("type") == "user" and isinstance(message.get("content"), str):
                count = 0
            elif entry.get("type") == "assistant" and isinstance(message.get("content"), list):
                count += sum(1 for c in message["content"] if isinstance(c, dict) and c.get("type") == "tool_use")
    return count


def stop():
    try:
        data = json.loads(sys.stdin.read(MAX_STDIN) or "null")
    except ValueError:
        return
    if not isinstance(data, dict) or data.get("stop_hook_active") is not False:
        return  # already continuing because of a stop hook, or unreadable: stay quiet
    try:
        if not tool_calls_this_turn(data["transcript_path"]):
            return
    except (OSError, KeyError, TypeError):
        return
    sys.stdout.write(json.dumps({"decision": "block", "reason": REASON}) + "\n")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["stop"]:
            stop()
    except Exception:  # noqa: BLE001 - never fail a session
        pass
    sys.exit(0)
