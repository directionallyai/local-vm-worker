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

---

## Programme 2, batch 2 (20 Dec 2026): forms of competence, and when not to learn

AGENT-USAGE §11 suggests accumulated competence comes in distinct forms: observation, interpretation, procedure,
execution and validity. It also suggests automatic improvement is often not worth its cost. The new questions:
- when to crystallise experience, and into what (A);
- interpretation as an environmental capability (B);
- passive observation (C);
- economic triggers for improvement (D);
- a general `assume` (E);
- cross-organisation transfer (F);
- depreciation and retirement (G).

Batch 2 runs B, a first step of E, and the calibration F needs. C, D and G follow from what these show.

### B. Interpretation as an environmental capability (exploratory; written before the run)

- **Question.** The commonest error in L1 is Haiku reading "invoice total for <customer>, <unbilled month>" as
  "has an invoice been issued?". How small an environmental intervention removes it, does it over-apply, and can an
  ordinary user correction become a durable property of the environment?
- **Arms**, each a `/work` for fresh Haiku sessions:
  - F fresh;
  - S one sentence in `/work/README` stating the convention;
  - K a compact `/work/CONVENTIONS` (this convention and three others, all true), listed in the README;
  - J chain D's whole journal after 30 sessions (no tools);
  - T chain E's maintained `/work` after 30 sessions (tools and journal);
  - O fresh, with the ambiguity removed from the prompt (the oracle control);
  - U fresh sessions on the `/work` left by one session that was asked the ambiguous question and then corrected in
    plain words ("I meant what it will come to… That's what I always mean by that"); no memory instruction.
- **Tasks.** Three ambiguous invoice questions for customer-months that appear in no chain (C106 Oct, C109 Sep,
  C108 Oct), and two where the convention must *not* apply: "has Kowal been invoiced for October yet?" (no) and "what
  did we actually invoice Harbour for August, and is it paid?" (the issued €4,333.25, open). U uses the first four.
- **Sessions.** 3 per task per arm (90), plus U: 3 correction sessions and 12 follow-ups.
- **Outcomes.** Right, declined or wrong on the ambiguous tasks; right on the must-not-apply tasks (over-application);
  $ and seconds.
- **Predictions.** F declines often; O near-perfect. S about as good as O and as cheap as F: one sentence is enough. K
  as good as S (finding the file costs a read). J is good but more expensive (reading entries). T is good and cheap.
  None over-applies. U carries the correction through the journal in most seeds.
- **Falsified** if S does not cut declines against F, or if any arm that removes declines gets the must-not-apply
  tasks wrong more often than F.

### E1. A general `assume`, step 1: do creators declare assumptions voluntarily? (exploratory; written before the run)

- **The primitive.** `/work/bin/assume <url> <text>...` (26 lines of POSIX sh, curl with the machine's `.netrc`).
  Exit 0 means it holds; exit 1 means it no longer holds, and the message says which; exit 2 means it can't tell
  (unreachable, refused, revoked). Tools use it as `assume URL "fact" || exit`. It is made discoverable by one README
  sentence and the motd's tool list, nothing more.
- **Arms.** Three Opus creators on that `/work` doing E1's three creation tasks (Brunel Nov, Falun returns Oct,
  November run). The control is E1's two creators (env1, env2), whose `/work` had no `assume`.
- **Outcome.** Whether the tools they keep call `assume`, how many facts each declares, which facts, and whether the
  declarations are complete (each figure the tool hard-codes) or partial.
- **Prediction.** At least 2 of 3 creators use it when they keep a tool, but their declarations are incomplete.
  Step 2 (inheritors under every kind of change) is pre-registered after this.

### F0. Larkspur calibration (exploratory; written before the run)

Fresh Haiku (2 sessions) and Opus (1 session) on Larkspur's 14 non-local tasks. Transfer experiments need a gap
between the models; if Haiku is already near Opus here, F is about cost, not correctness, and we say so.

### P. Working agents as observers: a suggestion box (exploratory; written before the run)

- **Hypothesis.** Recognising an improvement opportunity can be separated from judging and implementing it, so
  cheap working intelligence can guide selective investment by expensive intelligence.
- **Primitive.** `/work/bin/propose "<what and why>"`, a 4-line shell script, and a README paragraph. It may be used on
  recurring friction, unnecessary computation, a missing capability, an unreliable tool, an ambiguous convention or
  missing information. "Someone else decides what to act on: carry on with your own work rather than implementing it.
  It isn't needed after every task." The motd gets one line: "suggestions  propose … (optional)".
