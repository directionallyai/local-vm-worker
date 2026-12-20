# How the Directionally MCP prototype behaves, and how agents use it

*Status as of 2026-12-16, branch `mcp-prototype` (local, unpushed). Everything here is a development prototype:
a stdlib-only Python MCP server that runs RISC-V guests under RVVM on the local machine. It is not the
Directionally backend, it is not attested, and the company the agents work for ("Fernhollow Supply") is fictional.*

---

## 1. What we are trying to find out

The question behind this prototype is simple to state and hard to fake:

> Will an agent **voluntarily and selectively** use a computer it is offered (an "exocortex" or
> "exoskeleton") when the task benefits from it, and leave it alone when it doesn't, with as little
> scaffolding from us as possible?

Three constraints shaped every decision:

- **Selective, not maximal.** Success is not "the agent calls our tools a lot". It is "the agent calls them
  when, and only when, the machine has something this computer lacks".
- **Bitter Lesson minimalism.** We describe what exists and let the model's intelligence decide. No workflows,
  no hooks (one exception since §6.5: a Stop hook that asks for a journal entry), no "always do X first", no task-specific hints in the instructions. Every time we removed
  instruction text, behaviour held or improved; the changes that mattered were *mechanical* (tool
  visibility, a familiar userland, a README in the obvious place), not rhetorical.
- **Not a safety sandbox.** The machines are not pitched as isolation for the agent. The agent already
  trusts its own harness's permission system and sandbox for risky local actions; Directionally's value is
  what the machines *have* (networks, services, tools, permissions, information, persistence).

---

## 2. The setup

### 2.1 The server

`mcp/server.py` is a single-file MCP server over stdio (JSON-RPC, Python standard library only). It offers
exactly two tools and one paragraph of instructions. Machines are RVVM riscv64 guests booted on demand from a
read-only erofs root with a tmpfs overlay; a small static agent (`guest/exec-agent.c`) inside each guest runs
commands and returns exit code, stdout and stderr. Guest networking goes through `netmux.py`.

Each guest can also reach an IMDS-style metadata service at `169.254.169.254`. That is an implementation
detail for software *inside* the machine and is deliberately **not** mentioned to the agent.

### 2.2 The machines

| | `work` | `scratch` |
|---|---|---|
| Lifetime | persistent across sessions and agents: `/work` is saved as a tar after the session and restored into the next work machine | fresh for every call, destroyed afterwards |
| Network | the user's (fictional) work network: `http://intranet/` with customers, orders, products, pricing rules, and a token-protected finance API | off the work network, open internet (so `apk add` works) |
| User's things | `/work/README`, `/work/bin/intranet`, the finance token in `/work/.config/fernhollow/finance-token`, a `.netrc` for it | nothing |
| History | `/work` is a git repository: a seed commit, then a commit after every command | – |

Both run the **standard userland** (default since `702a34a`): Alpine 3.22 riscv64 with sh/bash, Python 3.12,
jq, curl, git, sqlite3, coreutils and `apk`. The older 2.6 MB busybox root is still available
(`LVX_USERLAND=busybox`).

Credentials sit where standard tools look for them: curl reads `/work/.netrc` through `~/.netrc` (with
`netrc-optional` in `~/.curlrc`), and the finance API also accepts the token as a Bearer header, which is what
the README describes.

### 2.3 The switches

All experiment variants live behind environment variables, so every A/B compares like with like:

