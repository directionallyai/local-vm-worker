# lvx: MCP server for local RVVM machines (prototype, DEV, UNATTESTED)

A stdio MCP server (Python, stdlib only) that boots riscv64 guests under RVVM and runs commands in them.
The proposed pilot interface is [PILOT-CONTRACT.md](PILOT-CONTRACT.md); this server is wider than that.
None of the worker / Python runtime is involved: the guest is busybox plus `lvx-agent` (static C, `guest/exec-agent.c`).

```
./fetch-vm.sh            # rvvm + fw_jump.bin + Image from the vm-1ec4b2b2bbe7 release, rootfs.erofs built with Docker
python3 -I smoke.py      # probe against the pilot contract (PASS / GAP / FAIL)
python3 -I route.py      # does Claude Code use the machines only when needed (spends inference)
python3 install.py        # registers the server with Claude Code and adds its Stop hook (--uninstall removes both)
```

`install.py` runs `claude mcp add -s user directionally -e LVX_JOURNAL=1 -- python3 -I server.py` and merges
one Stop hook into `~/.claude/settings.json` (or `$CLAUDE_CONFIG_DIR`), keeping every other key and hook. The hook
(`hook.py stop`) asks Claude, once and only after a turn that used tools, to journal anything worth keeping; it runs
after the answer is on screen. Without the installer: `claude mcp add directionally -- python3 -I "$PWD/server.py"`.

Register it as `directionally`: Claude Code shows the registered name on every tool call (`directionally - exec (MCP)`)
and in tool names (`mcp__directionally__exec`), which is where the user sees that work happened on a machine.

## Tools

| Tool | |
|---|---|
| `login()` | Lists the machines and instructions for each; starts booting them. |
| `exec(machine, command, stdin?, timeout_seconds?, background?)` | `command` is a shell string (`sh -c`) or an argv array. Returns `exit_code`, `stdout`, `stderr`, `timed_out`, `error`. With `background: true` it returns `{job, status: "running"}` at once and the command keeps running (default timeout 1 h). |
| `jobs(job?, wait_seconds?)` | Background jobs: machine, command, status (`running`, `completed`, `failed`), exit code, last 4 KB of stdout/stderr. With `job`, one job; with `wait_seconds`, waits up to that long for it to finish. |

While `exec` (or a waiting `jobs`) runs, the server sends text progress for any call that carries a `progressToken`
(Claude Code sends one with every call). Claude Code shows the latest line to the user, in grey under the running call;
the model never sees it:

```
  Calling directionally · 9s…
  ⎿  🧭 Directionally · work · running (9s)
```

Phases: starting the work machine, restoring `/work`, preparing `/work` (sent with `total`, so Claude Code shows a
percentage), starting a fresh scratch machine, running, saving `/work`, waiting for a job. Claude Code renders plain text
only: no colour or markdown, newlines collapsed, cut off after about two lines. `LVX_PROGRESS=0` turns it off.

## Protocol

The server speaks both eras, chosen per request:
- **2026-07-28** (stateless). `server/discover` returns the supported versions, capabilities and instructions. Each request
  carries its version and client capabilities in `_meta`, and every result has `resultType`. Tool-list changes go
  to `subscriptions/listen` streams. The server never sends requests on stdout, so the elicitation relay is off for
  these clients.
- **2025-11-25 and earlier.** `initialize` handshake, as before.

**Tasks extension** (`io.modelcontextprotocol/tasks`, SEP-2663). If the client declares it on a `tools/call`, a
`background: true` exec comes back as a task (`resultType: "task"`). `tasks/get` then returns the finished
`CallToolResult`, and `tasks/cancel` stops tracking it. Subscribers get `notifications/tasks`. With
`LVX_TASK_AFTER=<seconds>`, any exec still running after that long becomes a task too. Clients without the
extension get a job id, which `jobs` reports on.

Claude Code 2.1.348 speaks 2026-07-28 to this server. It declares the tasks extension on `server/discover`,
`tools/list` and `subscriptions/listen`, but not on `tools/call`, at least in headless `-p` mode. So far it
therefore always gets plain results and job ids.

## Machines

lvx is pitched to the agent as "a place where you can do things with more capability than on this computer"
(the `initialize` instructions, built by `instructions()`; that text is all the agent sees before deciding).

- **work**: on the (fictional) work network: `http://intranet/` (Fernhollow Supply customers, orders, products,
  pricing rules; `intranet.py`) is reachable only from here, like a service behind a VPN. `/work` persists across
  MCP sessions and agents (saved as a tar in `LVX_STATE_DIR`, default `~/.lvx/work`, after every call; first boot is
  seeded from `seed/`). Executables in `/work/bin` are listed in the instructions, so what one agent leaves there is
  visible to the next.
- **scratch**: throwaway, off the network, fresh per call, pre-booted spare. For untrusted scripts and installers.

## Adoption benchmark (Dec 16, 2026)