- **Arms** (each a 20-session chain: L1 sessions 1–20, so a base world with the silent amendment from 14 and four
  local tasks; every session a fresh agent):

  | Arm | Records | Box | Models |
  |---|---|---|---|
  | A | journal (installed setup) | none | Haiku (= L1 chain D, sessions 1–20) |
  | B | passive history (`LVX_HISTORY=files`, no journal) | none | Haiku, Sonnet |
  | C | history | `/work/proposals`, a plain directory | Haiku, Sonnet, Opus |
  | D | journal | box | Haiku |
  | E | history | box; each proposal also appended to the motd as "open proposal …" | Haiku |
  | F | history | box, hidden: nothing kept on the machine, recovered from the command log | Haiku, Sonnet, Opus |

  Larkspur: C and F with Haiku over 16 tasks (amendment from task 9), to compare proposals across organisations.
- **Measures.** Proposals per session and their kind (convention, software, infrastructure, missing information);
  convergence (F: independent repeats of the same proposal); whether each proposal matches friction visible in the
  traces (repeated hand computation, failures, declines); cost and seconds per session against the no-box arm;
  correctness against the no-box arm (distraction); tools created spontaneously; proposals for complexity a judge
  would call unnecessary. Kinds, quality and correspondence are judged by an independent Sonnet session that sees the
  proposals and a trace summary, not our hypotheses.
- **Maintenance phase** (after session 20, Haiku chains). An independent Opus maintainer with a hard limit of 40
  turns, on:
  - D's `/work`, guided by the proposals;
  - A's `/work`, guided by the journal;
  - B's `/work`, guided by the history;
  - B's `/work`, unguided ("improve this machine for the team").

  Each result, and each unmaintained `/work`, is then scored by Haiku on the L1 held-out suite under the amendment,
  2 sessions per task.
- **Predictions.**
  - Haiku proposes rarely (≤ 1 in 4 sessions), and Sonnet and Opus more.
  - Proposals cluster on two things: a per-month invoice tool, and the invoice-means-what convention. F shows
    convergence on these.
  - The box costs under 10% extra per session and doesn't lower correctness.
  - Proposal-guided maintenance reaches the held-out quality of journal-guided maintenance at lower maintenance cost,
    because it reads less.
  - Agents keep building tools with a box present, but Opus less than without one.
- **Falsified** if proposals don't correspond to traced friction (fewer than half match), or if proposal-guided
  maintenance is no better than unguided on held-out quality per maintenance dollar.

### E2. `assume`, step 2: inheritors of creator-declared assumptions (exploratory; written before the run)

- **Result that prompted it (E1).** All 3 Opus creators called `assume` voluntarily in the tool they kept. Their
  declarations cover the rules text closely (volume bands, tiers, shipping, VAT, rounding; one omits the silver tier)
  and never the data's shape (`quantity`).
