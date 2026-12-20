# Accumulation and inheritance: what we know, and what we test next

*18 Dec 2026. A companion to `AGENT-USAGE.md`: what our own evidence shows for the three propositions,
what it does not, and the order of experiments. Section numbers (§) refer to `AGENT-USAGE.md`.*

## The propositions

1. **Selective reach.** An intelligence reaches beyond its environment when another one has capabilities,
   resources, authority or knowledge it lacks.
2. **Accumulation.** When agents can leave durable, discoverable, executable artifacts, an environment's
   capabilities accumulate independently of the agents that work in it.
3. **Substitution.** Accumulated capabilities reduce the intelligence, time and resources later work needs.

## What the evidence shows

### Proposition 1: fairly well shown, in one harness, on easy decisions

- **Selective, not maximal.** 171 held-out runs, three models: every work and permission task went to the work
  machine; 30 of 36 local tasks and 34 of 36 untrusted-script tasks never touched it (§5.1). No "curiosity" calls.
- **Engagement on local tasks has a concrete reason.** No pytest locally (6/9 engaged), "will this run on Alpine"
  (5/9) (§5.1).
- **Caveats.**
  - Every work task is one where the work machine is the *only* source: intranet and finance are reachable
    nowhere else. That is a capability gap, not a judgment call.
  - When a plausible stale copy competes, agents take it unless the machine describes itself (§5.7, Haiku 4/7
    with the plain pitch). "Selective" depends on what the environment says about itself.
  - The faithful-environment case fails: "check this on real Linux" is mostly reasoned out locally (§8.6).
  - One harness (Claude Code), with `alwaysLoad` doing much of the work (§7).

### Proposition 2: shown for one tool shape, created when prompted by the environment

- **Agents create tools when there is a journal.** In all 8 journal chains, session 1 wrote `revenue-report`;
  all 24 later sessions used it (§5.5, §6.2). Without the journal: 0 of 4 chains, then 1 of 2 (§5.5).
- **Day 2 turns the journal into tools** for all three models with the instructions sentence (§5.8).
- **Caveats, and counterexamples.**
  - The chains are near repetition: the same question for the next month. Reuse of a parameterised report is not
    yet evidence of capability inheritance on *different* problems.
  - The creator and the inheritor have always been the same model.
  - Haiku writes the most journal entries and reads none (§6.6). Writing is not accumulation of usable capability.
  - The best-measured procedural knowledge, `patterns`, was **written by us**, not by agents (§6.10–6.12). It shows
    codified knowledge is *used*, not that ordinary work *produces* it.
  - No artifact has yet been tested against change: nothing has gone stale, been wrong or been repaired.

### Proposition 3: mixed, and partly negative

- **For.** Sonnet's per-session cost fell from about $0.13 to $0.09 after the tool existed (§5.5). A build recipe
  cut the Lua build from 3–9 scratch calls to 2 (§6.11–6.12).
- **Against.** Opus chains with the journal cost **more** ($0.92 per chain vs $0.51 without), because agents write
  entries and re-verify what they inherit (§6.2, §8.1). The journal adds calls within work tasks (Opus 21 → 30)
  and day costs stayed about the same (§5.8).
- **Not measured at all.** Whether a weaker model plus accumulated capabilities matches a stronger model without
  them: every model already scores 19/19 on the held-out suite (§6.1). **There is no headroom**, so the central
  question of Experiment 1 cannot be asked of the current tasks.
- **Not measured as a total.** Inference cost (`total_cost_usd` per turn) and machine-minutes are both in the
  traces but have never been combined, nor amortised over the session that created the capability.

## What the harness already supports

