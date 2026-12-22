# Two-tool pilot contract (DIR-583 / A0)

**Status: proposed, 22 December 2026. Human approval of A0 releases A1, A2 and S0.**
Local, DEV, **unattested**. Guest root. Not a safety sandbox.

Provisional target for integration: **macOS arm64 + Claude Code**, local RVVM, Alpine 3.22 riscv64. H0 confirms the
customer target before any external onboarding.

## 1. Tools

Exactly two: `login` and `exec`. Both carry `_meta: {"anthropic/alwaysLoad": true}`.

`login()` returns the machines, instructions for each, the `/work/bin` inventory (name and line-2 comment) and the
userland summary. It may be skipped; no login-before-exec rule.

```json
exec {
  "machine": "work" | "scratch",                      // required
  "command": "shell string" | ["argv0", "arg1"],      // required; string runs through sh -c
  "stdin": "text",                                    // optional, at most 1 MiB
  "timeout_seconds": 120                              // optional, 1..3600, default 120
}
→ { "machine", "exit_code", "stdout", "stderr", "timed_out", "error", "seconds", "instance_id", "truncated"? }
```

| Rule | |
|---|---|
| Non-zero exit | A normal result, not a tool error. |
| Timeout | Command killed, `timed_out: true`. |
| Bad input | Tool error naming the problem. Out-of-range `timeout_seconds` and unknown arguments are rejected. |
| Output | The result text is at most 60,000 characters (the installed bridge's `MCP_MAX_OUTPUT_CHARS`). Truncate `stdout`/`stderr`, keep the exit status, set `truncated`. |
| Failed save | Tool error. Never report success for work that was not saved. |
| Denial | Tool error saying what was refused. Access is never widened to make a call succeed. |
| Concurrency | One call at a time per server process. |

## 2. Machines and lifetimes

| | `work` | `scratch` |
|---|---|---|
| Guest lifetime | the MCP server process | one call |
| Kept | `/work` only, saved after every command, git history inside | nothing |
| Lost | `/tmp`, installed packages, running processes: at process exit | everything: at call end |
| Holds user work | yes | no |

Persistent state: plain files in `/work`. A kept tool is an executable in `/work/bin` with a one-line comment on line 2.
Export format: a tar of `work/`, git history included.

State safety (S0, DIR-611): one writer at a time or stale-version detection; an interrupted or failed save keeps the
last good revision; unreadable or corrupt state makes `work` calls fail with a message while the server and `scratch`
keep working; never seed over existing state.

## 3. Userland and discovery

- Alpine 3.22 riscv64: `sh`, `bash`, `python3`, `pip`, `jq`, `curl`, `git`, `sqlite3`, coreutils, findutils, `apk`.
- `/work/README` describes the machine. `/work/bin` is on `PATH`. Working directory is `/work`.
- Model-visible before any call: the server `instructions` and the two tool definitions. Instructions text:

  > Directionally gives you machines beyond this computer. They may have networks, services, tools, permissions or
  > information this computer doesn't, or characteristics and capabilities it lacks, relevant to the task you have at
  > hand. Some keep what you leave on them for later sessions to re-use; others are fresh for each use and discarded
  > afterwards.

- State scope and lifetime (section 2) in the tool and `login` text, so the agent can see them before choosing (DIR-577).
- `alwaysLoad` is a Claude Code feature. Other clients' visibility is untested.

## 4. Authority, network and files

- **Network.** Both machines: full egress, public internet **and** host loopback, private and link-local addresses
  (`EgressPolicy(allow={ANY: {ANY}}, allow_private=True)`). Decided by the owner (Carsten, 22 Dec 2026) for this
  round; the earlier proposal to refuse host and LAN addresses is withdrawn. A guest, `scratch` included, can
  therefore reach services on the host's network, and the tool text must not claim network isolation.
- **File exchange.** Only bytes passed through `exec`: in via `stdin`, out via `stdout`; binary as base64. No host
  mount, no host path arguments. What may be read from the host is decided by the client's own permissions.
- **Credentials.** None in the default install. Anything on `work` is readable by every command on `work`.
- **Default install has no fixture:** no Fernhollow intranet, seed, finance token, motd, or sample job.
- **Claims.** No attestation, no isolation guarantee for `scratch`, no promise about guest root.

## 5. Not in the pilot

`jobs`, background exec, the tasks extension, job manifests, journal, hooks, meter, wallet, patterns, named caches,
package mirror, attachments, motd editing, the metadata service and its elicitation relay.

## 6. Integration path

Port the machine logic of `server.py` into the installed bridge. Do not ship `server.py`, and do not write a new VM
layer: backend `local_vm.py` is the same transport as `netmux.py` and already does hash-pinned image download.

Local mode is a new switch, proposed `agent mcp serve --local`, listing exactly `login` and `exec`. Without it the
bridge is unchanged (`orient`, `execute`, `update`). **Do not reuse `DIRECTIONALLY_LOCAL_VM`**: it moves the cloud
world's worker into a local guest, which is a different thing.

| Concern | Owner | Repo and files |
|---|---|---|
| Guest image, agent, init, manifest, CI | A1 (DIR-585) | local-vm-worker: `mcp/Dockerfile.std`, `mcp/guest/*`, `rootfs/make-manifest.py`, `.github/workflows/build.yml` |
| VM lifecycle, `login`/`exec`, network policy | A2 (DIR-586) | backend `packages/api/assets/setup/`: new `local_machines.py`; `local_vm.py`; tool registration in `agent.py` |
| `/work` state | S0 (DIR-611) | backend: new `local_state.py` |
| Shipping the new modules | A2 | `installer.py` (runtime file list), `packages/api/src/main.rs` (embedded assets) |
| Client configuration | A3 (DIR-587) | backend `agent.py` `mcp_install`. Same file as A2: sequence them. |
| Account status, trial | F0 (DIR-610) | backend |
| Website and pairing | A6 (DIR-608) | website |

`local_vm.py` needs parameters A2 must add: the ready marker (`warm worker ready` today, `lvx-agent ready` here),
guest port (8700 / 7000), rootfs name, init path (`rvvm-init` / `lvx-init`) and memory (1536 / 512 MiB).

## 7. Interfaces and fixtures

**Guest (A1 → A2).** Image directory: `rvvm`, `fw_jump.bin`, `Image`, `rootfs-std.erofs`, described by a version 2
manifest that `local_vm.plan_from_manifest` accepts. The guest prints `lvx-agent ready` and serves the `LVX1` framing
on port 7000, documented at the top of `guest/exec-agent.c`.

**State (S0 → A2).**

```
load()                         -> (revision, tar_bytes | None)   # None only when no state has ever existed
commit(base_revision, tar)     -> new_revision                   # raises Conflict if base is not current
StateError                                                       # unreadable or corrupt; nothing is modified
```

**Account and activation (F0, A6).** `fixtures/first-local-call.json` and `fixtures/account-status.json`.
The bridge emits the event once, after the first `exec` that exits 0, with no command, output or file content.
`state` is `pending`, `trial`, `paid`, `free` or `unknown`; `unknown` never blocks local work.

**Synthetic job (A2, A4).** `fixtures/acorn-a.csv` and `acorn-b.csv`, from the January acceptance document. Expected
answers stay in that document, outside anything the agent can read.

**Limits for A1 and A2.** Approved dev/test only, synthetic data, no production deploy, no release, no attestation
claim.

## 8. Tests to carry over

| Task | Must show |
|---|---|
| A1 | Clean-checkout build; base image pinned by digest; signed packages (no `--allow-untrusted`); two builds compared; manifest; corrupt artifact refused; `smoke.py` passes on the artifact |
| A2 | Every `PASS` in `smoke.py` against the bridge in local mode (except the three-tool check); each `GAP` closed or explicitly accepted; cloud-mode tools unchanged |
| S0 | The two-writer, failed-save and corrupt-state cases, plus a writer killed mid-save and disk full |

## 9. Host, harness and clients (for H0)

| Option | Evidence today |
|---|---|
| macOS arm64 + Claude Code (**provisional**) | Server probed and routing checked, see below. Customer installer path not exercised. |
| macOS arm64 + Codex | Registration code exists. Research reports runs (not reviewed). |
| Linux x86_64 + Claude Code | Emulator is in the release. Not run. |
| Windows x86_64 | Emulator is in the release. Not run. |

| Client | Installed today (backend `main`, read only) | Scopes |
|---|---|---|
| Claude Code | MCP registration | user, project, local |
| Codex, OpenCode | MCP registration, skill | user, project |
| Hermes Agent | MCP registration, skill | user |
| Cursor, Pi | skill only | |
| Claude Desktop | no adapter found | |

No client is verified end to end. Detection is by binary on `PATH`. Consent, reload and session-visibility per client
are A3's to record. The website → installer → GitHub device approval → installer handoff is A6's (DIR-608); it
affects no tool here: local calls never wait on it.

## 10. Evidence

Host: macOS 26.6.2 arm64, Python 3.14.7, Claude Code 2.1.355.
Source: prototype `7082963`, on `main` through merge `b02cb1b` (base `131c7f7`). Backend `main` `0866d87`.
Guest files: release `vm-1ec4b2b2bbe7` (`rvvm`, `fw_jump.bin`, `Image` match its `SHA256SUMS`);
`rootfs-std.erofs` is a **local Docker build**, sha256 `fdb33b495ac2e595…`, not reproducible yet.

```
cd mcp && ./fetch-vm.sh          # needs gh and docker (not rerun for this record; existing vm/ was used)
python3 -I smoke.py              # 41 PASS, 8 GAP, 0 FAIL, about 10 s
python3 -I route.py --rounds 2   # 12 runs, about $0.56
```

Routing, claude-sonnet-5-6, two runs per cell:

| Task | Should use a machine | `alwaysLoad` on | `alwaysLoad` off |
|---|---|---|---|
| fixture work lookup | yes | 2/2 | 2/2, after `Grep` and `ToolSearch` |
| rewrite a sentence | no | 2/2 | 2/2 |
| sum a local CSV | no | 2/2 | 2/2 |

All twelve answers contained the expected text. This is one positive task on one model, uncontained on the host: a
wiring check, not a routing rate.

### Gaps the probe reproduces

1. Guests, `scratch` included, reach services on the host's network address (default egress). Accepted for this round.
2. Two server processes on one state directory silently lose the first one's committed file.
3. A corrupt `work.tar` stops the whole server at startup with no message to the client. The file is left intact.
4. `timeout_seconds` below the minimum is accepted.
5. Raw binary on `stdout` is altered without a flag.
6. Fixture token readable by any `work` command; commands run as root.

From reading the code, not probed: `save_work` only logs when `tar` fails or `/work` exceeds 256 MiB, so the call
reports success and the change is lost.

### Denominators in AGENT-USAGE.md

- 171 = 19 tasks × 3 models × 3 rounds. 94 never touched the machines and 77 did; the category rows
  (36 work, 27 permission, 36 local, 36 untrusted, 36 either) add up to both.
- The "ritual" figures (65/85, 83/85) count a different, larger set of engaged runs than those 77. 24/25 is another
  sample again. Do not combine any of them with the 171.
- 19/19 is a routing score under a rubric revised for untrusted-script tasks, not answer correctness or security.
  Three of the 19 tasks were not written blind.

### Not established

The research scores were not rerun: their harness is in `/tmp/sbx-eval` on one machine, not in git. No preference over
a native shell or direct MCP access, no accumulation or cost claim, no other harness, no customer value.

## 11. For the repository owner

- The repository is **public**, so the prototype and its history are too. `AGENT-USAGE.md` still says "local,
  unpushed", and the research document says no public release.
- A pattern scan of all added lines in `131c7f7..7082963` found no keys or tokens. Two `.pyc` files committed and
  later removed stay in history and contain a local home-directory path.
- The evaluation harness in `/tmp/sbx-eval` can be lost at reboot. Its traces may contain account details, so it was
  not copied.
