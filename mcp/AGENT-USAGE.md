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