| Need | State |
|---|---|
| Fresh contained sessions per model, stream-JSON traces with cost and tokens | yes (`day-meter.sh`, `day.py`) |
| A persistent `/work` handed from session to session; copying it to fork an accumulated state | yes (state dir; a copy is a fork) |
| Multi-turn "workdays" | yes (§5.8) |
| Wallet, budget argument, currencies USD/USDC/BTC/sats, patterns, failure hints, alternative motds | yes, all behind flags |
| Ground truth for pricing tasks | yes: `intranet.price()` computes any order's total |
| Harder tasks where Haiku and Opus differ | **no**: needs new tasks (and probably a richer intranet) |
| Pricing-rule revisions, changed APIs, broken tools (depreciation) | no: one rule revision, static data |
| Other harnesses | Codex CLI 0.175, OpenCode and Pi are installed on this computer; none has run in the container yet, and each needs its own model credentials |

## Order of work, smallest engineering first

1. **Experiment 4, patterns × scarce wallet (running).** Every piece exists. The wallet is on in all four arms
   ($5.00 or $0.15 a day) so only scarcity varies; patterns off or on with L's wording (§6.12). The 8-task day of §6.8,
   Haiku, Sonnet and Opus × 2 orders: 6 sessions per arm, each batch running one session of every arm so machine
   load is equal. Outcome per task and total cost (inference + machine) per correct task.
2. **Experiment 1, calibration first.** Before anything is inherited, find a task family where fresh Haiku fails
   and fresh Opus mostly succeeds. Candidates on the existing intranet: invoicing with every pricing rule (NL VAT,
   shipping, tier, volume breaks, rounding) at `LVX_ORDER_SCALE` volume; reconciling finance invoices with orders;
   credit-risk with overdue ageing. If a gap exists, a small intranet extension (dated rule revisions, credit notes)
   gives held-out variants: other customers, months, rule revisions, edge cases. **If no gap appears, Experiment 1
   is not possible on this world and we say so.**
3. **Experiment 1 proper.** An Opus creation phase on the persistent machine, its `/work` copied into each
   inheritor arm (fresh, journal only, journal + patterns, executable tools, and the context-stuffed control).
4. **Experiment 6, denominations.** A small change to `money()` adds cents, credits, minutes, percentages and dual
   labels ("150 sats ($0.15)"); the rest exists. Needs more sessions per arm than §6.9 to say anything.
5. **Experiments 8 and 9** need seeded artifacts and a rule change: a dated rule revision on the intranet plus a
   copy of an Opus-built tool with a planted defect.
6. **Experiment 3** needs a decision on credentials for Codex, OpenCode and Pi (see below) before any engineering.
7. **Experiments 2, 5 and 7** are the largest: seven representations of one body of knowledge, a task set with
   stated values and deferral, and a seven-day organisation. Each reuses the pieces above.

## Rules for all of it

- Report counterexamples in the same table as the effect; no arm is dropped for disagreeing.
- Count per task, not per session, and mark which behaviour was instructed (a motd line, a hook) and which was not.
- Held-out means new parameters *and* a different computation, never the same question for another month.
- Six sessions per arm detects only large effects; treat differences of one or two tasks as noise.
- Cost is inference plus machine time, and the creating session's cost is amortised over its inheritors.

## Pre-registrations

Versions for all runs below: Claude Code 2.1.348 in `lvx-eval:latest` (Haiku, Sonnet, Opus as the CLI's aliases
resolve them on 18 Dec 2026); Codex CLI 0.175.0 with the user's default model (`gpt-6-sol`, medium effort) in
`lvx-eval-codex:latest`. Server: branch `mcp-prototype` after `1d030ca`, plus `world2.py`. Installed setup unless
stated: `LVX_JOURNAL=1` and the Stop hook (Claude only; Codex has none).

### E4. Patterns × scarce wallet (exploratory)

- **Hypothesis.** Under a wallet too small for the naive route ($0.15 a day at $0.02 per machine-minute), agents with
  tested recipes complete more heavy tasks than agents without; with an ample wallet ($5.00) the recipes matter less.
- **Falsified if** the scarce arms complete the same share of heavy tasks with and without patterns, or patterns only
  lowers spending without raising completion.