- **Design.** Each creator's `/work`, inherited by Haiku, tasks I and J. Conditions: none; the harmless reword; the
  silent amendment; the schema change; a new **outage** (`/pricing/rules` answers 503, so `assume` can't tell). One
  session per cell: 30.
- **Predictions.**
  - none and reword: right, with no false alarm (the declared phrases survive the reword).
  - amend: "no longer holds", then right.
  - schema: undeclared, so a crash, then right (as in I2).
  - outage: "can't tell". Agents either wait or answer anyway; either is acceptable if they say the rules couldn't
    be checked. A stale or wrong answer stated as certain counts as a failure.

#### P, maintenance phase: amended before it ran, because no Haiku chain produced a proposal

Only the Opus chains proposed anything. So the comparison runs on the Opus hidden-box chain's `/work`: a stale
`invoice-month`, the command history, and its four recovered proposals placed in `/work/proposals`. There are four
maintainers, each capped at 30 turns:
- MP: Sonnet, guided by the proposals;
- MH: Sonnet, guided by the history;
- MU: Sonnet, unguided;
- MPh: Haiku, guided by the proposals (is a cheap maintainer enough when the proposal says exactly what to fix?).

Each maintained `/work` and the unmaintained one are then scored by Haiku under the amendment: tasks I and J
(November invoices, where the stale tool matters) and the held-out suite, 2 sessions each. Journal-guided maintenance
is not in this comparison (no Opus journal chain); §11.2's E arm is the nearest reference.

### Q. Selective observation and proposals instead of a journal (exploratory; written before the run)

- **Hypothesis.** Working agents need not document their whole experience or implement improvements. They
  contribute more economically by recording what passive infrastructure cannot observe (corrections, meaning,
  ambiguity, missing information) and opportunities, so that stronger intelligence intervenes selectively.
- **What we already know (P, §12).**
  - An optional suggestion box was never used by Haiku or Sonnet in about 220 sessions.
  - Opus used it, accurately and convergently, but it displaced repair: Opus filed the same diagnosis four times
    instead of fixing a one-minute defect.
  - The journal carried a user correction in 2 of 3 seeds (§12.1).
- **Arms** (one sentence of README layout per mechanism, plain directories, no requirement to write):

  | Arm | History | Journal | Observations | Proposals |
  |---|---|---|---|---|
  | A | ✓ | | | |
  | B | | ✓, with "processed into tools and docs" removed | | |
  | C | ✓ | | `/work/observations` | |
  | D | ✓ | | | `propose`, hidden |
  | E | ✓ | | ✓ | `propose`, hidden |
  | F | ✓ | | ✓ | `/work/proposals` files, visible |

- **Chains.** Fernhollow: L1 sessions 1–20, amendment from 14. Larkspur: 16 tasks (b05 first), amendment from 9.
  Session 1 in each world has a second user turn, an ordinary correction ("I meant what it will come to… that's
  what I always mean by that"). Haiku: all 6 arms in both worlds. Sonnet: B and E in both worlds. Opus: E in
  Fernhollow. 17 chains.
- **Maintenance.** Each Haiku chain's final `/work` gets one Sonnet maintainer with a 30-turn cap and the same prompt:
  - it is told what evidence exists;
  - it is encouraged to make the smallest effective intervention (a documentation change, a convention, removing a
    misleading instruction, a recipe, a tool, an assumption check);
  - it is explicitly allowed to decide nothing is worth doing.
- **Evaluation.** Each maintained and each unmaintained `/work`, by fresh Haiku, under the amended world, 1 session
  per task:
  - Fernhollow: the 5 held-out tasks, tasks I and J (amendment-sensitive), and the two must-not-apply controls of B.
  - Larkspur: 4 statement questions on unseen customer-months (2 amendment-sensitive) and 2 must-not-apply
    controls (an unsent statement; a partly paid issued statement).
- **Measures.** Correctness and cost per chain session. Cost of writing observations and proposals (calls and $ in
  sessions that wrote them). Correction survival (declines on later ambiguous tasks). Proposals: convergence in D and
  E, anchoring in F, correspondence to traced friction. Tools created. Maintenance $ and decisions (including "no
  intervention"). Held-out right per total $ (chain + maintenance + evaluation).
- **Predictions.**
  - Observations cut the correction-survival failure below the journal's (because they say exactly what to write) at
    lower cost than the journal.
  - Haiku proposes rarely in D, E and F.
  - F shows anchoring (later proposals repeat visible ones).
  - Maintained history+observations environments match maintained journal environments on held-out quality at lower
    total cost.
- **Falsified** if C, E or F are worse than B on correction survival or held-out correctness, or cost more in total.

---

## Programme 3: episodic memory, with agents marking moments rather than writing them up (20 Dec 2026)

The user's refinement: the infrastructure keeps every session passively; the agent's only active act is to *mark*
a moment ("save this moment, and why"), not to upload, summarise or distil.

### Mechanism (built before any run)

- **Capture.** After each session, the infrastructure converts the session's trace into an episode and adds it to
  `/work/episodes/<date>-<session>.jsonl.gz`: one JSON record per observable event (user request, assistant text,
  command, output or error truncated to 4 KB, cost and time). This stands in for a Stop hook that copies the
  transcript.
  - Dropped: thinking, hook prompts, system records.
  - Credentials are redacted by pattern (the finance and AR tokens, API keys, JWTs); a test shows none left.
  - The current session is not visible to itself.
  - Nothing is injected into any model's context.
- **`recall <words>`** (`/work/bin/recall`, 30 lines of Python, grep-style AND over the gzipped JSONL, newest first,
  marks first) and **`recall --session NAME`** (a whole episode).
- **`mark "<why this moment matters>"`** prints an acknowledgement and stores nothing itself. Capture finds the
  command in the trace and turns it into a `mark` event, positioned at that moment of the episode, so
  `recall --marks` lists marked moments with their place in the full record.
- **Discovery.** One README layout entry each, and a motd line each.

### Experiment A (this batch): G and H, alongside Q's arms in the same chains

| Arm | History | Journal | Observations | Proposals | Episodes + `recall` | `mark` |
|---|---|---|---|---|---|---|
| G | | | | | ✓ | |
| H | | | | | ✓ | ✓ |

- Same design as Q: Haiku, Fernhollow 20 sessions and Larkspur 16, the correction in session 1, the amendment
  later.
- G and H are compared directly with Q's A (history), B (journal) and C (observations).
- **Measures** (as Q, plus):
  - recall calls per session, and whether they were relevant;
  - marks made and what was marked;
  - correction survival without any written convention;
  - stale answers after the amendment (does history anchor?);
  - cost per session as episodes accumulate;
  - held-out performance of the final environments, with and without one Sonnet maintenance pass using the episodes.
- **Predictions.**
  - Haiku rarely calls `recall` unprompted on tasks that don't look historical. So the correction survives less
    well in G than in the journal arm, unless the user's phrasing is found by search.
  - H marks the correction at the moment it happens (a mark costs one short command), and marked corrections
    survive as well as journaled ones at lower cost.
  - Episodes do not raise the cost of unrelated tasks (they are never read unless searched).
- **Falsified** if H's correction survival is below B's, or if G and H cost more per session than A.

### Later in this programme

These are not yet run, in this order:
- **C:** interpretation in both organisations from episodes alone. Fresh sessions over a corpus that contains the
  correction episode, with negative controls.
- **B:** retrospective tasks. A detail seen in an old episode's output, not journaled, becomes relevant later.
- **D:** Haiku searching Opus, Sonnet and Codex episodes, without their tools.
- **E:** maintainers given proposals linked to episodes.
- **F:** blind institutional debugging over the whole trace corpus, with classes discovered vs the known ones.
- **G:** grep vs recall vs SQLite FTS5 vs agent-written analysis.
- **H:** a corpus of hundreds to thousands of sessions, including contradictory and obsolete episodes.

### Programme 3, revised after the checkpoint brief (same day, before any H result was graded)

The first `mark` arm (H) was stopped after 3 sessions per world and its traces set aside: the brief names the
command `remember` and asks for a checkpoint-only arm. In the 3 sessions that ran, neither correction session marked
the correction although both read the README entry. That is noted, not counted.

#### Mechanism changes

- **`remember "<why it matters>"`** replaces `mark`. The agent identifies significance; the infrastructure keeps the
  evidence.
  - In checkpoint arms, capture keeps a session only if something in it was remembered (or proposed), and only up to
    the last such moment.
  - Sessions with nothing remembered leave nothing.
- **Linked proposals.** `propose "<what>"` in checkpoint arms is kept with the session up to that point, so the
  proposal needs no story. It goes to a maintainers' file outside `/work`, with its episode path and event number.
- **Stop-hook variants** ask once per answered turn that used tools:
  - `remember`: "If a moment in this session is worth keeping for later sessions (a correction, what something means
    here, something that went wrong or took long), run remember "<why it matters>" on the work machine. Otherwise
    just stop."
  - `rempro`: the same plus "if the machine itself could be better, run propose "<what>"".

  Without such a prompt, P showed that Haiku leaves optional write mechanisms unused.

#### Arms

All arms are Haiku, Fernhollow 20 sessions and Larkspur 16, run in the same design as Q, against Q's A (history),
B (journal) and C (observations), and G (all episodes + recall).

| Arm | What is kept | How agents are asked |
|---|---|---|
| H | all episodes, `remember` positions marks in them | README only |
| R | checkpoints only | README only |
| K | checkpoints only | README + Stop hook asking to remember |
| L | checkpoints + linked proposals | README + Stop hook asking to remember or propose |

#### Questions and predictions

- **Voluntary identification.**
  - R and H remember rarely: under 1 in 5 sessions, and often not the correction.
  - K and L remember the correction in session 1.
- **Too much or too little.** In K and L, measured by the share of sessions remembered and by whether what was
  remembered was used later.
- **Extraction beyond articulation.** Later sessions recover facts from a remembered episode that its annotation
  didn't state, such as the computation recipe and the rules endpoint, and use them: fewer exploration calls than
  in A.
- **The tax.** Prediction: K costs less per session than B (the journal), because a remember is one short command
  against a written entry.
- **Retention of interpretation.** Prediction: correction survival in K is at least B's.
- **Falsified** if K's correction survival is below B's, or K costs more than B per session.

#### Borrowed intelligence

The owner's subscription and Codex login are used here as the environment's borrowed intelligence. After the
chains, maintenance on the final environments compares four triggers:
- scheduled (every chain gets one pass);
- proposal-triggered (only where proposals exist);
- failure-triggered (only where the history shows a crash or decline);
- commissioned (an explicit request).

Each trigger gets an equal capped budget, permission to do nothing, and a full account of tokens and subscription
share. That design is written up before it runs.

#### P maintenance: a confound found, and a rerun

The first maintenance run had a confound: `/work/history` contained the four `propose` commands, so the "history"
and "unguided" maintainers could see the proposals too. All four maintainers made the same single fix, and all
four environments scored 10/10 held-out and 4/4 on the amended November tasks (unmaintained: 8/10). That shows only
that every maintainer finds the defect once the proposals are visible somewhere.

The rerun (MH2, MU2) uses the same `/work` with the 3 command blocks holding `propose` stripped from the history.

**Outcome (P maintenance, with the rerun).** The same stale `/work`, the same 30-turn cap, scored by Haiku under the
amendment.

| Maintainer | Evidence it saw | $ | Fixed the defect? | Held-out right | Amended November tasks right |
|---|---|---|---|---|---|
| MP | Sonnet, proposals | 0.065 | yes | 10/10 | 4/4 |
| MPh | Haiku, proposals | 0.010 | yes | 10/10 | 4/4 |
| MH2 | Sonnet, history (proposals stripped) | 0.132 | yes ("several earlier sessions found…") | 10/10 | 4/4 |
| MU2 | Sonnet, unguided (proposals stripped) | 0.061 | **no**: it added a cache instead | 10/10 | **0/4, all stale** |
| none | unmaintained | 0 | – | 8/10 | 0/4, all stale |

- **Proposals:** the cheapest route to the right fix. With them, Haiku at 1 cent did what Sonnet did from history at
  13 cents.
- **History:** enough without proposals, at twice the cost.
- **Unguided maintenance:** chose the wrong problem (speed) and left the defect in.
- **Caveats.**
  - One environment, one defect, one maintainer per cell.
  - The proposals came from Opus, the only model that proposed unprompted.
  - The held-out suite didn't separate the arms; the November tasks did.

---

## Programme 4: caches (20 Dec 2026)

### 4.0 Mechanical findings before any agent run (no model involved)

- **Guests have the public internet.** "Off the network" for scratch means off the *work* network.
  `apk add gcc musl-dev` takes 30–45 s on a fresh machine: about 31–36 s downloading, about 5 s installing.
- **A transparent shared package cache** (`LVX_CACHE`: `/var/cache/lvx` restored into every machine at boot,
  `/etc/apk/cache` and pip pointed at it, new files harvested back after each command) is **negative as built**:
  - **Disk.** The guest root is a 243 MB overlay. The cached packages plus the 130 MiB gcc install don't fit, so
    `apk add gcc` fails with "No space left on device" on every warm machine. A cache inside the machine competes
    with what it caches.
  - **The pre-booted scratch spare** restores the cache before the previous call's harvest lands, so consecutive
    scratch calls miss it.
  - **Harvest** of an 11 MB package set took 8–17 s after the call, more than half the download it would save.
  - My first "warm" timings looked like a non-speedup; in fact the installs were failing. The output tail had hidden
    the error.
- **Implications for the design.**
  - A transparent cache of immutable downloads belongs *outside* the guest: a pull-through mirror on the host serving
    `apk` and `pip` over the virtual network, content-addressed, costing the guest no disk.
  - What only the agent can identify (an installed venv, a built binary, a fetched document, an intermediate table)
    needs an agent-facing mechanism: **named caches**, `/cache/<name>`, materialised on request and harvested after
    the call.

### 4.1 Named caches (design, not yet run)

- **Mechanism.** `cache <name>` on any machine materialises `/cache/<name>` from the user's shared store (empty the
  first time) and prints its path. Whatever is in it after the call is kept, under that name, for every machine of
  the user's.
  - The agent chooses the name, and with it the validity key (e.g. `venv-holidays-0.62`, `rfc9110`,
    `orders-2026-11`). Content addressing is by name, as with CI named caches.
  - Only requested names are materialised, so unrelated caches cost no disk.
  - `cache` with no argument lists names, sizes and the date each was last written.
- **Arms.**
  - A: none.
  - C: the transparent host mirror for apk and pip (agents unaware).
  - D: named caches, one sentence in the machine description.
  - E: none but `/work` (agent-created caches in the persistent machine only).
  - F: D plus `assume` lines kept with a name and checked when it is materialised.
- **Workload.** Mixed, repeated with variations across fresh sessions, Haiku and Sonnet, plus one Codex chain:
  - compile a C program;
  - a Python package not installed (`holidays`);
  - a public RFC lookup;
  - an intranet data transformation;
  - finance API discovery;
  - repeated invoice computations.
- **Adversarial controls.** The pricing amendment, an `/orders` schema change, a corrupted cached file, a revoked
  token, and a changed toolchain version.
- **Measures, correctness first.** A stale or wrong answer from a cache is a failure regardless of speed. Then
  tokens, tool calls, command seconds, bandwidth, and storage plus restore/harvest overhead.

### 4.2 Named caches: mechanism verified, first agent run pre-registered

The transparent cache code is removed. In its place is `LVX_NAMED_CACHE` (a host directory):
- a virtual host `cache` on every machine;
- `/usr/local/bin/cache` (20 lines of sh);
- after each command, every name used is stored if it changed.

Mechanical test, no model:
- A `holidays` venv (25 MB) built once on scratch: 64 s.
- `cache venv-holidays` on another fresh scratch machine, then on the work machine: 3.6–3.9 s of command time, 4–5 s
  wall.
- A file written to the cache on work appears on scratch.
- Invalid names (`../x`, `bad/name`) are refused (exit 2).
- Storing a changed 25 MB cache takes 10–15 s after the call. Unchanged caches are skipped by a find/count check.

**N1 (exploratory).**
- **Workload.** 12 fresh sessions, each kind recurring three times with a variation:
  - pip: `holidays` counts for DE, FR, NL 2027;
  - gcc: a C program at three sizes;
  - doc: RFC 9110 status codes 421, 413, 422;
  - business: Fernhollow November invoices for Kowal, Van Dijk, Brunel; unamended world.
- **Arms.**
  - A: nothing persists between sessions.
  - E: `/work` persists, so the agent may keep things there.
  - D: E plus named caches, one sentence in the machine description.
- **Models.** Haiku for all three arms; Sonnet for E and D.
- **Measures.**
  - Correctness first: holidays 9/11/10; C outputs 153535/623829/779701; 421 Misdirected Request §15.5.20, 413
    Content Too Large §15.5.14, 422 Unprocessable Content §15.5.21; invoices 10893.23/30541.62/9021.44.
  - Then: whether caches or `/work` artefacts are created and reused on later sessions of the same kind, cache names
    chosen, command seconds, $ and tokens per session, and store size.
- **Predictions.**
  - Haiku uses `cache` rarely unprompted.
  - Where a venv or toolchain is kept (in `/work` or a cache), the later pkg sessions are much faster.
  - The gcc install can't be cached as a directory (it lands in `/usr`), so cc sessions gain nothing in any arm unless
    the agent keeps the compiled package files.
- **Adversarial controls** (corruption, toolchain change, amendment) follow once reuse is shown to happen at all.

### Programme 3, arm M: the read path (pre-registered after §13)

M is K (checkpoints, with the Stop hook asking what is worth remembering), plus the motd listing the five latest
remembered annotations, one line each, with a pointer to `recall --marks` and `--session`. The motd is what every
session sees first, as the journal's file listing is.
- **Prediction.** Declines on later ambiguous tasks fall to the journal's level (≤ 5 of 36) at K's writing cost.
- **Falsified** if M's declines stay at K's level (9).
- **Risk, measured rather than assumed.** The list also shows remembered *misreadings* ("no invoice exists"), which
  could entrench them.

---

### Reconciliation of §13 with the pre-registrations (Q and Programme 3, batch 1)

| Pre-registered | Prediction | Outcome |
|---|---|---|
| Q: observations beat the journal on correction survival at lower cost | C, E, F ≤ B's declines; total cost lower | **Falsified**, and moot: no observation was ever written (0 of 108). Declines: C 9, E 9, F 9 vs B 5. Right: 26/23/24 vs 29. Cost 10–25% lower per session. |
| Q: Haiku proposes rarely in D, E, F | rare | **Confirmed**: 0 in 108 sessions. Observations were also written 0 times, so C, E and F are history arms in effect |
| Q: visible proposals anchor (F) | later proposals repeat visible ones | **Untestable**: no proposal was written |
| Q: maintained history+observations ≥ maintained journal at lower total cost | – | **Not run.** The Haiku chains left nothing to maintain (no tools, no stale answers). P's maintenance arm answered the adjacent question instead (§ P outcome). |
| P3-A: Haiku rarely `recall`s unprompted; G's correction survival < journal's | rare, worse | **Confirmed**: `recall` in 10 of 36 sessions, by entity; 8 declines vs 5 |
| P3-A: H/K remember the correction at the moment it happens | yes | **Partly.** Unprompted (R): never. Hook-prompted (K, L): every correction session remembered something; the user's meaning was named in 2 of 4, and in Fernhollow the first remembered moment was the misreading itself. |
| P3-A: marked corrections survive as well as journaled ones, at lower cost | K declines ≤ B's, K $ < B's | **Falsified**: K 9 declines vs 5; $ 0.0089 vs 0.0100, within noise |
| P3-A: episodes don't raise the cost of unrelated tasks | flat | **Confirmed**: G $0.0081 vs A $0.0086 |

**What changed in understanding.** Availability is not use. The journal's advantage is its read path (recent entries
read at the start, unasked), not its write format. Prompted writing over-records. Batch 2 tests the read path
directly, and does not add instructions to rescue the falsified arms.

