#!/usr/bin/env python3
"""Install the directionally MCP server into Claude Code, for this user (stdlib only).

  python3 install.py              register the server and its Stop hook
  python3 install.py --uninstall  remove both

Two things are written, both in user scope:
  1. The MCP server, via `claude mcp add -s user directionally -e LVX_JOURNAL=1 -- python3 -I <server.py>`.
     LVX_JOURNAL=1 gives the work machine its lab journal (README, login line) and one sentence about it in the
     server instructions; the hook below asks again after each turn that used tools.
  2. A Stop hook in Claude Code's settings.json (~/.claude/settings.json, or $CLAUDE_CONFIG_DIR/settings.json):
     `python3 -I <hook.py> stop`, see hook.py. The file is merged, never rewritten wholesale: other keys and hooks
     are kept, an entry this installer wrote earlier is replaced (also after the folder moved), and a file that
     does not parse is left alone.
Running it again is safe. Remove the hook by hand by deleting the entry whose command ends in `hook.py stop`.
"""
import json
import os
import shutil
import subprocess
import sys

NAME = "directionally"
HERE = os.path.dirname(os.path.realpath(__file__))
SERVER = os.path.realpath(os.path.join(HERE, "server.py"))
HOOK = os.path.realpath(os.path.join(HERE, "hook.py"))
SERVER_ENV = {"LVX_JOURNAL": "1"}
HOOK_TIMEOUT = 10  # seconds; the hook only reads stdin and the transcript


def settings_path():
    home = os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(home, "settings.json")


def hook_command():
    return f"{sys.executable} -I {HOOK} stop"


def ours(hook):
    """A hook entry this installer wrote, wherever the folder was at the time."""
    command = hook.get("command") if isinstance(hook, dict) else None
    return isinstance(command, str) and command.endswith("hook.py stop") and "/mcp/hook.py" in command


def edit_settings(install):
    path = settings_path()
    settings = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read().strip()
            settings = json.loads(text) if text else {}
        except (OSError, ValueError) as exc:
            return f"left {path} alone: it could not be read as JSON ({exc})"
    if not isinstance(settings, dict):
        return f"left {path} alone: it is not a JSON object"
    hooks = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    groups = hooks.get("Stop") if isinstance(hooks.get("Stop"), list) else []
    kept, removed = [], 0
    for group in groups:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(inner, list) and any(ours(h) for h in inner):
            rest = [h for h in inner if not ours(h)]
            removed += len(inner) - len(rest)
            if rest:
                kept.append({**group, "hooks": rest})
        else:
            kept.append(group)
    if install:
        kept.append({"hooks": [{"type": "command", "command": hook_command(), "timeout": HOOK_TIMEOUT}]})
    if kept:
        hooks["Stop"] = kept
    else:
        hooks.pop("Stop", None)
    if hooks:
        settings["hooks"] = hooks
    else:
        settings.pop("hooks", None)
    if not install and not removed:
        return f"no Stop hook of ours in {path}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(settings, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, path)
    if install:
        return f"Stop hook {'updated' if removed else 'added'} in {path}"
    return f"Stop hook removed from {path}"


def register(install):
    add = ["claude", "mcp", "add", "-s", "user", NAME,
           *[a for k, v in SERVER_ENV.items() for a in ("-e", f"{k}={v}")], "--", sys.executable, "-I", SERVER]
    if shutil.which("claude") is None:
        if install:
            return "`claude` is not on PATH; register the server yourself:\n  " + " ".join(add)
        return f"`claude` is not on PATH; remove the server yourself: claude mcp remove -s user {NAME}"
    gone = subprocess.run(["claude", "mcp", "remove", "-s", "user", NAME], capture_output=True, text=True)
    if not install:
        return f"MCP server {NAME} removed" if gone.returncode == 0 else f"no MCP server {NAME} in user scope"
    done = subprocess.run(add, capture_output=True, text=True)
    if done.returncode != 0:
        return f"`claude mcp add` failed: {(done.stderr or done.stdout).strip()}"
    return f"MCP server {NAME} {'re-registered' if gone.returncode == 0 else 'registered'}: {SERVER}"


def main(argv):
    if argv not in ([], ["--uninstall"]):
        sys.stderr.write(__doc__)
        return 2
    install = argv == []
    for line in (register(install), edit_settings(install)):
        print(line)
    if install:
        print("Restart Claude Code to pick both up.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