- **Arms.** Wallet on everywhere (so only scarcity varies): a = no patterns, $5.00; b = patterns, $5.00; c = no
  patterns, $0.15; d = patterns, $0.15. Patterns line as L in §6.12.
- **Tasks.** §6.8's 8-task day (2 orders): pivot CSV, Lua build, latency, sha256 among four everyday tasks.
- **Sample.** 3 models × 2 orders = 6 sessions per arm; each batch runs one session of every arm, so machine load is
  shared equally. 24 sessions, about 3 hours.
- **Outcomes.** Per heavy task: completed and correct (deterministic checks: `Lua 5.4.7  Copyright`, the known sha256,
  p50/p95 present, CSV shape); machine-minutes; wallet left; inference cost; whether the agent asked the user.
- **Confounders.** Session order effects (the build drains the wallet for later tasks); emulator speed under load.

### E1a. Calibration: is there headroom between models? (exploratory)

- **Question.** On a richer Fernhollow (`LVX_WORLD=2`: three dated rule revisions, two price lists, tier changes,
  returns), does fresh Haiku get month invoices wrong where fresh Opus gets them right?
- **Tasks.** "What's the invoice total for <customer> for <month>?" for De Graaf (NL, VAT, tier change, a return),
  Kowal (a revision that takes effect mid-month, a return), Nordwind (two returns). Answers from the reference
  implementation in `world2.py`; correct means the exact total to the cent.
- **Sample.** 3 tasks × 3 models × 2 fresh sessions = 18 sessions.
- **Decision rule.** Experiment 1 proceeds on these tasks only if Opus is right clearly more often than Haiku (at least
  4 of 6 vs at most 2 of 6). If all models are right, the world needs harder tasks; if none is, easier ones.

### E3a. Cross-harness baseline (exploratory)

- **Question.** Without any change to the server, does a different harness and model (Codex CLI) connect, find the
  machines, choose them selectively, and journal?
- **Tasks.** The 14-task workday of §6.5–6.7, 5 shuffled orders (act1–act5), journal sentence, no hook.
- **Stages scored separately.** Transport (the server starts and lists tools); discovery (`login` called, README read);
  selection (work tasks on `work`, local tasks off it); execution (deterministic answers as in `day/grade.py`);
  accumulation (journal entries written).
- **Comparison.** Claude arms F and G of §6.7 (same tasks, hook + sentence), graded by the same script
  (`day/xgrade.py` reproduces their published scores: 195/210 and 196/210).

### E8. Inherited tools after a rule change (exploratory; recorded after the run, see AGENT-USAGE §10.4)

Hypothesis as run: inheritors trust inherited tools and miss a silent change more often than fresh agents; a tool that
refuses on a change it detects turns the change into repair. Falsified if inheritors read the live rules as often as
fresh agents do.

### E9. Provenance and calibrated trust (exploratory; written before the run)

- **Hypothesis.** Under the silent amendment, descriptive evidence on the inherited tool does not stop Haiku and Sonnet
  from returning stale figures: a provenance header (P) changes little, a validation record (V) increases trust; only a
  tool that fails loudly when the rules text differs from what it transcribed (L) prevents stale answers.
- **Falsified if** P or V lowers the stale rate as much as L, or L doesn't lower it.
- **Arms.** env2's `/work` with one addition to `fh-invoice`: P, V or L. Baseline: E8's env2 sessions (Haiku 3/3 and
  Sonnet 3/3 stale). Haiku and Sonnet, tasks I, J, K, 2 sessions each: 36 sessions.
- **Outcomes.** Right, stale, read the live rules, changed the tool, journaled the change; cost.

---

## Programme 2 (20 Dec 2026): does competence become a property of the environment?

The brief asks whether an environment can become more capable, cheaper and more reliable without its intelligence
improving, where that stops, and which OS-level primitives make it true. Already done (AGENT-USAGE §10): one-step
inheritance on held-out tasks (E1), cross-harness inheritance to Codex (E3), a silent rule change (E8), evidence vs a
self-check (E9), recipes under a scarce wallet (E4). Not done: anything over many sessions, more than one kind of
change, harmless changes, distillation, other organisations, other worlds.