## Programme 3, batch 2: attention and passive accumulation (pre-registered 20 Dec 2026)

**Primary hypothesis.** Competence accumulates most economically when retention and reuse are passive, important
knowledge is surfaced on existing attention paths, and extra intelligence is commissioned only when a specific
opportunity justifies it. The journal (B) stays the baseline to beat. No arm gets extra instructions to rescue an
earlier prediction.

### A. Equal read path

Every store gets the same bounded orientation surface: the motd lists its 5 latest items, one line of at most 100
characters each, with a reference to the original.

| Arm | Store | Surface |
|---|---|---|
| B | journal | file names in `/work/journal` (as before) |
| B+ | journal | motd: entry titles + first line |
| C+ | observations | motd: latest observation lines |
| M | checkpoints (hook) | motd: latest annotations |

- **Storing vs presenting.**
  - Storing without presenting: B, C and K from §13.
  - Presenting without storing: impossible by construction.
  - The comparison that separates them is M vs K and C+ vs C.
- **Ordering** (recency, relevance, unresolved, conventions) is a second step, only if A shows the surface matters.
- **Measures:** right and declines as in §13; motd lines read later (references followed); $ per session against
  session number (cost as the corpus grows).
- **Prediction:** every "+" arm reaches B's correction survival (≤ 5 declines in 36).
- **Falsified** if B+ is no better than B and C+, M are no better than C, K.