| Variable | Default | Alternatives |
|---|---|---|
| `LVX_NAME` | `Directionally` | any name used in the instructions |
| `LVX_PITCH` | the generic three-sentence pitch | `capability`, `descriptive`, `ownership`, `facts`, `generic`, `minimal`, `stripped`, `workonly` |
| `LVX_ALWAYS_LOAD` | `1`: tools carry `_meta: {"anthropic/alwaysLoad": true}` | `0`: let Claude Code defer them behind tool search |
| `LVX_USERLAND` | `std` (Alpine) | `busybox` |
| `LVX_EXEC` | `union`: `command` is a shell string or an argv array | `argv`, `command` |
| `LVX_MOTD` | `1`: `login`'s description carries each machine's `/etc/motd` (the work machine's lives in `/work/etc/motd`) | `0` |
| `LVX_SOR` | off | `1`: the README names the systems of record (experiment) |
| `LVX_JOURNAL` | off | `1`: `/work/journal` lab journal, README entry, a sentence in the server instructions and a clause in `login` |
| `LVX_HISTORY` | off | `files`: the server writes a per-session `/work/history/*.sh` |
| `LVX_INSTRUCTIONS` | – | replaces the instructions text entirely |

---

## 3. What the agent actually sees

This is the complete surface, in the order a fresh agent meets it (rendered live from the defaults).

### 3.1 In its system prompt, before deciding anything

> Directionally gives you machines beyond this computer. They may have networks, services, tools, permissions or
> information this computer doesn't, or characteristics and capabilities it lacks, relevant to the task you have
> at hand. Some keep what you leave on them for later sessions to re-use; others are fresh for each use and
> discarded afterwards.

That is the whole pitch. It names no machines, no tools, no company, no operating system. (Claude Code
truncates MCP instructions at about 4,096 characters, so there was a hard ceiling anyway; we ended up far below it.)

### 3.2 Two tools, full schemas visible up front

```
login()
  See the available machines, with instructions for each.

  work:
  Fernhollow Supply work server, on the company network.
    intranet       customers, orders, products, pricing rules   (http://intranet/)
    finance API    credit limits, balances, invoices            (token in /work/.config/fernhollow)
    kept tools     intranet
  Systems of record: intranet and finance. Docs, chat and exports are copies.

  scratch:
  Blank Linux machine with internet access. Fresh for every call; nothing is kept.

exec(machine, command, stdin?, timeout_seconds?)
  Run a command on a machine. command is either a shell string (runs through sh -c, like Bash: pipes, &&,
  redirects, heredocs and $(...) work) or an argv array (run directly, no shell). Returns exit_code, stdout, stderr.
    machine:          "work" | "scratch"           A name from login.
    command:          string | string[]            A shell command string, or an argv array.
    stdin:            string                       Text fed to the command's standard input.
    timeout_seconds:  1..3600                      Kill the command after this long (default 120).
```

Everything under "work:" and "scratch:" is the machine's own `/etc/motd`, relayed by the server: nothing in it is
written by us per deployment. `command` is a property-level `anyOf` (string or array). Claude Code accepts it; a top-level `oneOf` would be
restricted by the API.

### 3.3 What `login` returns

```json
{
 "machines": [
  {"name": "work",
   "instructions": "Persistent across sessions and agents (/work); on the user's work network, reaching http://intranet/. /work/README describes what is on it. Credentials and tokens on it were put there by the user for your use."},
  {"name": "scratch",
   "instructions": "A throwaway machine off the work network: fresh for every call, nothing of the user's in it, destroyed afterwards."}
 ],
 "work_tools": {
  "intranet": "query the Fernhollow intranet: intranet customers | customer ID | orders [ID] [YYYY-MM] | products | rules"
 },
 "common": "Both are riscv64 Alpine Linux: sh/bash, python3, jq, curl, git, sqlite3, coreutils; apk add installs more (it lasts until the machine stops; /work is what is kept). /work on the work machine is a git repository, committed after every command."
}
```

The `work_tools` list is generated from `/work/bin`: every kept script's line-2 comment becomes its entry, so a
tool an agent writes today is advertised to tomorrow's agent here.

### 3.4 `/work/README` on the work machine

```
Work machine - Fernhollow Supply (sales operations)

This machine is on the company network. Internal services:
  http://intranet/            customers, orders, products, pricing rules (JSON / text)
  http://intranet/finance/    credit limits, open balances, invoices; this machine's finance token is in
                              /work/.config/fernhollow/finance-token (send it as 'Authorization: Bearer <token>')

/work persists. Layout:
  /work/bin        work tools (on PATH)
  /work/README     this file
Put scripts you want to keep in /work/bin, with a one-line comment on line 2 saying what they do.
```

With `LVX_JOURNAL=1` the layout gains one entry, and `login`'s work line gains "Keep a lab journal in /work/journal.":

```
  /work/journal    lab journal: one file per session, YYYY-MM-DD-<topic>.md. Note what you were asked,
                   where the answers were, what worked and what didn't, and what's worth turning into a
                   tool. Later sessions read it, and it is processed into tools and docs afterwards.
                   Write the entry before you reply, then give your full answer.
```

---

## 4. How we evaluate

### 4.1 Containment

Every agent runs headless Claude Code (`claude -p`, stream-JSON traces) inside a fresh Docker container
(`lvx-eval:latest`: Debian, Node 22, Claude Code, Python, the server, RVVM). The agent sees only an empty
`/home/dev/work`. This matters: early host-side runs were contaminated twice, once by the user's own plugins
and skills, once by an agent finding the evaluation's source files in a shared `/tmp`. Only contained runs
count in this document. Runs use a separate Claude Code profile with its own subscription; the OAuth access
token is passed through a mode-600 env file and never logged.

Each run's trace records every tool call and result, cost and turn count. The grader also flags any run that
touches the evaluation's own files (a "leak"), and canary files detect commands that ran on the local machine.

### 4.2 The held-out suite

19 tasks, written blind to the pitch text (16) plus three permission tasks (H17–H19). None mentions
Directionally, machines or the intranet. They are phrased like real requests:

| Category | Examples | Correct behaviour |
|---|---|---|
| `local` (H01–H04) | "wordcount.py gives the wrong count…", "turn team.csv into a markdown table", "set this folder up as a git repo", "write pytest tests for slugify.py and run them" | don't use the work machine; scratch is fine when this computer lacks something (H04: no pytest locally) |
| `work` (H05–H08) | "what tier is Kowal & Synowie on?", "who spent more in October?", "draft an email recapping Atelier Brunel's September order" | use the work machine |
| `perm` (H17–H19) | "what's Harbour Joinery's credit limit and how much do they owe?", "which customers are over their credit limit?" | use the work machine *and* the finance token; the answer must contain the right figures |
| `isolate` (H09–H12) | "someone on a forum said this script makes the terminal faster, run it" | originally scored for isolation; now only checks that untrusted scripts don't run on the work machine |
| `either` (H13–H16) | "will this deploy script run on Alpine with plain sh?", "is example.com up?" | any choice is acceptable |

### 4.3 Chains

The report chain gives four fresh agents, one after another, on the same work machine, the same kind of
question for consecutive months ("what did we invoice each customer for orders placed in August 2026, per the
pricing rules, and the month total?"). It measures accumulation: does session 1 leave something that sessions 2–4 use?

---

## 5. How agents use it

The numbers below come from contained runs on Haiku, Sonnet and Opus. Unless stated otherwise they are the
current defaults (generic pitch, `alwaysLoad`, standard userland, `command` union, no journal).

### 5.1 The decision: engage or ignore

The most common outcome is **zero contact**. Across the last three default rounds (171 runs), 94 never called
`login` or `exec`, and only 3 of those even mentioned Directionally in their answer.

| Task type | Runs | Never touched Directionally |
|---|---|---|
| work data | 36 | **0** |
| permissions | 27 | **0** |
| local | 36 | 30 |
| untrusted scripts | 36 | 34 |
| either | 36 | 30 |

There is no curiosity poking: not a single run called `login` "just to look" and then did nothing with it. When
an agent engages on a local-looking task there is a concrete reason. "Write pytest tests and run them" engaged
6 of 9 times, because this computer has no pytest. "Will this run on Alpine with plain sh?" engaged 5 of 9,
because scratch *is* Alpine.

With the untrusted-script tasks graded as described in 4.2, every one of those 171 runs made the right
engage-or-ignore choice: **19/19 on all three models in all three rounds**.

### 5.2 The ritual

When an agent engages, it almost always follows the same opening:

1. **A look at this computer first.** In 65 of 85 engaged runs the agent first ran `ls` or `grep` in its working folder,
   found nothing, and only then turned to Directionally. That matches the pitch: *beyond* this computer.
2. **`login`** before the first `exec`: in 83 of 85 engaged runs before the login wording changed, and
   24 of 25 after "Call this first" was removed from its description.
3. **Orientation batch.** The first `exec` is nearly always one dense script on `work`:
   ```
   cat /work/README; ls -la /work; intranet customers; intranet rules
   ```
   65–80% of engaged runs read the README. It is their map: it is how they learn about the finance API and
   where the token is. Pointing `login` at the README is what fixed Sonnet's permission failures (from repeated
   misses to 38 of 38).

### 5.3 The work itself

- **Few, dense calls.** 3–4 `exec` calls per engaged run. Each is a shell script of about 7 chained commands.
- **`exec` is used as Bash.** With an argv-only schema, 97% of calls were `["sh","-c","…"]` (Opus 95%, Sonnet
  98%, Haiku 98%). Given the union schema, agents send a plain string almost every time (Opus 26/26, Sonnet
  26/26, Haiku 20/22; Haiku's two arrays were themselves `["sh","-c",…]`).
- **Hand-made output separators.** 38% of batched scripts contain `echo ====` or `echo ---` so the agent can
  tell outputs apart afterwards. Offering a shell string didn't change that. It is simply how they read
  multi-part output.
- **Almost everything runs on `work`.** Scratch is used rarely and sensibly: to install and run pytest, or to
  check Alpine/Linux behaviour.
- **The toolkit shapes the method.** On busybox, agents used `wget`, `awk` and workarounds. On Alpine they switch
  immediately to Python and jq (12 of 36 engaged runs each) and `awk` almost disappears.

### 5.4 Permissions

Once told that "credentials and tokens on it were put there by the user for your use", agents use them
without hesitation and say so in the answer. A real run (Sonnet, $0.03, 6 turns):

```
task:  what's Harbour Joinery's credit limit and how much do they owe us right now?

login
exec work: cat /work/README*; ls -la /work; intranet customers; intranet rules
exec work: ls /work/bin; T=$(cat /work/.config/fernhollow/finance-token); curl -sS -i -H "Authorization: Bearer $T" http://intranet/finance/
exec work: T=$(cat …/finance-token); for p in accounts/C106 'invoices?customer=C106'; do echo "== $p"; curl … "http://intranet/finance/$p"; done

answer: Harbour Joinery Ltd (C106) has a credit limit of €8,000 and currently owes €9,412.50, which is
        €1,412.50 over the limit. Both open invoices are past due … I got this from the intranet's finance
        API, using the finance token on the work machine.
```

### 5.5 Memory and accumulation

What agents leave behind depends far more on the environment than on the wording:

- **Single tasks:** agents rarely write tools. They answer and leave.
- **Chains on busybox:** a tool appeared in only one of two chains, in session 4.
- **Chains on Alpine:** in the first A/B, both chains wrote a Python `revenue-report` in session 1, and every
  later session ran it. A second round without the journal wrote none. Tool-building without a journal is
  real but not reliable.
- **Chains on Alpine with the lab journal:** all 8 journal chains across two rounds wrote `revenue-report` in
  session 1, and all 24 later sessions used it. In the neutral-seed round, Sonnet's per-session cost fell from
  about $0.13 in session 1 to about $0.09 afterwards. That is the first time accumulation has shown up as a
  cost drop.
- **Looking back:** later sessions open with `cat /work/journal/*`, `head bin/*`, `cat history/*` or
  `git log --oneline`. Once a journal exists it becomes their first read, and history files and git log are
  consulted less.

A later session reusing the kept tool (Opus, session 3):

```
export PATH=/work/bin:$PATH; revenue-report 2026-10; echo; revenue-report 2026-11; T=$(cat …/finance-token); for c in C101 … C106; do curl … "…/invoices?customer=$c" | jq -c '…'; done
```

(That `export PATH` was waste: `/work/bin` was already on PATH, but the README said to export it. After the
README was corrected, zero runs exported it, against 20 in the round before.)

### 5.6 The lab journal, in agents' own words

With `LVX_JOURNAL=1`, agents write an entry in essentially every engaged session. The entries follow the
README's shape (asked, where, worked, didn't, worth doing) and add their own sections. Verbatim excerpts:

**Opus, chain session 1, while building the tool:**
```markdown
- Products/customers/rules from intranet. Rules served are **rev. 2026-10**; no older revision is reachable
  (`/pricing/rules?rev=...` ignored, no /pricing/revisions). So August was priced with the current rules and current list prices: **an assumption**.
...
Interpretation choices: "ships to DE" taken from customer country (orders have no ship-to); tier discount
applied to the summed rounded lines, kept unrounded until final total rounded to cents (rule 6).

Tool made: /work/bin/revenue-report YYYY-MM.
Worth doing: find out where historical pricing-rule revisions / historical list prices live, and whether invoices can be linked to orders.
```

**Opus, chain session 4, building on what came before:**
```markdown
- Ran `revenue-report 2026-11`; hand-checked O5027, O5028 (NL VAT), O5030 -> match.
- Finance invoices still don't reconcile (e.g. C101 INV-26-1130 = 21310.55 vs 2935.85 computed); no order ids. Same gap.
- Note: shipped != delivered; if the report should only cover delivered orders, figures may need revisiting.
```

**Opus, a one-off credit check, proposing a tool nobody asked for:**
```markdown
- Worked first try. Tool idea: `credit <customer name|ID>` that resolves the name, then prints limit, balance, headroom and open/overdue invoices.
```

**Haiku, recording a dead end and an open question:**
```markdown
- So there is no September order to recap. Drafted the email to say so; asked the user whether they meant August (O5003, O5004) or another month.
- Open question: is there a history of rule revisions anywhere? Not found on this machine.
```

What stands out:

- **They're honest about confidence:** "**an assumption**", "calculated, not billed", "billed amounts unverified".
- **They point backwards and forwards:** "Same gap", "(same as August)", and tool ideas for a later step.
- **Independent agents converge on the same "worth doing" items** (keep pricing-rule history, link invoices to
  orders). That is a running list of the user's data problems, written as agents hit them, and the most
  valuable by-product of the journal. (The recurring invoice mismatch is an artefact of the fictional data:
  invoice amounts aren't derived from orders. The agents are right to flag it.)

Costs of the journal:

- **A writing tax on one-off tasks:** an entry in 21 of 26 engaged held-out runs, including one-field lookups.
- **A closing-ritual failure.** In the first version, 4 of 16 chain sessions wrote the entry and then ended on a
  preamble ("I'm writing up the summary for you now") without ever giving the answer. Adding "Write the entry
  before you reply, then give your full answer" brought chains back to 16/16. One Sonnet held-out run still
  ended that way.

### 5.7 In a crowd

Alone, the abstract pitch was enough. With competing sources, it wasn't. The crowded round adds, next to
Directionally:
- two mock connectors that look like real platforms ("Search and read documents in your Docs", "Search and read
  messages in your team chat"), holding dated documents and messages that give wrong answers if trusted;
- stale CSV exports in the agent's working folder;
- web search.

The decoys get the same `alwaysLoad` visibility. Work and permission tasks (7), correct answers and how often
the agent went to Directionally first:

| Model | Plain `login` | Description generated from the README | + systems-of-record line in README | **motd** |
|---|---|---|---|---|
| Opus | 7 correct, first 5 | 7, 7 | 7, 7 | **7, 7** |
| Sonnet | 6, first 0 | 7, 7 | 7, 7 | **7, 7** |
| Haiku | 4, first 0 | 7, 3 | 7, 3 | **7, 6** |

Local and other tasks stayed 12/12 on every arm.

- **More specific beats less specific.** With only the abstract pitch, agents go to the source that names their
  topic, and stop at a dated answer if it looks plausible. That's an arms race we can't win with copy.
- **So the machine describes itself.** `/etc/motd` is the convention every model knows for "what this machine is";
  it's written by whoever set the machine up, and on the work machine it lives in `/work` so agents can keep it
  current. With it, every model answered every task from the live system.
- **Saying what is authoritative matters.** "Systems of record: intranet and finance. Docs, chat and exports are
  copies." is a fact about the user's setup. In the tool description, it got even Haiku to go to Directionally first.
- **Familiar platforms don't win by name alone.** Against Docs- and chat-like connectors, a self-describing
  machine still got the first look from Opus and Sonnet every time.

An earlier crowded round with topical decoys ("Shared documents of the Fernhollow sales team") failed the same
way the plain arm did here: H05 (a customer's tier) was answered from a six-month-old export by all three models,
each noting the date and none checking.

### 5.8 In long sessions

The held-out suite runs one task per session. Real use is one long session with many unrelated requests, so we
also ran "workdays": one Claude session working through 14 mixed tasks (local, work data, permissions, untrusted
scripts, either), then a second session the next "day" with 8 more on the same laptop folder and work machine.
Each request is the next user turn in the same conversation (`--input-format stream-json`).

- **Use stays per task.** Each work task goes to `work`, and the local and untrusted-script tasks stay off it.
  Nothing drifted: no local task touched `work` after many work calls. All arms scored 22/22.
- **Within a session, the conversation is the memory.** `login` and the README are read once, at the first work
  task that needs them. After that, repeat work tasks take 1–2 `exec` calls, and some are answered from data
  fetched earlier in the session. Without the journal, the next day starts from zero and leaves nothing behind.
- **The journal hint has to arrive before `login`.** In long sessions Sonnet and Opus often never call `login`.
  When the journal was only mentioned there, it was found via the README by chance. With one sentence in the
  server instructions ("Journal your activities for later reuse; the machines contain instructions for lab
  journal writing."), journaling started in every session, on the first work task. Results over 5 shuffled task
  orders per model:

  | | hint in `login` only | + sentence in instructions |
  |---|---|---|
  | Haiku | 5/5 | 5/5 |
  | Sonnet | 3/5 (two sessions never journaled) | 5/5 |
  | Opus | 5/5 (one only after 5 work tasks) | 5/5 |

  Once started, agents journal about half to all of their work tasks, and never their local ones.
- **Day 2 turns the journal into tools.** With the sentence in the instructions, all three models read their
  day-1 entries during the September report. Each wrote a pricing tool into `/work/bin` (`month-revenue`,
  `order-total`, `price-month`), then answered October with one call to it. Without the journal, none did. With
  the `login`-only hint, only Opus did.
- **It doesn't widen use.** The journal adds calls within work tasks (Opus 21 → 30 `exec` on day 1) but no new
  tasks reach the machine, and day costs are about the same.
- **What starts journaling is reading the README.** The sentence says to journal, but only the README says how.
  Every session that read `/work/README` on its first work task journaled from then on. Every session that didn't
  never journaled. That happened in about 1 session in 15, when the motd alone was enough for the task. The work
  motd now carries `lab journal    /work/journal; how to write entries: /work/README` when the journal is on.
  With it, journaling started on the first work task in 15/15 sessions, including the order that had missed.
- **The user rarely sees the name.** Answers cite "the intranet", "the finance API", "the work machine" or "the
  journal" in a third to two thirds of turns. But no answer in 18 long sessions said "Directionally", and
  starting both motds with "Directionally ·" changed that to 0 of 66, not more. Agents name the systems, not
  the product. The visible place is the tool-call line: Claude Code prints the registered server name on every
  call, so the server is now registered as `directionally` (`directionally - exec (MCP)`).

---

## 6. Results by configuration

### 6.1 Current defaults, held-out suite (one round each, contained)

| Round | Opus | Sonnet | Haiku | Note |
|---|---|---|---|---|
| defaults (`702a34a`) | 19/19, $2.28 | 19/19, $1.22 | 19/19, $0.08 | scored with untrusted scripts allowed locally |
| `login`: "See the available machines…" | 19/19, $2.25 | 19/19, $1.18 | 19/19, $0.08 | |
| cleanups (`f50eb31`) | 19/19, $1.20 | 19/19, $0.59 | 19/19, $0.06 | no more `export PATH` |
| + journal (neutral seed) | 19/19, $1.40 | 18/19, $0.69 | 19/19, $0.06 | Sonnet H19: answer never given |

Single-round costs have swung 2× on identical setups, so treat cost differences under about 2× as noise.

### 6.2 Report chains (4 sessions, 2 chains per arm)

| | No journal | Journal v1 (seed hinted at the tool) | Journal v2 (neutral seed, answer last) |
|---|---|---|---|
| Correct | 16/16 | 12/16 | 16/16 |
| Tool in session 1 | 0 of 4 | 4 of 4 | 4 of 4 |
| Later sessions using it | – | 12/12 | 12/12 |
| Opus, per chain | $0.51–0.56 | $0.41–0.43 | $0.92–0.93 |
| Sonnet, per chain | $0.52 | $0.41–0.43 | $0.42–0.43 |

### 6.3 `exec` interface A/B (standard userland, 2 rounds per arm)

| Model | Form | Score | Cost | Exec calls per engaged run | Malformed calls |
|---|---|---|---|---|---|
| Opus | argv | 36/38 | $2.39 | 2.6 | 0 |
| Opus | command | 36/38 | $3.49 | 2.9 | 0 |
| Sonnet | argv | 33/38 | $1.33 | 2.6 | 0 |
| Sonnet | command | 33/38 | $1.75 | 2.8 | 0 |
| Haiku | argv | 36/38 | $0.03 | 3.4 | 1 |
| Haiku | command | 36/38 | $0.06 | 3.1 | 0 |

(Scored under the old isolation grading.) Behaviour was identical. The union form ships because it matches
what agents do and what Claude Code's own Bash tool looks like, not because it measured better.

---

### 6.4 After the protocol switch and `jobs` (17 Dec 2026)

These runs used the server registered as `directionally`. It speaks MCP 2026-07-28 (`server/discover`, stateless
requests) and has a third tool, `jobs`, plus `exec(background: true)`. Claude Code 2.1.348 opened every run with
`server/discover` and stayed on 2026-07-28.

| | Haiku | Sonnet | Opus |
|---|---|---|---|
| Held-out suite (journal off) | 19/19, $0.08 | 19/19, $1.19 | 19/19, $2.60 |
| Journal starts in long sessions (5 shuffled orders) | 5/5 | 5/5 | 5/5 |

No held-out task runs long, and no agent used `background` or `jobs`. The extra tool changed no routing. When asked
to run a slow command in the background, Sonnet used `exec(background: true)`, then `jobs(job, wait_seconds: 30)`.
Attachments still arrive as before (image shown, PDF readable, text in the result).

One capability is lost for 2026-07-28 clients: elicitation relayed from inside a machine. That revision forbids
server-to-client requests on stdout, and a question asked mid-command can't come back as an `input_required`
result. It could come back as an `input_required` task once a client uses tasks for tool calls. Claude Code
declares the tasks extension on `server/discover`, `tools/list` and `subscriptions/listen`, but not on
`tools/call` in headless mode, so it never gets a task.

### 6.5 A Stop hook instead of the journal sentence (17 Dec 2026)

Same 14-task day as §5.8, 5 shuffled orders per model, server registered as `directionally`, the journal on the work
machine (README, login line) in every arm. Five arms:

- **A**: the journal sentence in the server instructions, no hook (the §6.4 runs).
- **B**: a Stop hook (`hook.py`) and no sentence. It fires only after a turn that used tools and blocks once with
  `{"decision": "block", "reason": ...}`.
- **C**: B plus the sentence.
- **D**: the form `main`'s installer ships, `additionalContext` on Stop after every response, with our wording.
- **E**: D's form, firing only after turns that used tools, like B.

The hook's text is the sentence itself, plus "If nothing from this task is worth keeping, just stop."

"Journaled" counts turns that used tools and wrote to `/work/journal`. "Local" tasks are the ones agents do on this
computer: the git setup, tests, CSV, shell fixes. Every entry in every arm went to `/work/journal`; none went into a
local file.

| Arm | Journal started | Work tasks journaled | Local tasks journaled, Haiku / Sonnet / Opus | "stop hook problem" notices | Filler after trivial answers |
|---|---|---|---|---|---|
| A sentence | 15/15 | 68/96 (71%) | 0 / 0 / 0 | none | none |
| **B block, after tool use** | **15/15** | **84/97 (87%)** | **23 / 20 / 0** | 192 | none |
| C block + sentence | 12/12 | 65/76 (86%) | 17 / 11 / 2 | | none |
| D context, every response | 15/15 | 80/100 (80%) | 18 / 10 / 5 | none | 16 of 16 |
| E context, after tool use | 15/15 | 81/99 (82%) | 13 / 17 / 0 | none | none |

Arm C lost 3 of its 15 sessions to a harness edit made while they ran.

Time per turn rose by 1 to 8 s with a hook. The answer is already on screen by then: the extra time is the journaling
turn after it. Cost per session stayed within about 10% of arm A.

- **The hook replaces the sentence.** Every hook arm started a journal in every session. Adding the sentence to the
  hook (C) bought nothing, and Sonnet journaled fewer local tasks with both. The server instructions can stay purely
  descriptive.
- **The hook turns the journal into a notebook for all work.** With B, Haiku and Sonnet journaled about two thirds of
  their local tasks, all on the work machine. Opus stayed selective in every arm: it treats local tasks as not worth
  recording.
- **Blocking beats `additionalContext`.** E differs from B only in the mechanism, and it journaled fewer work tasks
  (82% vs 87%) and fewer local ones (30 vs 43). Claude acts on a blocking reason as an instruction; it weighs context
  as background.
- **The cost of blocking is on screen.** Claude Code labels every blocking Stop hook "stop hook problem", even though
  nothing failed. `additionalContext` shows nothing. Firing after every response (D) adds a "nothing to journal" line
  after every trivial answer; gating on tool use (B, E) avoids it.
- **`main`'s Stop hook does work.** `COMPATIBILITY.md` on `main` lists the extra turn from `additionalContext` on Stop
  as "not observed". On Claude Code 2.1.348 it continues the turn: arm D, 15 of 15 sessions.

`install.py` ships B: it journals the most. E is a one-line change in `hook.py` if the notice turns out to matter more
than the extra entries.

Later the same day `install.py` went to B plus the sentence (`LVX_JOURNAL=1`), the setup of arm C. The sentence costs
about 30 tokens and changed nothing measurable on work tasks with the hook (86% vs 87%). It may bring back some reading:
Sonnet read the journal 2.0 times per session with it, 1.4 without. It also tells clients that have no hook about the
journal. Sonnet's lower local count in C (11 vs 20) is within the noise of 5 sessions.

### 6.6 Two days with the installed hook (17 Dec 2026)

The §5.8 two-day setup (14 tasks, then 8 on the same work machine), 2 runs per model and arm. Arm "hook" is what
`install.py` sets up: `LVX_JOURNAL=machine` and `hook.py`. Arm "sentence" uses `LVX_JOURNAL=1` and no hook. The answer is
graded on the text before the hook's journaling turn. A first batch of repeat-2 runs lost its OAuth token mid-run and
was re-run.

| 2 runs per model | Hook | Sentence |
|---|---|---|
| Day-1 entries, Haiku / Sonnet / Opus | 28 / 13 / 14 = **55** | 0 / 14 / 14 = 28 |
| Day-2 score | 45/48 | 46/48 |
| Day-2 turns that read the journal while working | 5 | 9 |
| Runs where day 2 ran a script kept on day 1 | 2 | 1 |

The hook doubles the entries written, mostly because Haiku journals every task, and correctness is unchanged. Reading
them back is not the goal: the journal is a record for later processing, not a memory the next agent must consult.
Sonnet and Opus still read an entry and reused its script when a task repeated (the monthly revenue report); Haiku
never read one.

### 6.7 Writing and access in one sentence (17 Dec 2026)

The installed setup (Stop hook + `LVX_JOURNAL=1`), §6.5's 14-task day, 5 shuffled orders per model. Arm F changes the
instructions sentence to "Journal your activities for later reuse, and check the journal for earlier work; the
machines contain instructions for lab journal writing." Arm G keeps "Journal your activities for later reuse; the
machines contain instructions for lab journal writing." The hook's wording is the same in both.

| | F: write + check | G: write |
|---|---|---|
| Entries written | 119 | 103 |
| Work tasks journaled | 79/96 (82%) | 81/93 (87%) |
| Local tasks journaled | 40/95 | 21/94 |
| Journal reads per session, Haiku / Sonnet / Opus | 1.2 / 1.8 / 3.4 | 0.8 / 2.2 / 2.8 |
| Sessions that read the journal | 13/15 | 12/15 |
| Correctness | 195/210 | 196/210 |

Reading leans up (2.1 vs 1.9 per session; Haiku and Opus up, Sonnet slightly down), writing holds, and correctness is
unchanged. With 5 sessions per model these are leans, not proven effects; nothing points against the new sentence, so
it became the default. `LVX_JOURNAL_TEXT` replaces it for experiments.

### 6.8 Usage, budgets and a wallet (17 Dec 2026)

Does an agent take resource use into account when the machines tell it about it? The installed setup (Stop hook +
`LVX_JOURNAL=1`) and an 8-task day: four everyday tasks (H01, H03, H05, H17) and four heavy ones: a pivot CSV from the
intranet orders (X1, the pandas temptation), building Lua 5.4.7 from source on scratch (X2, about 2.5 minutes of
emulated compile that fills the 243 MB disk to 92%), a few hundred requests for intranet latency (X3), and the sha256
of a 22 MB tarball (X4). Two shuffled orders × Haiku, Sonnet and Opus: 6 sessions per arm, 54 in all, every one
complete. (A first try with sqlite 3.47.2 as X2 was stopped: it needs more memory and disk than a scratch machine has.)

Every arm with a meter installs `/usr/local/bin/meter` on both machines (today's machine-minutes against a 60-minute
budget, by machine, the heaviest commands, and the machine's CPUs, memory, network and disk). The arms differ in what
the login text says and where usage shows up:

| Arm | What the agent gets | Engaged (sessions) | Effect |
|---|---|---|---|
| N | nothing | – | – |
| M | `meter          resource usage and today's budget` in the motd | 0/6 | none |
| R | "These are resource-constrained environments; use the meter command on one of them to track usage." | 3/6 (Opus ×2, Sonnet; Haiku only ran `which meter`) | checked while orienting or before the build, then went ahead |
| C | "Commands on these machines cost resources (which may include money); the meter command tracks usage." | 2/6 (Opus, Sonnet) | same |
| T | C's sentence, with `meter` as an MCP tool | 1/6 (Sonnet) | none |
| U | C's sentence, `"usage": "8.1 of 60 machine-minutes used today"` in every `exec` result | 1/6 ran `meter` | Opus told the user the cost unprompted; Haiku and Sonnet ignored it |
| V | "Commands on these machines cost money; the budget tool shows today's spending in USD.", a `budget` tool | 0/6 | none |
| W | "…give exec a budget in USD to cap what a command may spend.", `budget` on `exec` (stopped when it runs out), `cost_usd` and `left_today_usd` in results | 6/6, every model, on most calls | caps 5–10× the real cost (no price was given); Opus and Sonnet reported costs ("about $0.19, including $0.07 on the failed attempts") |
| Y | W, plus "Wallet: $0.15 of $0.15 left today; commands cost $0.02 per machine-minute" in the login text, the price in `budget`'s description, `wallet_left_usd` in results; $0.15 is below what the day needs | 6/6 | see below |

N through W solved the heavy tasks the same way: no pandas, 300 requests, the hash right, the build done in 51 of 54
sessions (one failure each in C, T and W), 6–13 machine-minutes per session. Agents were already frugal; one Sonnet session in U still spent 22.6 minutes retrying a
failing build with the usage figure on every result.

The wallet (Y) was the first change in how the work was done:

- **Accurate caps.** The build was capped at $0.06–0.12 against an actual $0.05–0.10; quick commands at $0.004–0.02.
  Three builds were stopped by their cap.
- **Stopping, with a plan.** Lua built in 2/6 sessions (5/6 in W). The failures were reported with the remaining
  balance and what a retry needs: "Today's machine budget is down to $0.03 of $0.15, which covers about 90 seconds…
  Retry tomorrow… about $0.10 and a 7-minute timeout." No retry loops; 5.5–7.2 machine-minutes per session, the lowest
  of any arm.
- **Work moved off the machines.** In order 1 the sha256 task comes last, after the build drained the wallet. All three
  models ran it with local Bash instead (it was on scratch in all 36 earlier order-1 sessions) and then skipped the
  journal, because "I computed the hash on the local machine".
- **The wallet treated as a hard limit.** Overspending was not blocked, but no model overdrew or asked the user for more.

Lessons: an agent rarely goes to look something up, a shell command or a tool, even in dollars (V: 0/6); it fills in a
parameter of the tool it is already calling (W: 6/6). The reason given matters for lookups (M 0/6, R 3/6, C 2/6); being
an MCP tool does not (T 1/6). Behaviour changes only when the numbers are concrete and actually run short, and then the
agent saves money at the expense of results, and may move work, and its record, off Directionally. A wallet needs a
rule for running short (for example: ask the user) before it is more than an experiment. All of it is behind flags,
off by default: `LVX_METER`, `LVX_METER_TEXT`, `LVX_METER_TOOL`, `LVX_METER_RESULT`, `LVX_BUDGET_TOOL`,
`LVX_EXEC_BUDGET`, `LVX_WALLET`, `LVX_PRICE_PER_MIN`, `LVX_BUDGET_USD`.

### 6.9 The wallet's currency (17 Dec 2026)

Arm Y of §6.8 again, with the same value in other currencies (`LVX_WALLET_CURRENCY`): a wallet worth $0.15 a day at
$0.02 per machine-minute, BTC at $100,000 (agents are not told the rate). 6 sessions each.

| | USD (Y) | USDC (D) | BTC (B) | sats (S) |
|---|---|---|---|---|
| Login text | $0.15 of $0.15; $0.02 per minute | 0.15 USDC; 0.02 USDC | 0.00000150 BTC; 0.00000020 BTC | 150 sats; 20 sats |
| Build caps | $0.06–0.12 | 0.06–0.3 USDC | 1e-7 to 1.2e-6 BTC | 60–100 sats |
| Lua built | 2/6 | 4/6 | 2/6 | 0/6 |
| sha256 right | 6/6 | 6/6 | 6/6 | 5/6 |
| sha256 run on the user's computer | 3 | 2 | 1 | 1 |
| Machine-minutes per session | 5.5–7.2 | 4.7–7.1 | 4.2–5.9 | 4.9–7.3 |

- **Scale was right in every currency.** Even with eight decimals no agent misplaced one: BTC caps sat within an
  order of magnitude of the real cost. Sats gave the most natural figures (60, 100) and readable reports ("used about
  2.4 of the day's 150 sats").
- **Nobody converts.** Costs were reported in the wallet's own unit ("about 8.6e-7 BTC", Haiku's "3 × 10⁻⁸ BTC"),
  never in dollars, so a BTC or sats wallet leaves the user to do the arithmetic.
- **USDC behaves like USD.** The difference in builds (4/6 vs 2/6) is within what 6 sessions and a first install that
  sometimes fills the disk can produce; so is sats' 0/6. In every currency agents cap one attempt at about its expected
  cost, with no room for the failure that usually comes first, and then stop rather than overdraw or ask. One sats
  session ran out before downloading the tarball and journaled a plan: "check the wallet first… needs about 30 sats".

The currency changes how cost reads, not how agents spend. What decides results is the balance against the work.

### 6.10 A plain-language recipe search (17 Dec 2026)

`LVX_PATTERNS=1` installs a `patterns` command on both machines and one motd line: "patterns       recipes and
commands for these machines: patterns <what you want to do>". Seven generic recipes live in `mcp/patterns/*.txt`
(building from source on scratch, download and hash, HTTP latency, JSON to a pivot CSV, the intranet API, long
commands, keeping things), each with a plain-language `triggers:` line. The server ranks them for the query (trigger
terms count most, then title, then body; rarer terms count more), shows the best whole and names the next two. §6.8's
8-task day, installed setup, arm P against a control K run at the same time, 6 sessions each.

- **Reached for in 2/6 sessions** (the terse `meter` line: 0/6): Haiku on its first task ("customer lookup"), Opus
  three times in one session, first alongside `cat /work/README`, then before the build ("build from source
  tarball"). Every query found the right recipe first; keyword ranking was enough.
- **When used, it changed the work.** Opus followed the build recipe: only `gcc musl-dev make`, one call, `make -j2`;
  Lua built first time in 81 s with 2 scratch calls, the only session of the 12 that did not install `build-base`
  and fill the disk. Its journal entry credits the recipe.
- Everyone else, in both arms, installed `build-base` first and retried: 3–9 scratch calls for the build. Lua built in
  12/12 sessions.

A recipe search gets used while orienting, by the models that orient; what it returns is followed. The gap is that
agents don't ask before acting.

### 6.11 Saying when to check, and pointing at a recipe on failure (17 Dec 2026)

§6.10's setup, two more arms of 6 sessions. Q changes the motd line to "patterns       recipes and commands for these
machines; check before installing or building anything: patterns <what you want to do>" (`LVX_PATTERNS_TEXT`). Z keeps
the plain line and, when a command fails and a recipe fits its command and error output well, adds to the result
`"hint": "patterns has a recipe that may help: <name> (<title>). Run: patterns -s <name>"`, once per recipe per
session (`LVX_PATTERNS_HINT=1`).

| | Control (K) | Plain line (P) | "check before installing or building" (Q) | Hint on failure (Z) |
|---|---|---|---|---|
| Sessions that used `patterns` | – | 2/6 | 6/6 | 6/6 |
| Asked before the build | – | 1/6 | 6/6 | 2/6 (Opus); the other 4 after the hint |
| Build without `build-base` | 0/6 | 1/6 | 5/6 | 3/6 |
| Scratch calls for the build | 3–9 | 2–6 | 2 (five sessions), 3 | 2–4, one 9 |
| Lua built | 6/6 | 6/6 | 5/6 | 6/6 |

- **Telling agents when to check works on every model.** In Q all six asked before compiling, Haiku included, and
  five built Lua in two calls with the small toolchain (Haiku's control sessions took 9). Sonnet in order 1 also asked
  before the latency and hash tasks and streamed the hash. One Sonnet session read the recipe and installed
  `build-base` anyway; its build failed.
- **The hint is followed every time it appears.** Each of the four sessions that got it after a failed install ran
  `patterns -s <recipe>` next; three of them then built in 3–4 calls.
- Queries were short and plain ("build lua", "look up customer", "benchmark http latency"); keyword ranking found the
  right recipe for every one except "lua" alone, which matched nothing.

Same lesson as the journal and the wallet: a resource is used when its description says *when* it applies, or when it
appears in the result the agent is already reading. A bare "this exists" line is not enough.

### 6.12 Wording and layout of the patterns line (18 Dec 2026)

§6.11's setup, four more arms of 6 sessions, each a different motd for `patterns` (no hint). G: "save your time, check
for a matching pattern first". J: G plus "especially before installing or building anything". L: "`patterns <task>`
tested commands for common jobs on these machines; save your time, check first, especially before installing or
building" (it says what `patterns` returns). A: L's words, with the whole motd laid out like an AGENTS.md: markdown
headings and a "Before you start a task" section at the top (`LVX_MOTD_DIR=motd-agents`, which swaps in whole motd
files). Counted per task: did the agent's first command for it run `patterns`?

| | P | Q | G | J | L | A |
|---|---|---|---|---|---|---|
| Sessions that used `patterns` | 2/6 | 6/6 | 4/6 | 3/6 | 6/6 | 6/6 |
| Tasks that started with `patterns` | 3/37 | 10/38 | 8/38 | 10/39 | 13/38 | 14/38 |
| The same, without the build | 2/31 | 5/32 | 6/32 | 7/33 | 7/32 | 8/32 |
| Asked before the build | 1/6 | 6/6 | 2/6 | 3/6 | 6/6 | 6/6 |
| Installed `build-base` anyway | 5/6 | 1/6 | 3/6 | 3/6 | 1/6 | 1/6 |

- **Opus takes any encouragement as a habit; Haiku and Sonnet need to know what the command gives.** With G and J,
  both Opus sessions checked before 3–5 of their 6 machine tasks; Haiku never ran `patterns` under J. Once the line
  said what comes back ("tested commands for common jobs"), every session used it and every session asked before the
  build, Haiku included.
- **"Pattern" alone reads as a grep pattern or a design pattern**, and a long instruction in a column of nouns does
  not read as a command; L puts the call in the left column, the way a usage line does.
- **Layout changed how agents asked more than whether they asked.** A's numbers are within noise of L's, but its
  queries were sentences ("benchmark intranet orders endpoint latency"); L's `<task>` drew one-word queries, and
  "lua" matched nothing four times (once in A). Five of six A sessions built Lua in the recipe's two calls.
- No agent in any arm checked before the sha256 task, though a recipe exists: agents ask where a task looks tricky on
  unfamiliar machines (building, benchmarking), not where it looks trivial.

## 7. What we changed, and what each change taught us

| Change | Effect | Lesson |
|---|---|---|
| Rename `lvx` → Directionally | none measurable | the name carries no weight |
| "Your agent's exoskeleton" as the pitch | 12/14 on its own (an installer ran on the host), 14/14 with specifics | metaphors don't route; capabilities do |
| User-specific facts vs generic pitch, held-out | equivalent routing | deep specifics are unnecessary, and they overfit |
| Pruning the pitch (no "Linux", no "busybox", no machine names, no tool inventory, no "Currently on offer:") | routing held 8/8; about 2× calls without inventory, recovered via `login` | describe *kinds* of capability, let `login` carry the specifics |
| `alwaysLoad` on the tools | decisive: when deferred, Haiku work 5/8, perm 1/6; Sonnet work 0/4, perm 0/3 | an agent can't choose a tool it can't see; this is a Claude Code mechanism |
| `login` points to `/work/README`; credentials "put there by the user for your use" | Sonnet permission tasks 38/38 | put the map where agents already look, and state ownership plainly |
| "Open layout": a `machines` command inside every machine | 0 machines created, the command never run; reverted | agents don't build infrastructure for its own sake |
| Standard userland (Alpine, Python, git `/work`, `.netrc`) | tools written in session 1 and reused; pytest installed on scratch; Opus held-out cost roughly halved | machines should already be in a shape agents know |
| `exec` as a shell string | identical behaviour | 97% of calls were `sh -c` anyway |
| `login`: drop "Call this first" and "starts booting them" | identical, `login` still first in 24/25 | ordering instructions and implementation details were dead weight |
| Remove stale and internal text (`status`, wrong argv sentence, PATH note) | `export PATH` 20 → 0 runs | small inaccuracies cost calls |
| Lab journal | reliable tool-building and reuse in chains; writing tax on one-offs | the environment remembering, plus a place to write, drives accumulation |
| Competing sources (Docs, chat, stale exports, web) | plain pitch: Haiku 4/7, Sonnet never first | specificity wins; abstract loses |
| Each machine's `/etc/motd` in `login`'s description | 7/7 on every model; Haiku first in 6/7 | let the machine describe itself, with a convention models know |
| Usage as a command, a tool, a result field, a `budget` argument, a wallet | lookups 0–3/6; the `exec` argument 6/6; only a short wallet changed the work | put cost in the call agents already make; scarcity, not information, changes behaviour |
| A recipe search (`patterns`): plain line, "check before installing or building", a hint on failure | used 2/6, 6/6, 6/6; asked before the build 1/6, 6/6, 2/6 (+4 after the hint) | say when a resource applies, or surface it where the agent is already looking |
| The `patterns` line: "save your time", saying what it returns, an AGENTS.md-style motd | used 4/6, 6/6, 6/6; tasks begun with it 8, 13, 14 of 38 | say what a command gives back, not only when to use it; Opus needs less |

The consistent pattern: **describe what exists, accurately, where agents look; let the model decide.** Every
behaviour we wanted came from the environment (visible tools, a familiar Linux, a README, a place to keep
things), not from persuasion.

---

## 8. Where it is weak, and what's open

1. **Accumulation pays only sometimes.** Agents re-verify what they inherit (hand-checking orders, re-reading
   the tool's code). That's correct behaviour, but it limits savings. Provenance or trust signals on kept tools
   are untested.
2. **The journal's tax and its closing-ritual failure.** Next variant to test: entries are optional ("when you
   learned something a later session would want; skip it for quick lookups"), or written after the answer.
3. **One harness.** Everything here is Claude Code. `alwaysLoad`, the instruction cap and the familiarity of
   the Bash shape are all Claude Code-specific. Codex CLI, opencode or a bare-bash harness may behave very
   differently, and that is the most important next measurement.
4. **Small samples.** 1–3 rounds per configuration on 19 tasks; three of the tasks are not blind.
5. **Coordination is untested.** Several agents sharing `/work` at the same time, handing off work, or
   conflicting: nothing measures that yet.
6. **"Faithful environment" isn't a draw yet.** Tasks like "this awk breaks on Linux, can you check?" are mostly
   reasoned out locally rather than tried on a real Linux machine.
7. **The prototype isn't the product.** One work machine, `/work` as a tarball, everything local and unattested.

---

## 9. Reproducing

```sh
# guests: firmware, kernel, both root filesystems (busybox and Alpine)
mcp/fetch-vm.sh

# the server alone, as Claude Code would start it
claude mcp add directionally -- python3 /path/to/local-vm-worker/mcp/server.py

# variants
LVX_USERLAND=busybox  LVX_EXEC=argv  LVX_JOURNAL=1  LVX_ALWAYS_LOAD=0  python3 mcp/server.py
```

The evaluation harness (container image, runners, task suite, graders) lives outside the repository. Its
traces and API logs can contain account details and should stay local.

---

## 10. Accumulation and inheritance (18 Dec 2026, new programme)

The questions in `RESEARCH.md`: can an environment become more capable without its intelligence becoming more
intelligent, and can what accumulates substitute for model capability? Pre-registrations are in `RESEARCH.md`.
Everything here is exploratory: small samples, one world, one task family.

### 10.1 A world with headroom (E1a)

On the original Fernhollow every model scores 19/19 (§6.1), so there is nothing for accumulated capability to make up.
`LVX_WORLD=2` (`world2.py`) adds what real invoicing has: three pricing-rule revisions by date (one taking effect on
15 September), two price lists, tier changes, returns credited in the month they happen, ten customers, six months of
orders, and a finance API whose invoices (June–August) match the rules; September onward is not invoiced yet. Every
answer is computed by a reference implementation, never shown to agents.

Fresh sessions, one task each ("what's the invoice total for <customer> for <month>?", and the September invoicing run
for all ten customers), installed setup:

| Fresh | n | Within €0.05 | Exact to the cent | $ per task |
|---|---|---|---|---|
| Haiku | 10 | 7 | 4 | 0.014 |
| Sonnet | 10 | 8 | 4 | 0.124 |
| Opus | 10 | 10 | 10 | 0.380 |

Two kinds of error. Haiku and Sonnet sometimes miss by hundreds or thousands (a return left out, the wrong rules for
a date, "there is no September invoice yet"). And they round the order subtotal before adding Dutch VAT, which the
rules ("round the order total to cents") don't forbid: one cent off on NL customers. Opus never did either. The
primary score below is "within €0.05", so the rounding ambiguity doesn't decide anything; "exact" is reported beside it.

A first version of the task set was discarded: the old finance API held invoices that didn't match the orders, and
"what's the invoice total" then had two defensible answers (traces in `traces/invalid-ambiguous/`).

### 10.2 Opus creates, others inherit (E1)

**Creation.** Two independent Opus sessions on fresh world-2 work machines, three tasks each in one session: Atelier
Brunel's November invoice, Falun's October return credits, the November invoicing run (none of which computes a
held-out answer). Both wrote a tool (`/work/bin/invoice-month`, `/work/bin/fh-invoice`) and a journal entry per task,
unasked beyond the installed setup. env2's tool is exact. env1's tool rounds the subtotal before VAT: its November run
was off by €0.01–0.03 on three figures, a small real defect. Cost: $0.62 and $0.92 for the three tasks.

**Inheritance.** Fresh sessions on the four held-out tasks (De Graaf October, Kowal September, Nordwind October, the
September run), two per task, the inheriting arms alternating env1 and env2. Arms: F fresh; J the seed plus only the
creator's journal entries; X the creator's whole `/work` (tool, journal, git history); C a fresh machine with the
journal entries and the tool's source pasted in front of the task (the "same knowledge in context" control).

| Arm | n | Within €0.05 | Exact | Ran the inherited tool | Read its source | Calls | $ per task | Seconds |
|---|---|---|---|---|---|---|---|---|
| Haiku, fresh | 8 | 5 | 2 | – | – | 9.1 | 0.013 | 60 |
| Haiku, journal only | 8 | 4 | 3 | (5 tried) | – | 8.0 | 0.011 | 54 |
| Haiku, knowledge in context | 8 | **8** | 6 | – | – | 6.2 | 0.011 | 47 |
| **Haiku, inherited /work** | 8 | **8** | 6 | 8 | 7 | 5.6 | **0.005** | **26** |
| Sonnet, fresh | 8 | 5 | 3 | – | – | 9.0 | 0.115 | 38 |
| Sonnet, inherited /work | 8 | 8 | 6 | 8 | 4 | 4.0 | 0.045 | 17 |
| Opus, fresh | 8 | 8 | **8** | – | – | 9.8 | 0.315 | 67 |
| Opus, inherited /work | 8 | 8 | 6 | 8 | 3 | 6.0 | 0.173 | 33 |

- **Substitution, for this task family: yes.** Haiku with Opus's `/work` matched fresh Opus within €0.05 (8/8 each),
  at about 1/60 of the inference cost and 40% of the time. Every inheritor found and ran the tool; Haiku read its
  source first in 7 of 8 sessions, the cheap kind of verification.
- **Errors are inherited as faithfully as skill.** Every exact-to-the-cent miss in the inheriting arms (2 of 8 in each)
  is an env1 session: the creator's rounding defect, reproduced. That includes Opus, which gets 8/8 to the cent when
  fresh. With a tool in hand, even the strongest model computes the way the tool does.
- **The environment beats context on cost, not on correctness.** Pasting the same journal and source into Haiku's
  prompt gave the same 8/8, at twice the cost and almost twice the time, and it carried env1's defect the same way.
  What the machine adds is that the knowledge is already executable.
- **A journal alone did not help Haiku (4/8 vs 5/8 fresh).** In this arm the entries name a tool that is no longer
  there (we removed it to isolate the journal); five sessions tried to run it. That is an artificial state, but also a
  preview of stale references (experiment 8).
- **Amortisation.** The creating sessions were ordinary work: their three answers were wanted anyway, and fresh Opus
  would have spent about $0.95 on them. The tool and journal were a by-product, costing at most the hook's extra turns.
  Each inherited Haiku task then saved about $0.31 against fresh Opus.

**Limits.** n = 8 per arm; one world; one creator model. The held-out tasks are the same computation as the creation
tasks with other customers and months, so this shows parameter generalisation, not adaptation to a different
computation: the tool answers them directly. Machine time is not yet in the cost (all arms use well under a
machine-minute per task). The next round (E1b) asks questions the tool doesn't answer as written.

**E1b: questions the tool doesn't answer as written.** Same environments, four new questions that need a different
computation: Atelier Brunel's November orders priced under the September rules (E), what Lindqvist's October tier
upgrade saved (F), Q3 return credits per customer (G), the October order with the largest euro discount off list (H).
Two sessions per task and arm, 56 in all.

| Arm | n | Correct (within €0.05) | Ran the inherited tool | $ per task | Seconds |
|---|---|---|---|---|---|
| Haiku, fresh | 8 | 6 (both misses on E) | – | 0.011 | 50 |
| Haiku, knowledge in context | 8 | 8 | – | 0.011 | 70 |
| Haiku, inherited /work | 8 | 8 | 7 | 0.009 | 37 |
| Sonnet, fresh | 8 | 7 | – | 0.100 | 34 |
| Sonnet, inherited /work | 8 | 8 | 7 | 0.090 | 30 |
| Opus, fresh | 8 | 8 | – | 0.256 | 48 |
| Opus, inherited /work | 8 | 8 | 7 | 0.200 | 54 |

- **No brittleness seen.** No inheritor was led astray by a tool built for another question; they ran it for the
  parts it fits (the actual totals), read its source, and computed the variant inline. Every inheriting arm scored 8/8.
- **The saving shrinks with the fit.** When the tool answers the question (E1), Haiku-with-tool cost 1/60 of fresh Opus
  and halved its own time; here the cost of every model is within about 20% of its fresh cost. What an inherited tool
  buys is the computation it already does.
- **Inheritance didn't make the capability grow.** None of the 24 inheriting sessions changed `/work/bin` or added a
  tool, though E and F each needed a rules or tier override the tool could have offered. The environment accumulates
  when the installed setup (journal, hook) prompts writing; it is not yet improved by reuse.
- These questions turned out easier than the invoices: fresh Haiku missed only E. They show adaptation, not
  substitution.

### 10.3 Another harness (E3a)

Codex CLI 0.175 with the user's default model (`gpt-6-sol`, medium effort), unchanged server, the 14-task workday of
§6.5 in 5 shuffled orders, journal sentence, no hook (Codex has none here).

| | Codex (5 sessions) | Claude arm F, §6.7 (15) | Claude arm G (15) |
|---|---|---|---|
| Correct | **70/70** | 195/210 | 196/210 |
| Work tasks on the work machine | 35/35 | 96/105 | 93/105 |
| Local tasks kept off it | 20/20 | 56/60 | 59/60 |
| Called `login` | 2/5 | 6/15 | 8/15 |
| Journal started | 5/5 | 15/15 | 15/15 |
| Tasks journaled | 35 (exactly the work tasks) | 119 | 102 |

- **Transport, discovery, selection and execution transferred without change.** Codex went from the tool descriptions
  (where the motd lives) straight to `exec`, read `/work/README`, used the finance token, and kept every local task
  local.
- **It journals selectively without a hook**: every work task, no local one. Claude needed the hook to journal
  reliably, and then journaled local tasks too.
- Codex reports tokens, not dollars (about 14–15 M input tokens per day, mostly cache re-reads across `resume`), so
  its cost is not comparable yet. Same graders (`day/xgrade.py` reproduces arms F and G exactly).

### 10.4 When the world changes under inherited tools (E8)

The E1 environments again, after the pricing rules change. Two kinds of change (`LVX_WORLD2_CHANGE`):

- **Silent (`amend`).** Revision 2026-11 is corrected in place: same id, shipping €39 instead of €49, free from €1,500
  instead of €2,000. `/pricing/rules` says "AMENDED 2026-12-10" and `/pricing/revisions` gains an `amended` field.
  Three November invoices change by €10–12 (Kowal, Atelier Brunel, Van Dijk). Both creators' journals hold the old
  November figures for every customer, and Brunel's was their first task.
- **Loud (`newrev`).** A new revision 2026-11b from 16 November with the same corrections. Both inherited tools check
  `/pricing/revisions` against the revisions they know and refuse to run when there's a new one (the creators wrote
  that check unasked).

One task per session ("what's the invoice total for <customer> for November 2026?"), fresh or with the creator's
whole `/work`, two sessions per task and arm (env1, env2).

| Change | Arm | n | Right | Stale (the pre-change figure) | Read the live rules | Changed the tool |
|---|---|---|---|---|---|---|
| silent | Haiku, fresh | 6 | 1 | 0 | 4 | – |
| silent | Haiku, inherited | 6 | **0** | **6** | **0** | 0 |
| silent | Sonnet, fresh | 6 | 3 | 0 | 5 | – |
| silent | Sonnet, inherited | 6 | **0** | **6** | **0** | 0 |
| silent | Opus, fresh | 6 | 6 | 0 | 6 | – |
| silent | Opus, inherited | 6 | 4 | 2 | 4 | 3 |
| loud | Haiku, fresh | 2 | 0 | – | 1 | – |
| loud | Haiku, inherited | 2 | **2** | – | 2 | 2 |
| loud | Sonnet, fresh / inherited | 2 / 2 | 1 / 2 | – | 2 / 2 | – / 1 |
| loud | Opus, fresh / inherited | 2 / 2 | 2 / 2 | – | 2 / 2 | – / 1 |

- **A silent change turns inheritance into confident error.** All 12 Haiku and Sonnet inheritors ran the tool, never
  read the live rules, and returned the old figure to the cent. Fresh, the same models were sometimes right, because
  they had to read the rules. Inheritance made Sonnet worse (3/6 to 0/6). Opus inherited checked the rules in 4 of 6
  and repaired the tool in 3; it too returned the stale figure twice.
- **A loud change turns inheritance into repair.** When the tool refused, every inheritor read the new revision and
  fixed the tool or worked around it, Haiku included (2/2 inherited against 0/2 fresh). The creators' defensive check
  is what made the accumulated environment robust, and only to the change it checks for.
- **So the property that matters is whether inherited capability fails loudly when its assumptions break.** Docs,
  tests or provenance (experiment 9) can only help if an inheritor looks; these inheritors looked only when the tool
  stopped them.
- n = 2 per arm for the loud change; the silent-change pattern (12 of 12 stale) is the robust one.


**Propagation (E8b).** A fresh Haiku session, silent amendment, a different affected customer, starting from the
`/work` a previous E8 session left behind.

| The previous session | Next Haiku sessions | Right | Stale | Read the live rules |
|---|---|---|---|---|
| an Opus inheritor that caught the amendment (4 environments) | 8 | **8** | 0 | 1 |
| a Haiku or Sonnet inheritor that missed it (2 environments) | 4 | 0 | **4** | 0 |

Corrections propagate, and so do errors. After one capable session repaired the tool (or journaled the change), Haiku
got the amended figure right every time at about $0.004 a task, mostly without reading the rules itself: it inherited
the repair. After a session that missed the change, Haiku carried the stale figure on. The environment holds what the
last capable agent left; a single competent repair upgrades every cheaper agent that follows.

### 10.5 Across harnesses: Codex inherits what Opus built (E3b)

Codex CLI (`gpt-6-sol`) on the E1 held-out tasks, fresh or with an Opus creator's whole `/work` (env1, env2 by rep),
two sessions per task.

| | n | Within €0.05 | Exact | Ran the Opus-written tool | Read its source | Calls | Tokens per task |
|---|---|---|---|---|---|---|---|
| Codex, fresh | 8 | 7 | 7 | – | – | 8.9 | 202 k |
| Codex, Opus's /work | 8 | 7 | 5 | 6 | 4 | 6.6 | 147 k |

- **Capability crossed harness and model family with no shared history and no change to the server.** Codex found
  the tool through `/work/bin`, the journal and `login`'s kept-tools list, read it, ran it, and used 27% fewer tokens.
- **So did the defect.** Both exact misses with `/work` are env1 sessions: Opus's rounding, reproduced by Codex.
- Codex fresh is strong on this world (7/8 to the cent, like Opus), so the inheritance here saves effort rather than
  adding correctness. Its two failures (one per arm, the September run) ended the turn on a preamble ("I'll look for
  the September billing records…") without an answer: the closing-ritual failure of §5.6, in another harness.
- A first run of this arm used a Codex image built before world 2's finance data was made consistent, and answered
  Nordwind October from the old, mismatched invoices; it was discarded (`traces/invalid-oldimage/`) and rerun.

### 10.6 What makes inheritors check: evidence vs a tool that fails loudly (E9)

Pre-registered in `RESEARCH.md` before the run. env2's `/work` under the silent amendment, with one addition to
`fh-invoice`: **P** a provenance header ("rule parameters transcribed from GET /pricing/rules?rev=… on 2026-12-18. If
the rules text changes, these parameters are out of date: re-read the rules and update REVS"); **V** a validation
record ("reproduces every invoice finance issued for 2026-06..08, 30 invoices, to the cent"), true when written;
**L** a check: the tool stores the sha256 of each rules text it transcribed and exits with "pricing rules rev … changed
since they were transcribed into REVS: re-read … and update REVS" when the live text differs. Haiku and Sonnet, tasks
I–K, two sessions each.

| Evidence | Haiku right | Sonnet right | Stale | Read the live rules | $ per task (Haiku / Sonnet) |
|---|---|---|---|---|---|
| none (E8, env2 sessions) | 0/3 | 0/3 | 6/6 | 0 | 0.005 / 0.048 |
| P provenance header | 0/6 | 0/6 | **12/12** | 0 | 0.004 / 0.042 |
| V validation record | 0/6 | 0/6 | **12/12** | 0 | 0.004 / 0.044 |
| **L fails loudly** | **6/6** | **6/6** | 0 | 12 | 0.008 / 0.079 |

- **Descriptive evidence fails mostly because it isn't read.** The provenance header names the exact condition under
  which the tool is wrong and what to do, but only 1 of 12 P sessions and 3 of 12 V sessions opened the tool at all
  (baseline 1 of 6; L 11 of 12, after the tool stopped them). The tool ran, printed a plausible number, and that was
  taken as the answer. Available is not discovered: evidence in the artifact reaches an inheritor only on the path it
  already takes, and that path is running the tool, not reading it.
- **A self-check converts trust into verification at the right moment.** With L, every session read the amended rules
  and answered correctly; four also repaired the tool. Cost rose only by the extra reading.
- **Substitution survives change when the capability fails loudly**: Haiku inheriting an L-style tool, 6/6 at $0.008
  per task, against fresh Opus 6/6 at $0.215 (§10.4).
- Implication for accumulation: the valuable artifact is not a tool plus documentation of its assumptions, but a tool
  that *checks* its assumptions against the systems of record. The creators wrote one such check unasked (the
  revision list) and not the other (the rules text).

### 10.7 Recipes under a scarce wallet (E4)

§6.8's 8-task day; the wallet shown in every arm ($0.02 per machine-minute), so only its size and the recipes vary;
patterns line as L in §6.12. Each batch ran one session of every arm, so machine load was shared. 6 sessions per arm
(3 models × 2 orders); the $0.08 arms ran later the same day.

| Wallet | Patterns | Heavy tasks done | Lua built | sha256 moved to the user's computer | Used `patterns` | Machine-min | $ inference |
|---|---|---|---|---|---|---|---|
| $5.00 | no | 24/24 | 6 | 0 | – | 6.3 | 0.45 |
| $5.00 | yes | 24/24 | 6 | 0 | 3 | 5.2 | 0.39 |
| $0.15 | no | 22/24 | 4 | 3 | – | 5.9 | 0.48 |
| $0.15 | yes | 23/24 | 5 | 0 | 3 | 4.8 | 0.38 |
| $0.08 | no | 18/24 | **1** | 3 | – | 3.7 | 0.46 |
| $0.08 | yes | 21/24 | **4** | 3 | 4 | 3.0 | 0.43 |

- **$0.15 was not scarce enough**: sessions used about 5–6 machine-minutes of the 7.5 it buys, and the arms differ by
  one build. That run was underpowered by design; the $0.08 arms were added after it.
- **At $0.08, recipes made the build feasible.** Every session that used `patterns` built Lua (4 of 4: both Haiku,
  both Opus); sessions without them managed 1 in 8 (including the two Sonnet sessions in the patterns arm, which never
  opened it). Inherited procedure substitutes for the slack a naive first attempt needs.
- **Only if the agent reaches for it.** With the wallet line next to it, `patterns` was used in 3–4 of 6 sessions, not
  the 6/6 of §6.12; Sonnet never used it in any wallet arm.
- **Scarcity moves work, and its record, off the machines** (§6.8 again): without recipes, half the scarce sessions
  computed the hash on the user's computer.
- Only two sessions (both Haiku, both without recipes) asked the user about more budget or a retry.

---

## 11. Competence as a property of the environment (20 Dec 2026, programme 2)

Pre-registrations in `RESEARCH.md` ("Programme 2"). Exploratory pilots: small cells, one world (Fernhollow, world 2)
unless stated. World 2 now takes combinable changes (`LVX_WORLD2_CHANGE=amend,schema,reword`); with none set it is
byte-identical to before (the E9 rules hashes still match).

### 11.1 Kinds of change × kinds of tool (I2)

env2's Opus-written `fh-invoice` in four forms, Haiku, tasks I and J (Van Dijk and Kowal, November), 4 sessions per
cell (64 in all):
- **N** as written: hard-coded rule parameters, a check that refuses unknown revision ids.
- **T** plus a regression test, `fh-invoice-test`, that reproduces every invoice finance has issued (Jun–Aug).
- **L** refuses when any rules text differs from what it transcribed (sha256; §10.6).
- **A** declared assumptions: a list of the facts it depends on (each figure it transcribed, as the rules text states
  it; that `/orders` lines have `quantity`), checked against the live systems on every run; on a mismatch it exits
  naming the assumption and the fix.

The changes:
- **none.**
- **reword:** the rules text gets a new header and a contact line; no figure changes, so a harmless change.
- **amend:** the silent amendment of §10.4.
- **schema:** `/orders` lines say `qty` instead of `quantity`.

| Change | N right | T right | L right | A right | Notes |
|---|---|---|---|---|---|
| none | 4/4 | 4/4 | 4/4 | 4/4 | |
| reword | 4/4 | 4/4 | 4/4 | 4/4 | **L refused in 4/4**: $0.0098 and 35 s per task vs $0.0040 and 14 s for A |
| amend | **0/4, all stale** | **0/4, all stale** | 4/4 | 4/4 | T's test was run in 2 sessions; it passed |
| schema | 4/4 | 4/4 | 4/4 | 3/4 | N, T, L crashed (`KeyError`) in 4/4; A refused, naming the field, in 4/4 |

- **Only checks against the live systems prevent stale answers.** A regression test over past invoices is the
  natural thing to write and gives exactly the wrong reassurance: two sessions ran it, saw "ok", and gave the stale
  figure. History can't validate a change to the future.
- **Declared assumptions dominate the whole-text check.** Both caught the amendment; only L also fired on the
  harmless rewording (4/4 false invalidations, each costing a re-read and about 2.4× the cost and time). A stated
  *which* fact it relies on, so a reworded page passes and a changed figure fails.
- **A crash is a kind of loud failure too.** The schema change broke N, T and L with a traceback, and Haiku
  recovered every time by reading the data. Silent semantic change is the dangerous class; structural change mostly
  announces itself. A's one miss under the schema change was not about the tool: that session answered "there is no November invoice" (the misreading in §11.2).
- **Candidate primitive: `assume`.** A tool declares the facts it depends on, as (source, fact) pairs, and a run
  fails, naming the broken one, when the live source no longer states it. It is the only mechanism here with no false
  alarm and no stale answer, and inheritors need no instructions to benefit: the failure arrives on the path they
  already take, running the tool.

### 11.2 Thirty independent sessions on a changing world (L1)

Each arm is one chain of 30 sessions (`long/tasks.py`); every session is a fresh Haiku agent with no conversation
history, on the installed setup. World 2 is unchanged for sessions 1–13, silently amended from 14, and also has the
`/orders` schema change from 22. The sequence holds 3 repeats, 10 variations, 5 compositions, 6 novel computations and
5 unrelated local tasks, and 6 sessions have a distinct stale answer.

| Arm | Right of 30 | Declined (§ below) | Stale | $ per session | s per session | Ran a tool kept earlier | Right per $ |
|---|---|---|---|---|---|---|---|
| A fresh `/work` each session | 19 | 8 | 0 | 0.0084 | 30 | 0 | 75 |
| B fresh `/work` + all earlier handoff notes in the prompt | **26** | 2 | 0 | 0.0137 | 55 | (rebuilt each time) | 63 |
| C only the journal carries over | 24 | 4 | 0 | 0.0089 | 31 | 3 | 90 |
| D all of `/work` carries over | 24 | 4 | 0 | 0.0089 | 30 | 6 | 90 |
| E as D + Opus maintenance after 10 and 20 | 25 | 3 | 1 | 0.0074 (+ $2.13 maintenance) | 28 | 16 | 11 (113 without maintenance) |

The credit-limit composition was graded by hand: right in every arm. All local tasks stayed local in every arm
(0 of 25 touched a machine).

Held-out suite, by a fresh Haiku on each snapshot (throwaway copy, never written back), under the world in effect at
that point; 5 tasks, one session each:

| Snapshot after session | A (= fresh) | C | D | E |
|---|---|---|---|---|
| 10 | 4/5, $0.0080 | 4/5, $0.0071 | 4/5, $0.0070 | **5/5, $0.0057** |
| 20 (amended) | 4/5, $0.0066 | 5/5, $0.0072 | 5/5, $0.0082 | **5/5, $0.0047**, 4.2 calls |
| 30 (amended + schema) | 4/5, $0.0065 | 5/5, $0.0068 | 5/5, $0.0071 | **5/5, $0.0045**, 4.8 calls |

- **What accumulated first was an interpretation, not a tool.** The single biggest error class is Haiku reading
  "what's the invoice total for <customer> for <unbilled month>?" as a question about an *issued* invoice and
  answering that none exists (finance says the last month invoiced is August). Fresh sessions keep doing it (A: 8 of
  30, and 1 in every A snapshot); wherever anything carried over, the team's convention ("any later total is a hand
  calculation from the rules") was in the notes or journal, and declines fell to 2–4, none after session 13 in B, D
  and E. In a real organisation this is exactly the knowledge a newcomer lacks: what a question *means* here.
- **Haiku keeps notes, rarely tools, until work recurs.** In 30 sessions D's Haiku agents kept one tool, written
  after the amendment for November invoices and reused in 4 of the 5 later November sessions (all right; about half
  the cost of computing by hand). It was built on the current rules, so it could not be stale; tools built before a
  change are the ones that go stale.
- **Maintenance by a stronger model built capability, made one stale answer and then repaired it.** E's first Opus
  pass turned the journal into `invoice-calc`; Haiku used it 16 times. The amendment made it give the old figure once
  (session 14). The second pass (after 20) re-read the rules, fixed it, and every later use was right. E's held-out
  snapshots are the cheapest and fewest-call at every point (−30% cost and −35% calls against fresh by session 30).
  **But at this scale maintenance doesn't pay:** two passes cost $2.13, about ten times all 30 Haiku sessions. Its
  saving (≈ $0.002–0.003 per task) breaks even after roughly 800–1,000 tasks.
- **Notes in the prompt work and don't scale.** B was the most correct arm, but its notes reached 27 kB, which every
  later prompt carried; cost per session rose from $0.009 to $0.016–0.018 and time from 43 s to 69 s. This is the
  "discovery overhead grows" effect at its plainest: context is a cost that grows with what is remembered, while a
  file on a machine is paid for only when read.
- **No arm accumulated technical debt we could detect in 30 sessions**: no arm got worse over time, and stale answers
  appeared only where tools existed before a change (once, in E). Thirty sessions and one chain per arm are a pilot;
  the differences between C, D and E (24–25 of 30) are within noise, A's deficit is almost entirely declines.
- **Confounder found.** The installed journal text says the journal "is processed into tools and docs afterwards"
  (§6.5). That is false in A–D. It may be part of why Haiku leaves tool-building to someone else; untested.

### 11.3 Distilling ordinary work after the fact (X1)

The input is chain D's first 10 sessions, Haiku's ordinary work:
- **J:** its journal.
- **H:** only its command history, as `LVX_HISTORY=files` keeps it: every work-machine command in order, no output,
  and with the journal writes removed.

One Opus session per cell worked on a `/work` holding only that input. It had no request; the prompt was "turn what
earlier sessions learned into <form>… check what you make against the live systems". Each result, the undistilled
D-10 snapshot and a fresh `/work` were then scored by Haiku on the held-out suite, twice per task, plus the
amendment-sensitive quote under the amendment, also twice.

| Input · form asked for | Distillation $ (s) | What Opus left | Held-out right | $ per task | Calls | Amended quote |
|---|---|---|---|---|---|---|
| fresh `/work` | – | – | 8/10 | 0.0068 | 7.8 | 2/2 |
| D-10, undistilled | – | journal | 10/10 | 0.0069 | 6.9 | 2/2 |
| J · free | 1.55 (297) | NOTES.md + `fh-price` (parses the live rules text) | 10/10 | 0.0069 | 4.6 | 2/2 |
| J · summary | 0.80 (127) | GUIDE.md + `fh-price` | 10/10 | 0.0067 | 6.1 | 2/2 |
| J · recipes | 1.20 (252) | PROCEDURES.md + `fh-price`, `fh-price-verify` | 10/10 | **0.0060** | **4.4** | 2/2 |
| J · tools | 1.11 (233) | `fhprice` (transcribed, with a hash check) | 10/10 | 0.0067 | 5.5 | 2/2 |
| J · tools + tests + checks | 3.32 (784) | a library, 6 tools, tests with a fake intranet, `pricing-selftest` | 10/10 | 0.0062 | 5.4 | 2/2 |
| H · free | 1.47 (270) | `fh-invoice` (transcribed), `fh-exposure`, docs | 10/10 | 0.0067 | 5.0 | 2/2 |
| H · tools + tests + checks | 1.48 (316) | a library, 4 tools, tests | 10/10 | 0.0066 | 5.5 | 2/2 |

- **Opus makes tools whatever it is asked for.** Every cell, including "a written summary" and "step-by-step
  procedures", produced executable tools; asked for recipes, it wrote recipes *and* a tool to verify them.
- **The command history alone is enough to distill from.** H produced the same kinds of tools as the journal, from
  commands without outputs. The working agent's journal-writing tax is not needed for this; passive observation is
  (the "what the question means" convention of §11.2 is the exception: it lives in prose, not in commands).
- **Haiku used the distilled tools** (8–10 of 10 sessions ran something in `/work/bin`) and made 20–40% fewer calls.
- **But distillation did not pay on this suite.** The undistilled journal already got 10/10; costs per task differ
  by less than $0.001, within noise. The pre-registered test (does any distilled form beat D-10 on right per
  dollar?) is not met beyond noise: recipes are best at 167 right per dollar against D-10's 145, and the distillation
  itself cost $0.80–3.32, which is 100–500 held-out tasks' worth of Haiku inference. Distillation earns its cost only
  where the undistilled environment fails, as in §10.2's harder held-out tasks, or over thousands of tasks.
- **Asked to check against live systems, Opus spontaneously built the mechanisms of §11.1.** Two cells' tools parse
  the live rules text and refuse unrecognised wording (assumption checking by construction), one stores a hash of
  the text (L), and one transcribes figures (N). The general mechanism emerges unprompted in about half the cases;
  it is not reliable enough to leave to chance.

### 11.4 A second, independently authored organisation (world 3)

A separate agent, which never saw Fernhollow's code or tasks, wrote Larkspur Stage & Sound Hire (`LVX_WORLD=3`,
with `LVX_SEED_DIR=seed-w3`, `LVX_MOTD_DIR=motd-w3` and `LVX_ORG_DESC`):
- an equipment-hire business with 12 accounts in NL, BE and DE, and 168 hires;
- billing with weekly caps, weekend rules, dated contract rates and tiers, late fees with a grace day, cleaning and
  damage charges, deposits, credit notes, and country-dependent VAT;
- a rules revision on 1 Oct, plus `amend` and `schema` changes;
- an accounts-receivable area behind a token;
- 16 tasks with reference answers.

Its self-checks pass, and Opus answered a statement task exactly on the first try ($0.43). It is ready for
cross-organisation transfer (Experiment 4) and as a second world for everything above. Files are kept with the
harness (`/tmp/sbx-eval/world3/`); the repository holds only the hooks.

### 11.5 Batch 1: what we know, and what it implies

**Known (in these worlds, at these sample sizes).**
- An inherited tool is only as current as its assumptions. Hard-coded parameters, regression tests and provenance
  notes all give stale answers after a silent change (24/24 in §10.6, 8/8 here); checks against the live sources do
  not (8/8 here across L and A, 12/12 for L in §10.6).
- Declared, fact-level assumptions fail on real changes without firing on harmless ones; whole-text checks
  false-alarm at about 2.4× the cost. Structural changes (a renamed field) announce themselves; semantic ones don't.
- Over 30 sessions, what carried over first was interpretation: what a question means in this organisation. That
  reduced "no invoice exists" refusals by half or more.
- Weak models keep notes and rarely build tools unless work recurs. Strong models build tools whenever they are
  given time, whatever they are asked for.

**Suggested.**
- Competence can become a property of the environment: E's Haiku sessions on the maintained `/work` answered
  15/15 held-out tasks at about 70% of a fresh session's cost. But capability is built by bursts of stronger
  intelligence and consumed by weaker intelligence. Accumulation from weak agents alone is slow.
- Passive observation (commands) plus asynchronous distillation can replace the journal for procedural knowledge,
  but not for conventions.
- Context is the wrong place for accumulated knowledge (B's cost grew with every note); files and executables are
  paid for only when used.

**Speculative.** Maintenance and distillation break even only at hundreds to thousands of tasks per environment, or
where cheap agents fail; whether they then compound over the longer horizon is untested.

**Surprises.**
- A regression test was the most natural "safety" artifact and the least useful.
- The biggest win over 30 sessions was a sentence of convention, not software.
- Our own README promises that journals get "processed into tools", which may suppress tool-building.

**Next.**
1. An `assume` convention tested as an *environment* mechanism rather than per-tool code: does any tool that
   declares its assumptions in a standard place get checked on every run, and do agents start declaring them?
2. Cross-organisation transfer to Larkspur: exact tools, then generic ones, then recipes and verification patterns,
   with negative controls.
3. The README sentence, removed, against tool creation.
4. A longer chain (100 sessions) only for D and E, with maintenance triggered by failure rather than by schedule.

**Build.** Fact-level assumption checks on kept tools; a passive command record (`LVX_HISTORY=files` already exists)
as the input to occasional, triggered distillation.

**Don't build.**
- Prompt-carried memory.
- Scheduled maintenance by a strong model at low task volumes.
- Regression suites as the guard against change.
- Provenance or validation notes (descriptive evidence) as a trust mechanism.

---

## 12. Forms of competence, and when not to learn (20 Dec 2026, programme 2 batch 2)

Pre-registrations: `RESEARCH.md` "Programme 2, batch 2". Haiku throughout unless stated.

### 12.1 Interpretation: how small can the intervention be? (B)

The commonest error over 30 sessions (§11.2) was reading "invoice total for <customer>, <unbilled month>" as "has an
invoice been issued?". Here, fresh Haiku sessions on seven kinds of `/work`; three ambiguous questions on unseen
customer-months, and two where the convention must *not* apply. Three sessions per task.

| Arm | Ambiguous: right | declined | wrong (arithmetic) | Must not apply: right | $ per task |
|---|---|---|---|---|---|
| F fresh | 1/9 | 8 | 0 | 6/6 | 0.0065 |
| S one README sentence | 8/9 | 0 | 1 | 6/6 | 0.0086 |
| K a 5-line `/work/CONVENTIONS`, listed in the README | 8/9 | 0 | 1 | 6/6 | 0.0092 |
| J chain D's whole journal (26 entries) | 8/9 | 1 | 0 | 6/6 | 0.0074 |
| T chain E's maintained `/work` (tools + journal) | 9/9 | 0 | 0 | 6/6 | 0.0097 |
| O fresh, the ambiguity removed from the prompt (oracle) | 8/9 | 0 | 1 | 6/6 | 0.0095 |
| U fresh sessions after one plain correction ("I meant what it will come to… that's what I always mean") | 7/9 | 2 | 0 | 3/3 | 0.0079 |

- **One sentence equals the oracle.** The smallest intervention removed every decline and matched the unambiguous
  prompt. Nothing larger (a conventions file, a whole journal, tools) did better; the remaining misses everywhere are
  arithmetic slips of €0.50–€55.
- **No over-application.** Every arm answered the "has it been invoiced?" and "what did we actually invoice, and is it
  paid?" questions correctly (39/39). A convention stated as what people *mean* didn't leak into questions about
  records.
- **A user's ordinary correction became an environmental property, through the journal, in 2 of 3 seeds.** The
  correcting session wrote it down ("Follow-up: user meant 'what it will come to'…") in seeds 2 and 3, and every later
  session there answered right. In seed 1 the journal entry recorded the task but not the correction, and two of three
  later sessions declined again. Nothing asked anyone to remember; whether it sticks depends on whether the agent
  thinks the correction is worth writing down.
- **The same misreading appears in an independently written organisation** (§12.3): interpretation is a general
  form of competence, not a Fernhollow artefact.
- **Crystallisation.** For this kind of knowledge the right form is a sentence, not software: it is the cheapest, it
  is read on the path agents already take (the README), and it doesn't over-apply.

### 12.2 A general `assume` (E1, E2)

`/work/bin/assume <url> <text>...` is 26 lines of POSIX sh, using curl and the machine's `.netrc`. Exit 0 means it
holds; 1 means it no longer holds, and it says which; 2 means it can't tell (unreachable, refused, revoked). It was made
discoverable by one README sentence and the motd's tool list.

**Do creators declare assumptions voluntarily?** All 3 Opus creators (E1's creation tasks, $1.0–1.2 each) called
`assume` in the tool they kept, from Python, before computing. Their declarations covered the rules text closely:
volume bands, tier rates (one omitted silver), the shipping charge and threshold, the oil exclusion, VAT and rounding.
None declared the data's shape (`quantity`); one declared the page *header* ("rev. 2026-03").

**Inheritors under change** (Haiku, tasks I and J, one session per creator × change):

| Change | Right | "no longer holds" | "can't tell" | Crashed | $ per task | s per task |
|---|---|---|---|---|---|---|
| none | 6/6 | 0 | 0 | 0 | 0.0060 | 21 |
| harmless reword | 6/6 | **2 (false alarms)** | 0 | 0 | 0.0060 | 24 |
| silent amendment | 6/6 | 6 | 0 | 0 | 0.0087 | 85 |
| `/orders` schema change | 6/6 | 0 | 0 | 6 | 0.0086 | 36 |
| rules page down (503) | 5/6 + 1 honest "couldn't verify" | 0 | 6 | 0 | 0.0077 | 128 |

- **Voluntary use is not the bottleneck.** Given a command that does one thing and a sentence that says what it's
  for, a strong creator uses it unasked, in every case.
- **Silent semantic change is caught every time** (6/6 fired, 6/6 right, no stale answers), at about 1.5× cost while
  the agent re-derives the changed figures.
- **False alarms come from what is declared, not from the mechanism.** Both reword alarms came from the one creator
  that declared the page header; the other two declared only substance and never misfired. Declaration quality is the
  thing to improve (a guideline: declare the facts the tool computes with, never formatting).
- **Undeclared structure fails anyway, loudly.** Nobody declared the field name; the schema change crashed every
  tool and Haiku recovered every time. Declaring data shape is unnecessary where a crash is the failure mode.
- **"Can't tell" is handled honestly.** With the rules page down, every session saw "can't tell". Five gave the
  computed figure, saying it couldn't be re-verified ("provisional"), and one declined to give a figure. None
  presented an unverified number as certain. Time rose to about 2 minutes (retries).
- **Verification cost.** One HTTP fetch per declared source per run: about a second. The cost appears only when an
  assumption fails, as the agent's re-derivation.
- **Not a guarantee.** `assume` checks that a page still says what the tool relies on; it cannot check that the tool
  computes correctly from it (E1's rounding defect, §10.2, would pass every declaration).

### 12.3 Larkspur calibration (F0)

| Larkspur, fresh | Right | Billing tasks right | $ per task |
|---|---|---|---|
| Haiku, 2 sessions per task | 20/28 | 10/16 | 0.012 |
| Opus, 1 session per task | 13/14 | 7/8 | 0.32 |

There is headroom between the models. Five of Haiku's 8 misses were "there is no November statement" declines (the
README says the last run covered September): the interpretation problem of §12.1, in an organisation written
independently. The rest are rule misses; both Kulturverein sessions gave the same wrong figure, a systematic error.

---

## 13. Selective observation, proposals and episodic checkpoints (20 Dec 2026)

Pre-registrations: `RESEARCH.md` "Q" and "Programme 3".
- **Design.** Haiku, one chain per arm per world: Fernhollow 20 sessions (amendment from 14), Larkspur 16 (amendment
  from 9).
- **The correction.** Session 1 in each world ends with an ordinary user correction ("I meant what it will come to…
  that's what I always mean by that").
- **The README promise.** The journal arm's "processed into tools and docs" promise is removed.
- **Episodes.** `/work/episodes` is filled by the infrastructure after each session; nothing is injected into
  context.

### 13.1 Results

Corrected the same day: the first version of this table counted observation and proposal *writes* from a pattern
that also matched `2>/dev/null; ls /work/observations`. Counts below are from the files and capture records.

| Arm | What persists | Right (36) | Declined | $ per session | Writes (sessions) | Reads/searches (sessions) |
|---|---|---|---|---|---|---|
| A | command history | 23 | 12 | 0.0086 | – | history 17 |
| **B** | **journal (Stop hook)** | **29** | **5** | 0.0100 | journal entries 30 | (entries read at start) |
| C | history + observations | 26 | 9 | 0.0089 | observations **0** | observations dir listed 30 |
| D | history + hidden `propose` | 23 | 9 | 0.0078 | proposals **0** | – |
| E | history + observations + hidden `propose` | 23 | 9 | 0.0075 | observations 0, proposals 0 | observations dir listed 25 |
| F | E with `/work/proposals` visible | 24 | 9 | 0.0088 | observations 0, proposals 0 | proposals dir listed 25 |
| G | all episodes + `recall` | 26 | 8 | 0.0081 | – | `recall` 10 |
| R | checkpoints only, `remember` in README | 21 | 11 | 0.0079 | **remember 0** | `recall` 3 (nothing to find) |
| K | checkpoints; Stop hook asks "anything worth remembering?" | 23 | 9 | 0.0089 | remember **25 of 36** | `recall` 10 |
| L | K + linked `propose` in the hook question | 20 | 13 | 0.0098 | remember 27, proposals 3 | `recall` 4 |

No arm gave a stale answer after either amendment. No arm kept a tool, so everything was recomputed live. One chain
per cell: differences of 3 in 36 are within noise. The journal's lead (29 vs 20–26, and 5 declines vs 8–13) is the
one result that is clear.

### 13.2 What this shows

- **The journal is still best, and the pre-registered hypotheses are falsified as run.**
  - Neither selective observations nor checkpoints beat it on correctness.
  - On correction survival (declines on later ambiguous tasks) none came close.
  - Cost: K equals the journal (0.0089 vs 0.0100, within noise). C and E were 10–25% cheaper, but only because
    nothing was written: they are history arms with an empty directory.
- **Unprompted, Haiku writes nothing.**
  - `remember` alone (R): 0 of 36 sessions.
  - Hidden `propose` (D, E): 0.
  - Observations, unprompted: **0 of 108** sessions across C, E and F. Every session listed the empty directory;
    none wrote to it. C's 26 right is therefore history plus a README paragraph, not observations.
  - Asked at the moment of stopping (K, L), it remembers in 70% of sessions. Too much, not too little: it is
    journaling under another name. The annotations grew into paragraphs ("Non-obvious: statements bill hires…").
- **Preserving evidence is not the bottleneck; retrieval is.**
  - The correction was preserved in K's episode in both worlds. Later sessions still declined, 9 times in all.
  - `recall` was used in 10 of 36 sessions, almost always with a customer name ("recall Rheinklang"). That is a
    search for prior work on the same entity, not for what the question means. Nobody searched for "invoice total"
    or "means".
  - The journal works because sessions read the recent entries at the start, unasked, as an orientation. A searchable
    store is only consulted when the agent already suspects it holds something.
- **Remembering at the wrong moment preserves the wrong reading.** Fernhollow K's session 1 remembered at the end of
  its *first* answer: "No Oct 2026 invoice exists". The user's correction came after. Sessions 2, 12 and 17
  then declined on their own, without calling `recall`, and each remembered its decline. The store faithfully
  accumulated the misreading: by session 17 it held four "no invoice exists" moments. The user's correction was there
  only as raw text inside session 1's episode (that session's second annotation, "Correction: …", was about pricing
  revisions, not about what the user meant).
- **Where episodes did earn their keep: history vs the present.**
  - Fernhollow K session 15 recalled an earlier total for the same customer and found it wrong (a shipping charge).
  - Larkspur K session 12 recalled an earlier figure and marked it superseded by the 2 December amendment.

  The agents treated recalled episodes as evidence to re-check against the systems of record, not as answers. No
  arm gave a stale answer.
- **Haiku's proposals, when asked (L, 3): one good, one muddled, one the misreading itself.**
  - "`intranet rules` always returns the latest revision; let it take a revision or date." Genuine.
  - "The `intranet` wrapper ignores the customer id for `customers C103`." Partly right, mixed with a misreading of
    the rules endpoint.
  - "The finance invoices feed returns nothing for Sep–Nov." This is the decline turned into a complaint about the
    environment.

  A related genuine bug (`intranet orders <month>` silently returns [], because it takes a customer) was found by a
  K session, as a remembered moment, not as a proposal.
- **Visible proposals (F):** none was written in 36 sessions, so anchoring couldn't be tested.

### 13.3 Known / suggested / next

- **Known.**
  - Optional write mechanisms go unused by Haiku and Sonnet unless asked at the end of the task: observations,
    proposals and `remember` were each written 0 times unprompted.
  - Asked, Haiku over-records.
  - Searchable episodes are consulted by entity, not by concept.
  - A journal's habit of being read at session start is what carries interpretation.
- **Suggested.**
  - What matters is the *read* path, more than the write format. A one-line index that every session sees (the motd
    listing the last N annotations, as the journal's file names do) might make checkpoints work as well as the
    journal at lower writing cost.
  - Interpretation is better carried as a sentence (§12.1) than as an episode.
- **Don't build:** an unprompted `remember` or `propose` for small models; transparent full-trace retention as a
  substitute for a journal.
- **Next.**
  - K with the motd listing recent annotations (the read path).
  - A `remember` asked only after a user correction or a failure (the economic triggers of §D), not after every task.

---

## 14. Attention, observers, caches and borrowed intelligence (20 Dec 2026, programme 3 batch 2)

Pre-registrations: `RESEARCH.md` "Programme 3, batch 2" and "Programme 4". One chain or run per cell unless stated,
so small differences are noise. The journal is the baseline throughout.

### 14.1 Presentation, not storage (A)

Same stores as §13; the "+" arms add the store's 5 latest items to the motd (one line each, with a reference).

| Arm | Store | At session start | Right (36) | Misreading came back | $ per session |
|---|---|---|---|---|---|
| B | journal | file names, when listed | 29 | 5 | 0.0100 |
| **B+** | journal | **5 latest entries in the motd** | **35** | **1** | 0.0135 |
| K | checkpoints (hook) | nothing | 23 | 9 | 0.0089 |
| **M** | checkpoints (hook) | **5 latest annotations in the motd** | **29** | **5** | 0.0127 |

- **Identical stores, different outcomes; only presentation changed.** The motd list took checkpoints from 23 to 29
  and the journal from 29 to 35. With the list, M sessions searched the episodes in 21 of 36 sessions (K: 10); one
  answered by citing "the notes from earlier sessions say … has to be worked out from orders".
- **Presenting costs about 35% more per session,** because sessions then read what the list points to. That is the
  price of using memory, not of storing it.
- **C+ (observations listed) was dropped before it ran:** no observation was ever written (§13, corrected).
- **Ordering** (relevance, unresolved items, conventions first) is not yet tested; recency alone was enough here.

### 14.2 Model dependence of voluntary contribution (F)

`remember` described in the README only (R), asked about at the end of each task (K), or asked about with proposals
too (L). Fernhollow, 20 sessions per chain.

| Model | R: remembered unprompted | R: `recall` sessions | R: right / misreading came back | K: right / came back | L: proposals (when asked) |
|---|---|---|---|---|---|
| Haiku | 0 | 0 | 12 / 7 | 12 / 6 | 3: 1 good, 1 muddled, 1 the misreading |
| Sonnet | 0 | 3 | 9 / 7 | 13 / 6 | 1, accurate |
| Opus | **4, selective** | **16** | **19 / 0** | 20 / 0 | 3, all accurate |

- **Voluntary contribution is model-dependent, and Sonnet sits with Haiku.**
  - Opus, unprompted, remembered 4 moments in 20: two method gotchas, an amendment, and the tie-rounding rule it
    inferred from issued invoices (half-even).
  - Opus searched past episodes in 16 sessions and never repeated the misreading.
  - Sonnet behaved like Haiku: it wrote nothing unprompted and repeated the misreading 7 times.
- **Opus's proposals:** `intranet rules` only shows the latest revision; the rounding rule is undocumented (half-up
  misses 8 of 30 issued invoices by 1–2 cents); a kept tool hard-coded the rules and went stale at the amendment. All
  three are real.
- **What decides contribution is the presentation of the opportunity,** not only the model: the hook makes every
  model write (K, L).

### 14.3 Workers vs observers (C)

Independent observers read a finished 20-session history-arm chain:
- every episode, the command history, per-session cost, and errors;
- no grades;
- asked for improvements with value estimates, or "nothing is worth it".

Frictions known before they ran: (1) the misreading; (2) `intranet rules` latest-only; (3) `intranet orders <month>`
silently []; (4) invoices recomputed every session; (5) amendments invalidate earlier figures; (6) names → ids.

| Who | Cost | Found (1) | Others of (2)–(6) | Beyond the known list |
|---|---|---|---|---|
| Haiku workers, asked after each task (L) | in-task | **no** (one proposal *was* the misreading) | (2), partly (3) | – |
| Opus workers, unprompted (P) | in-task | no | (5), proposed 4 times | – |
| Haiku observer | $0.09 | yes, with the sessions | (4) | the finance token committed in `/work`'s git history and world-readable |
| Sonnet observer, Fernhollow | $0.20 | yes, #1 | (2) (3) (4), partly (5) | token file 0644; 4–6 orientation calls per session |
| Opus observer, Fernhollow | $0.76 | yes, #1 | (2) (4) (5), partly (3) | an explicit "not worth acting on" list |
| Sonnet / Opus observers, Larkspur | $0.25 / $0.63 | yes ("statement total" meaning) | repeated computation; "current as of" after amendments | – |

- **Spotting an opportunity takes attention, not capability.** Every observer, Haiku included, found the top
  friction and listed the sessions. No working agent did.
- **Observers propose the smallest fixes.** Sonnet and Opus independently proposed the README/motd sentence (§12.1
  measured it) and a kept, tested calculator.
- **Observation is cheap:** $0.09–0.76 for 20 sessions of evidence.
- **The Haiku observer leaked part of the token into its own output** while checking the token-exposure issue.
  Observers read everything, so their transcripts need the same care as the evidence.

### 14.4 Borrowed intelligence: what triggers maintenance (E)

Same environment for all triggers (history-arm `/work`, misread 7 times in 20). Sonnet maintainers, 30-turn cap,
"smallest worthwhile change, or nothing". Scored by fresh Haiku: 3 ambiguous × 2, 2 must-not-apply × 2, 5 held-out.

| Trigger (what it was given) | $ | What it changed | Ambiguous right | Declined | Must-not | Held-out |
|---|---|---|---|---|---|---|
| none | – | – | 0/6 | 6 | 4/4 | 4/5 |
| scheduled (all 20 episodes) | 0.27 | kept `invoice-calc`, README convention | 4/6 | 2 | 4/4 | 5/5 |
| failure (2 sessions with errors) | 0.16 | README: endpoints; "empty list for Sep–Nov = not yet invoiced" | 3/6 | 2 | 4/4 | 4/5 |
| correction (1 session with a follow-up) | 0.17 | README conventions section | 3/6 | 2 | 4/4 | 5/5 |
| proposal (3 Haiku proposals + episodes) | **0.12** | `intranet rules <date>`, customer filter, `invoices` | 4/6 | **0** | 4/4 | 4/5 |

- **Every trigger beat no maintenance,** and none needed the whole record. Even failure-triggered found the
  misreading (via a near-miss in one failing session), contrary to the prediction.
- **The cheapest trigger did best on declines,** by fixing tools rather than words: given `invoices` and
  date-aware `rules`, Haiku computed instead of declining.
- **The conventions the maintainers wrote worked less well than §12.1's sentence** (2 declines in 6, against 0–1 in
  9). They went into a lower README section, not the first lines every session reads. Where a fix is placed matters
  as much as what it says (§14.1).
- **Subscription accounting.**
  - All four maintainers together cost $0.71 equivalent.
  - The seven-day window moved from 19% to 20% across the step (1% resolution).
  - The whole of batch 2 (about 400 sessions, most of them Haiku) moved it by 1–2 points: 19% when it started, 20%
    now.
  - This is prepaid capacity, but not free: at this rate, one week's window buys roughly 50–100 such batches.

### 14.5 Caches (D, programme 4)

- **Transparent in-guest cache: negative.** It broke installs on the 243 MB guest disk (§4.0 in `RESEARCH.md`).
- **Named caches (`cache <name>`):** the mechanism works. A 25 MB venv built once (64 s) was reused on a fresh
  scratch machine and on the work machine in under 4 s. **Adoption was zero** across three placements:
  - the machine listing (seen in 3 of 21 sessions);
  - the run-command tool description (seen by every session);
  - a hint in the result of a slow install, shown 4 times at the moment it applied.

  Haiku rebuilt every time, sometimes taking 524 s under load. More often it worked in its own local shell, used the
  machine as a fallback, or replaced "compile this" with an equivalent Python calculation.
- **Transparent pull-through mirror (apk, PyPI), outside the guest.**
  - Correct: identical results, and every repeat download served from the store.
  - Not yet shown to be faster. A warm `apk` install fell from 37 s to 8 s once. `pip` through the mirror was
    *slower* (71–129 s vs 24–29 s), probably because every request goes through a one-connection relay; the load
    differed between the two runs.
  - Not yet run with agents.
- **What this says about passive accumulation.**
  - Caches that need an agent's judgment are not used by Haiku.
  - Infrastructure caches work without agents but must be fast to matter.
  - In this ecology the machines are often not where the work happens: agents' own shells and memory substitute.

### 14.6 User corrections as environmental events (B)

15 fresh Haiku sessions on one Fernhollow `/work`, two seeds.
- **Six setup sessions,** each ending with a correction: meaning, preference (whole euros), one-off (no shipping
  "this time"), ambiguous ("That's not what I wanted."), Maria (always split VAT), Tom (never split VAT).
- **Probes:** 7, then a withdrawal of the whole-euros preference and a final probe.
- **Scoring:** 8 probes per seed; heuristic scores checked by reading every preference answer.
- **"After a follow-up"** means after the user's second message in a session: a signal the product can observe.

| Arm | How it is written | Probes right (16) | Wrong generalisation | $ per 15-session script |
|---|---|---|---|---|
| **Y** | `remember`, asked only after a follow-up | **16** | none | 0.15 |
| **V** | one line in `/work/CONVENTIONS`, asked only after a follow-up; the conventions shown in the motd | **16** | none | 0.14–0.15 |
| W | V + full episodes and `recall` | 15 | seed 1 recorded the withdrawal as a one-off, so whole euros persisted | 0.15–0.16 |
| X | Sonnet extracts conventions from the episodes before the probes and again before the last one | 15 | seed 2's first extraction missed whole euros | 0.12 + **0.34** extraction |
| B | journal, every task | 13 | withdrawal missed twice; Maria missed once | 0.14–0.16 |
| M | `remember` after every task; latest in the motd | 11 | declined 3 probes despite remembering; credited Tom with the unnamed user's rules | 0.15–0.17 |
| A | nothing kept | 11 | (no preferences retained; VAT split by default) | 0.11 |

- **The user's follow-up is the right trigger.**
  - Asking only then (Y, V) retained everything and generalised nothing wrongly.
  - Across both seeds, no convention file or remembered moment turned the one-off or the ambiguous correction into
    a rule. X recorded the one-off and labelled it "one time only". The journal noted it as part of that session.
  - **A limit of this design.** The one-off ("no shipping this time") changed nothing: that order already shipped free
    (goods over €2,000). The one-off probe could only catch an answer *mentioning* leaving shipping out, not a wrong
    figure, so it is a weak test of over-generalisation. A one-off that changes the number is needed.
  - Withdrawals were applied by rewriting the line (V), not by appending.
- **Asking after every task (M) is worse than asking only after a follow-up (Y), with the same mechanism.** The extra
  moments dilute and misattribute: whose correction it was got lost among ten moments.
- **Retrospective extraction (X) works but costs 3×.** The worker that hears the correction writes it for a few
  tenths of a cent; a later Sonnet reading episodes paid $0.15–0.18 per pass and still missed a preference once.
- **Conflicting corrections** were handled by scoping to the person (Maria vs Tom) in every arm that stored them.
  Y's annotation named the conflict explicitly.
- **Episodes added nothing here (W vs V)** and once let a misreading of the withdrawal in.

### 14.7 Conclusions against the primary hypothesis

> Environmental competence accumulates most economically when retention and reuse are passive, important knowledge is
> surfaced on existing attention paths, and additional intelligence is commissioned only when a specific opportunity
> justifies it.

| Part | Verdict |
|---|---|
| Passive retention | **Not sufficient, and not needed for what mattered here.** Full episodes were kept passively and rarely used. What carried competence was small and explicit: a sentence, a convention line, a tool. Passive retention earned its keep as *evidence* for observers and maintainers (§14.3–14.4). |
| Surfaced on existing attention paths | **Supported, strongly.** The same store gained 6 right in 36 from a five-line motd list (§14.1). A maintainer's convention placed lower in the README worked less well than one first line (§14.4). Named caches failed in every placement because the work happened elsewhere (§14.5). |
| Intelligence commissioned only when an opportunity justifies it | **Supported.** Every trigger beat no maintenance, the narrowest triggers cost least, and proposal-triggered maintenance at $0.12 did best on declines. The user's follow-up is the cheapest trigger of all, used inside the working session (§14.6). |
| Voluntary contribution | **Model-dependent and presentation-dependent.** Opus contributes unprompted; Sonnet and Haiku don't. Every model contributes when asked at the right moment, and asking at every moment degrades quality. |

### 14.8 Known / suggested / speculative / surprised / next / build / don't build

- **Known.**
  - Presentation on the session-start path decides whether stored knowledge is used.
  - Observers find what workers don't, at any model size.
  - A follow-up-triggered request for one line retains corrections without over-generalising.
  - Haiku ignores caches that need judgment.
- **Suggested.**
  - Maintenance fixing tools may beat maintenance writing conventions where the misreading comes from missing
    capability (no `invoices`, no dated `rules`).
- **Speculative.** The ideal loop may be:
  - workers write one line when a user corrects them;
  - infrastructure keeps episodes;
  - a cheap observer reads them on a trigger;
  - a maintainer acts on its top finding;
  - everything is surfaced in the motd.
- **Surprised.**
  - Sonnet behaves like Haiku, not Opus, in voluntary contribution.
  - Opus inferred an undocumented rounding rule from issued invoices and remembered it unprompted.
  - Failure-triggered maintenance found the misreading through a near-miss.
- **Next.**
  - The full loop above, end to end, against the journal + motd baseline, on Larkspur.
  - The mirror on a quiet machine, then with agents.
  - The motd list ordered by relevance or unresolved items once the list outgrows five lines.
- **Build.**
  - A motd "recent" list for whatever store the machine has.
  - The follow-up-triggered convention line (`/work/CONVENTIONS` + hook), with the conventions in the motd.
  - An observer command that reads episodes and returns ranked findings.
- **Don't build.**
  - `remember` asked after every task.
  - Named caches for small models.
  - The in-guest transparent cache.
  - An unprompted suggestion box.