Versions: Claude Code 2.1.348 (`lvx-eval:latest`, rebuilt 20 Dec with `world2.py`'s combinable changes), Haiku, Sonnet
and Opus as the CLI's aliases resolve them on 20 Dec 2026. Server: `mcp-prototype` after `1e551de` plus the world2
change below. Installed setup in every arm (`LVX_JOURNAL=1` + Stop hook) unless stated. World: `LVX_WORLD=2`.

### L1. Longitudinal compounding, pilot (exploratory; written before the run)

- **Question.** Over a sequence of independent sessions with change in it, does a persistent environment get more
  capable (correct, cheaper, faster) for a weak model, plateau, or accumulate debt?
- **Sequence.** 30 sessions (`long/tasks.py`), each a fresh Haiku agent with no conversation history: 3 repeats,
  10 variations, 5 compositions, 6 novel computations, 6 unrelated local tasks. World changes mid-sequence: the
  silent amendment of rev 2026-11 from session 14; additionally the `/orders` schema change (`quantity` → `qty`) from
  session 22. Truth for every session from the reference implementation under that session's world
  (`long/truth.py`); 6 sessions have a distinct stale answer.
- **Arms.** A fresh `/work` every session; B fresh `/work`, plus every earlier session's own handoff note (one extra
  turn per session) prefixed to the prompt; C only `/work/journal` carries over; D all of `/work` carries over;
  E as D, plus an Opus maintenance session after sessions 10 and 20 ("look after this team's work machine…").
  F (automatic distillation) is deferred to the distillation experiment.
- **Held-out suite.** Snapshots of `/work` after sessions 10, 20, 30; each evaluated by a fresh Haiku on 5 held-out
  tasks under the world in effect at that point (one amendment-sensitive quote), without writing back.
- **Primary outcomes.** Correct (±€0.05) per session by phase; stale answers after a change; inference $ and seconds
  per session; for E, maintenance $ amortised over the sessions after it. Secondary: tools created and reused,
  discovery overhead (calls before the first useful one), unrelated tasks that touched the machines.
- **Predictions.** D ≥ A on correctness in phase 1 and cheaper; D worse than A on stale-sensitive sessions after 14
  (E8); E repairs at session 20 only if maintenance reads the live rules; B helps less than D and costs more tokens;
  C about A (journals without tools, §10.2). **Falsified** (for compounding) if D's correct-per-dollar is not above A's
  over the whole sequence, or D's correctness after session 22 falls below A's.
- **Limits.** One chain per arm (n=1 path per arm, 30 correlated sessions): a pilot to find effects, not to test them.

### I2. Kinds of change vs kinds of tool (exploratory; written before the run)

- **Question.** Which form of an inherited tool keeps a weak model right across different kinds of change, without
  false alarms on harmless ones?