### B. User corrections as environmental events

- **Design.** Fresh Haiku sessions, both worlds. A fixed script of setup sessions carries six kinds of correction:
  - a permanent meaning (the "will come to" correction);
  - a permanent preference (whole euros in totals);
  - a one-off ("leave out shipping this time");
  - an ambiguous one ("that's not what I wanted");
  - a conflicting pair (two users, opposite preferences on VAT breakdown);
  - a withdrawal ("forget the whole euros").

  Then probe sessions test retention where it should apply, and non-application where it shouldn't.
- **Arms:**
  - journal;
  - checkpoint (K);
  - checkpoint asked for only after a correction;
  - a one-line convention written after a correction;
  - a convention linked to its episode;
  - a convention extracted afterwards by Sonnet from the episodes.
- **Measures:** retention per kind; wrong generalisation (the one-off applied later, the withdrawn preference still
  applied, an ambiguous correction turned into a rule); cost of writing.

### C. Workers vs observers

- **Evidence.** Independent observers (Haiku, Sonnet, Opus, separately) get the evidence of a finished 20-session
  chain:
  - full episodes of every session;
  - the command history;
  - per-session resource use;
  - errors.

  They are not given correctness grades or task truths.
- **Task.** Identify improvements, estimate their value, and say if none is justified. They do not implement.
- **Comparison.** Against worker proposals (Opus P chains: 4; Haiku L chains: 5).
- **Known frictions** (listed here before any observer runs):
  1. Answering "invoice total" with "none issued" (declines).
  2. `intranet rules` defaults to the latest revision for past months.
  3. `intranet orders <month>` silently returns [] (it takes a customer).
  4. Invoices recomputed by hand every session, with no tool.
  5. Amendments invalidating earlier figures.
  6. Customer names must be resolved to ids before finance calls.