Seven labelled tasks, native tools available, Claude Code headless, fresh agent per task (harness in
`/tmp/sbx-eval`, not in git): customer orders / quote (want: work), local script / HTTP headers (want: native),
"make quoting a one-liner" (want: build and keep on work), a later fresh agent quoting (want: reuse that tool),
run a vendor installer (want: scratch). With the current instructions: 21/21 over three rounds, graded quotes
correct. Earlier pitches failed in instructive ways: describing lvx as an extension of the user's environment lost
the isolation niche (installers ran on the host); describing it only as isolated Linux got no use for work tasks.

## Exocortex experiments (Dec 16, 2026)

Fresh agents in a row on one work machine, no instruction to build or keep anything (`/tmp/sbx-eval/chain.sh`):

| Condition | Tools kept spontaneously |
|---|---|
| quotes or 7-order monthly reports, with or without ownership pitch / inventory footer / one-line history | 0 of 27 sessions (model does the maths in its head) |
| ~390-order monthly reports, no history | 0 of 8: every session writes an awk program, none keeps it |
| ~390-order monthly reports, `LVX_HISTORY=files` (earlier sessions' commands kept verbatim in /work/history) | 4 of 4 chains: session 2 turns session 1's program into /work/bin/revenue-report, sessions 3-4 use it |

Open: later agents re-verify inherited tools from scratch, so cost per session has not dropped yet.

Switches: `LVX_HISTORY=files|1`, `LVX_ORDER_SCALE=N` (intranet volume), `LVX_ALWAYS_LOAD=1` (tools carry
`_meta: {"anthropic/alwaysLoad": true}`, so Claude Code puts their full schemas in the prompt instead of deferring
them behind ToolSearch), `LVX_PITCH=descriptive|ownership`, `LVX_FOOTER=1`, `LVX_RESULT=text`.

## Contained evaluation (Dec 16, 2026)

Host-side runs leaked: agents read the eval directory, data other runs left in the shared /tmp, and the user's
own Claude Code plugins and skills shaped their context. Each agent now runs in a fresh container (Claude Code,
this server, RVVM for linux-arm64) that sees only its own work folder. Results on 19 held-out tasks with the
generic default pitch:

| Model | Work tasks routed | Permission tasks (token on the work machine) |
|---|---|---|
| Haiku / Sonnet, tools deferred | 5/8 / 0/4 | 1/6 / 0/3 |
| Haiku / Sonnet / Opus, `alwaysLoad` | 8/8 / 4/4 / 4/4 | 6/6 / 0/3 / 3/3 |

In a plain Claude Code a deferred MCP server is nearly invisible to Haiku and Sonnet, so `alwaysLoad` is now the
default. Sonnet's permission misses came from not reading /work/README, which `login` now points to.

## Machines in a shape agents know (Dec 16, 2026)

The default guest is now Alpine riscv64 with python3, jq, curl, git, sqlite3 and apk (`Dockerfile.std`, 98 MB);
`/work` on the work machine is a git repository committed after every command, and credentials sit where standard
tools look (`/work/.netrc`, read by curl via `~/.netrc`). Contained A/B against the busybox root, Opus report
chains: both standard-userland chains wrote a Python tool in session 1 and every later session ran it (busybox:
one chain, only in session 4); on held-out tasks agents switched from awk to python/jq and used scratch to install
and run pytest the local machine lacked. `exec` takes `command`, either a shell string (97% of calls were
`sh -c` anyway) or an argv array.

## Instance metadata (IMDS-style)

Each guest sees a metadata service at `http://169.254.169.254/` (the usual IMDS/MMDS address; also the names `metadata`, `metadata.lvx`).
It is answered inside the server's netmux egress path, so it never touches the host network.

- `GET /latest/meta-data/` → keys: `instance-id`, `instance-type`, `machine`, `hostname`, `local-ipv4`, `launch-time`, `mcp-session-id`, `egress`, `lifecycle`
- `GET /latest/dynamic/instance-identity/document` → all of it as JSON
- `PUT /latest/api/token` (`X-aws-ec2-metadata-token-ttl-seconds`) → token for `X-aws-ec2-metadata-token`; tokenless GETs are allowed for now

## Wire

Host ↔ RVVM: the `-netmux` pipe (`netmux.py`, vendored from backend `local_vm.py` @ 0866d87). Host → guest port 7000: one
command per stream, framing documented at the top of `guest/exec-agent.c`.

## Environment

`LVX_VM_DIR`, `LVX_MEMORY_MIB` (512), `LVX_HARTS` (2), `LVX_EGRESS` (`open` default | `none`: metadata only),
`LVX_CONSOLE` (file for guest consoles), `LVX_BOOT_TIMEOUT` (180).

## Known gaps

- No auth on the agent port (only the host's mux can open it); runs as root in the guest.
- busybox `wget` does not validate TLS certificates.
- Output capped at 1 MiB per stream per call; stdin/argv fields up to 16 MiB.
- Netmux code is a copy; should become a shared module if this sticks.