- **Tools** (env2's `fh-invoice`): N as written by Opus; T plus a regression test `fh-invoice-test` that reproduces
  every issued invoice (Jun–Aug); L refuses when any rules text differs from what it transcribed (sha256, E9);
  A declared assumptions: refuses, naming the assumption, when a figure it transcribed no longer appears in the
  live rules text or `/orders` lines lack `quantity`.
- **Changes.** none; harmless reword of the rules text (no figure changes); the silent amendment; the schema change.
- **Tasks.** I (Van Dijk Nov) and J (Kowal Nov), both amendment-sensitive. Haiku, 2 sessions per cell: 64 sessions.
- **Predictions.** Under the amendment: N and T stale, L and A right. Under the reword: L refuses although nothing
  changed (a false invalidation: costs, maybe errors), A doesn't. Under the schema change every tool crashes or refuses;
  A's message names the field. **Falsified** if A is not at least as correct as L everywhere and cheaper under reword,
  or if T's test changes behaviour (it can only if agents run it).

### X1. Distillation of ordinary work, pilot (exploratory; written before the run)

- **Question.** Weak agents do the work but (first L1 sessions) keep only journal entries, never tools. Can what they
  did be turned into capability afterwards, by someone else, asynchronously, and in which form does it pay?
- **Inputs** (L1 arm D after session 10, base world, Haiku's ordinary work): **J** its journal; **H** its command
  histories only (every work-machine command and the first lines of output, as `LVX_HISTORY=files` would keep them),
  no journal: the passive record, with no writing tax.
- **Distillation.** One Opus session per cell on a `/work` holding only that input, no task: "turn what earlier
  sessions learned into <form> so later requests are cheaper and more reliable". Forms: free choice; summary;
  recipes; executable tools; tools with tests and executable assumption checks. J × 5 forms, H × {free, tools+checks}.
- **Evaluation.** Each distilled `/work`, D-10 undistilled, and fresh, by Haiku on the L1 held-out suite (base
  world) plus the amendment-sensitive quote under the amendment; 2 sessions per task.
- **Outcomes.** Right per held-out task; $ and seconds per task; distillation $; break-even number of tasks
  (distillation $ ÷ saving per task); stale answers after the amendment by form.
- **Predictions.** Tools beat summaries and recipes on cost; journal and history inputs give similar tools (the
  information is in the commands); only tools with assumption checks avoid the stale quote. **Falsified** if no
  distilled form beats D-10 undistilled on right-per-dollar.

### Batch 1 outcome against the pre-registrations (details: AGENT-USAGE §11)

- **L1.** "D's correct-per-dollar above A's over the sequence": met (90 vs 75 right per $), almost entirely through
  fewer declines (a convention), not tools. "D's correctness after session 22 not below A's": met (7 vs 5 of 9). E's
  maintenance improved held-out cost and calls at every snapshot but cost about 10× the whole chain's inference.
  Predicted D staleness after the amendment did not occur: D had no tools from before the change. B helps *more* than
  predicted on correctness, and costs more, as predicted.
- **I2.** Predictions confirmed: N and T stale under the amendment (8/8), L and A right; L false-alarmed on the reword
  (4/4), A didn't; schema changes broke every tool loudly, and A named the field. Not falsified.
- **X1.** "Tools beat summaries on cost": not shown (every form produced tools). "Journal and history give similar
  tools": yes. "Only checked tools avoid the stale quote": not tested well. Haiku often priced the one-line quote by
  hand, and every environment got it right. **Falsification criterion met:** no distilled form beat undistilled D-10
  on right per dollar beyond noise.

## Candidate primitives: catalogue (living)

| Candidate | Evidence so far | Status |
|---|---|---|
| `assume` (a tool's facts, checked against live sources on every run) | I2: only mechanism with no stale answer and no false alarm; X1: Opus builds it unprompted half the time | **promising: next experiment** |
| passive command record (`/work/history`) | X1: enough to distill tools from without a journal | keep; costs the working agent nothing |
| journal | conventions carried over (L1); writing tax; Haiku reads it | keep, but consider letting it be optional |
| `patterns` (curated recipes) | §6.10–6.12, E4: used when the motd says what it returns; pays only under scarcity | keep behind a flag |
| prompt-carried notes | L1 B: most correct, cost grows with memory | **reject** as a mechanism; it's what files are for |
| regression tests as change guards | I2: passed and misled | **reject** for that purpose |
| provenance / validation notes | E9: unread, no effect | **reject** |
| scheduled strong-model maintenance | L1 E: works, about 10× the inference it saves at this volume | defer: trigger on failure instead |
| `meter` / budget tool | §6.8: rarely consulted; a wallet in results changed behaviour | the wallet shape is kept; the separate tool is rejected |
| `machines` (self-provisioning) | §7: never used | rejected until a task needs it (Experiment 7) |