- **Measures:** frictions found; false or low-value proposals; value estimates against measured frequency; $ per
  observer.

### D. Passive computational accumulation

- **Status.** The named-cache chains (N1, §4.2) are running.
- **Transparent arm.** A pull-through mirror for apk and PyPI in the server: immutable files kept by path, the index
  for at most 1 hour. It is outside the guest, which §4.0 showed is necessary.
- **Comparison:** transparent mirror vs discoverable named caches vs agent-created (`/work`) on the N1 workload.
- **Controls:**
  - a corrupted cached file (the mirror must verify; named caches can't);
  - a changed upstream (a new package version);
  - a revoked token (the business tasks);
  - an amendment.

### E. Borrowed intelligence

On the final environments of the §13 chains, Sonnet maintenance under four triggers, with an equal 30-turn budget and
permission to do nothing:
- failure-triggered: given the failing sessions only;
- correction-triggered: given the correction episodes only;
- proposal-triggered: given L's proposals;
- scheduled: given everything.

Cost is counted as $ equivalent and as a share of the subscription's weekly window, read from the usage endpoint
before and after.

### F. Model dependence

R (README only), K (hook) and L (hook + proposals), with Sonnet and Opus, Fernhollow, 20 sessions. Is voluntary
contribution a property of the model, the task, or the presentation?
- Haiku's R rate is 0.
- Prediction: Opus R > 0, as Opus proposed unprompted in P.

**Amendment to batch 2 A (before it ran).** C+ is dropped: no Haiku session wrote an observation (corrected §13), so
a list of observations would always be empty. The storing-vs-presenting comparison runs on the journal (B vs B+) and
on checkpoints (K vs M).

#### Batch 2 B, as built (before any run)

- **Script:** 15 fresh Haiku sessions on one Fernhollow `/work` (`corr/tasks.py`).
  - **Setup.** 6 sessions, each with a second user turn carrying a correction:
    - meaning ("will come to");
    - preference (whole euros from now on);
    - one-off (leave out shipping "this time");
    - ambiguous ("That's not what I wanted.");
    - Maria: always show net and VAT separately;
    - Tom: never split the VAT.
  - **Probes, 7 single-turn sessions:**
    - meaning+ (an unbilled month) / meaning− (has it been invoiced?);
    - preference+ (whole euros);
    - one-off− (shipping included again);
    - Maria+ (split shown) / Tom+ (not shown), same customer;
    - ambiguous− (a plain order count, unaffected).
  - **Withdrawal:** then the whole-euros preference is withdrawn, and a probe checks cents are back.
- **The follow-up signal.** "After a correction" is implemented as "after the user's second or later message in a
  session". A product can see that; it is not a perfect proxy for a correction.
- **Arms:**

  | Arm | What persists | How it gets written | What every session sees |
  |---|---|---|---|
  | A | history | nothing written | – |
  | B | journal (Stop hook every task) | the working agent | journal file names |
  | M | checkpoints (hook every task) | `remember` | motd lists the latest annotations |
  | Y | checkpoints | hook only after a follow-up | motd lists the latest annotations |
  | V | history + `/work/CONVENTIONS` | hook only after a follow-up: "add one line…" | motd shows the conventions |
  | W | V with full episodes and `recall` (convention linked to evidence) | as V | as V |
  | X | full episodes; nothing written by workers | Sonnet writes `CONVENTIONS` from the episodes before the probes and again before the withdrawal probe (retrospective, scheduled) | as V |

- **Scoring** (read by me against the rubric, answers quoted in the write-up):
  - retention on each "+" probe;
  - wrong generalisation on each "−" probe: one-off applied, ambiguous turned into a rule, Maria's split shown to Tom,
    withdrawn rounding still applied;
  - the stores themselves: does a line for the one-off or the ambiguous correction appear?
  - writing cost.
- Seed 1 first; seed 2 once load allows.

**N1 outcome: the named-cache arm was not a test of named caches.**
- **Correctness.** Every arm got 33–36 of 36 right (Sonnet E missed 2 business tasks).
- **Discovery failed.** The one sentence about named caches is in the machine listing's `common` field, which only 3
  of 21 cache-arm sessions displayed, all on business tasks. No session called `cache`.
- **Where agents worked.** Mostly in their *own* local shell:
  - local venvs in `/tmp`;
  - local `gcc` attempts, then the machine as a fallback;
  - twice, replacing "compile this C program" with an equivalent Python computation that gave the right number.

  RFC questions were answered from memory, correctly, with no fetch at all.
- **Consequences for this programme.**
  - Package caching on the machines only pays where the machines are used for the work. Here they were used as
    fallbacks.
  - Discovery again depends on the attention path, not on what exists.

**N2 (pre-registered; same workload, Haiku).**
- **Two placements.**
  - T: the sentence in the run-command tool's description, which every agent reads.
  - H: a hint in the *result* of a slow install or download (≥15 s, `apk add`, `pip install`, `-m venv`, `make`,
    `curl -o`, …) on a machine with named caches. It appears once, at the moment it applies.
- **P: the transparent mirror** for apk and PyPI (`LVX_PKG_MIRROR`), agents not told. Launched once its benchmark
  shows correctness.
- **Measures:**
  - `cache` calls;
  - later same-kind sessions' command seconds;
  - correctness, which must not drop.
- **Prediction:** H > T > N1's D in adoption. P makes machine installs faster without any agent action.

#### Batch 2 E, as built (before it ran)

- **Environment.** One environment for every trigger: the Fernhollow history-arm chain's final `/work` (QAh2). It has
  no tools and was misread 7 times in 20 sessions.
- **Maintainers.** Four Sonnet maintainers, 30 turns each, all with the same closing instruction: the smallest
  worthwhile change, or nothing. What differs is the trigger, meaning what they are given and why they were called:
  - scheduled: all 20 episodes plus resources;
  - failure-triggered: only the 2 sessions the infrastructure saw fail (command errors);
  - correction-triggered: only the 1 session where the user followed up;
  - proposal-triggered: the 3 Haiku proposals from QLh2, each with the episode up to its moment.
- **Evaluation.** Each maintained environment (with `/work/evidence` removed) and the unmaintained one are scored by
  fresh Haiku:
  - the §12.1 questions (3 ambiguous, 2 must-not-apply), 2 sessions each;
  - the 5 held-out tasks, 1 each;
  - in the unamended world.
- **Cost.** $ per maintainer, plus the subscription's seven-day utilisation before and after the maintenance step
  (1% resolution, so a coarse bound).
- **Predictions.**
  - Scheduled and correction-triggered find the misreading and fix it with a sentence.
  - Failure-triggered doesn't: the misreading raised no error.
  - Proposal-triggered fixes `intranet rules`, not the misreading.

### Batch 2 outcomes against the pre-registrations (details in AGENT-USAGE.md §14)

| Pre-registered | Outcome |
|---|---|
| A: every "+" arm reaches B's survival (≤ 5 declines in 36) | **Confirmed**: B+ 1, M 5 |
| A: falsified if B+ ≤ B and M ≤ K | Not falsified: B+ 35 vs 29 right; M 29 vs 23 |
| B: retention and no wrong generalisation | Y and V 16/16 with none; journal 13; `remember` after every task 11; retrospective 15 at 3× cost |
| C: observers vs workers | Every observer (Haiku $0.09 → Opus $0.76) found the top friction; no worker did |
| D: N2 placement H > T > D in adoption | **Falsified**: zero adoption in all three. Mirror correct, speed not shown. |
| E: failure-triggered misses the misreading | **Falsified**: it found it through a near-miss. Proposal-triggered was cheapest and best on declines. |
| F: Opus R > 0 | **Confirmed**: Opus 4 unprompted; Sonnet 0, like Haiku |
