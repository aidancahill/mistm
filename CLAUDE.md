# CLAUDE.md

Read this before changing anything. It records what this project is, what has actually
been measured, and what has not. Where a claim is unproven it says so.

---

## What this project is

A scheduling problem — put meetings into rooms and time slots without double-booking
anyone — solved by many small programs instead of one.

The board is a dictionary of cells that every agent can read and write. It is divided into
regions (one time slot each). Each agent reads one region, proposes a single-cell change,
and the change is applied to a copy first and kept only if it lowers a score computed for
that region. Agents never send each other messages and no agent tells another what to do.
Whatever coordination happens comes from agents reacting to a board that other agents have
changed.

The purpose of the project is to find out whether that arrangement is a good idea, and to
be specific about which parts of it matter.

---

## What the evidence says

**The central claim is unproven.** `arena.py` compares this design against a single
coordinating agent on the same board, with the same proposer, the same acceptance rule and
the same budget, using one shared tick function so the two arms cannot drift apart. Across
boards from 8 to 600 cells, with and without agent failures, and whether the search starts
from an empty board or from a scrambled one it has to repair, the two finish about equally
often in about the same number of steps. The evidence says this design is not worse than
having a coordinator. It does not say it is better. Do not write that it is.

One qualification applies to everything below. Until 2026-09-09 every arena run started
from an empty board, and from an empty board the search never removes or overwrites a
single booking: the commit order never lets a mistake in, so nothing ever has to come out.
Every claim about memory, fading, maintainability and repair was first written from that
regime, where none of those things can happen. `--start-fill` puts the search in the other
regime. Where the two disagree, this file now says so.

**What has been shown to work, specifically:**

- **A shared note should be re-asserted by whoever can see it, not erased by whoever
  changes it.** Erasing requires knowing you were the last one to use something, which no
  local agent can know; re-asserting requires only reading your own region, which every
  agent already does. This is what makes the shared state small enough to be worth having,
  and it is now measured where it matters: from a scrambled board, presence notes that
  nobody re-asserts solve 20% of membership boards and 10% of pairwise ones, re-asserted
  notes solve about 90% and 99%, and the exact counters they replace, at three and a half
  times the size, solve 90% and 95%. Two things are needed for that, and each alone fails: the
  note must be re-asserted, and the agent removing a booking must be allowed to assume it
  might have been the last one behind the note (`--last`). Assume it never was and no
  repair is ever credited (27%); assume it always was without re-assertion and the notes
  never clear (5%).
- A global constraint can be handled by publishing a small shared value that every agent
  reads, instead of by having one agent look at the whole board. Tested on four constraints
  of increasing structure; in every case agents reading the published value matched a
  coordinator with full sight. This is the most useful result in the project and the one
  worth building on. **It is not "one number"** — that claim came from a bug where agents
  queried the whole board and were billed for one cell. What is needed is a value indexed
  by every entity the constraint ranges over: an in-use bit per room, 6 bits on a 60-cell
  board. One number solves 0%, at any setting, even kept perfectly current.
- When agents are intermittently unavailable, this design degrades more gently. With 80% of
  agents missing on any given step, it took 13 steps against the coordinator's 21, because
  the remaining agents still make progress while a missing coordinator stops everything.
- Replacing a failed agent is free here, because agents hold no state. Replacing a failed
  coordinator costs 2–3 steps while it re-reads the board.

**What has been shown not to hold:**

- Surviving failures is not an advantage of this design. Once both sides are allowed to
  replace a failed agent, both recover completely at every failure rate tested. Without
  replacement, both degrade by similar amounts, and at the highest failure rate the
  coordinator did slightly better. Whether a system survives failure depends on whether
  redundancy was built in, not on whether it has a coordinator. Having many agents is not
  redundancy if each one owns a region no other agent can take over.
- Giving the coordinator a move the agents lack helps it in exactly one situation, and
  that situation is now located. With two-cell swaps drawn across its whole view, against
  agents that can only swap within one region, it ties on every rung and stays behind on
  the one rung both mostly fail, because what blocks both there is the acceptance rule
  refusing flat moves. Let flat moves through (`--flat 0.3`) and both escape together.
  But price a duplicate at 6 instead of 3, so that the stuck state is a gap inside a
  room's run rather than a duplicate, and the coordinator solves 100% in 95 steps against
  the agents' 78% in 196 at 300 seeds. Closing a gap is a move between two time slots in
  one room; the agents own time slots and cannot make it. **The coordinator wins when a
  repair, not merely a cost, spans regions.** Whether that happens is set by the score's
  weights, not by the problem. And the win is about reach, not about having a
  coordinator: give each agent one slot of reach either side (`--reach 1`) and it solves
  98% at 300 seeds, two slots and it solves 100%. What remains is cost. The reaching
  agents inspect about three times the cells the coordinator does and take 25% more
  steps, because reach is paid for by every agent that is awake, every step, and the
  coordinator's sight is paid for once. So on the one rung where the two designs
  separate, the separation is the observation-against-time trade the coordinator was
  already known to own. Measured across board lengths: the reach a worker needs is the
  board's repair distance (1, 5 and 8 slots on 10, 20 and 30-slot boards), and at that
  reach the workers inspect 6, 17 and 25 times the coordinator's cells, or about twice
  under the most generous billing. Reach is never cheaper than a coordinator where reach
  is needed. Where it is not needed, because the score lets a repair be done in local
  pieces, the workers are two to three times cheaper than the coordinator and no slower.
- A coordinator can do one thing this design cannot: trade how much it looks at against how
  long it takes. Looking at 3% of a 600-cell board cost it four times less observation for
  six times the steps. This design sits at one fixed point and cannot move along that
  trade-off.

**The tension worth knowing about.** Rule 4 below tells you to arrange regions so that a
change inside one region does not affect another. When that is true, a coordinator has
nothing extra to offer, because a per-region score already matches the real goal. When it
is false, this design's premise is broken. So the design cannot win on solution quality in
the conditions it requires. If it has a case, it rests on the narrow advantages listed
above, on cost of observation at very large scale, and on auditability — not on results.

---

## The loop

One step, repeated:

1. **Decay** — every stored value fades a little.
2. **Read** — each agent reads its own region's score.
3. **Propose** — regions above a threshold, and not recently changed, get candidate edits.
4. **Validate** — each edit is applied to a copy and kept only if it lowers the score.
5. **Apply** — commit the surviving edits.
6. **Reinforce** — record what worked and briefly stop further changes to that region.

No step requires any agent to know what another agent is doing.

---

## Design rules, and what happened when they were tested

1. **No agent directs another, and no agent hands out work.** Agents read and write the
   board only. *Status: an architectural preference, not a performance claim. A coordinator
   measured the same.*

2. **Agents do not message each other.** All coordination goes through the board.
   *Status: untested against a messaging alternative. Kept because it makes every
   interaction visible in the board's history.*

3. **Stored values must fade.** Anything an agent leaves behind decays on a half-life
   unless refreshed. *Status: tested twice, with opposite answers, and the second is the
   one to use. From an empty board no note ever goes stale, because nothing is ever
   removed, and the half-life measured as a parameter with no effect. From a scrambled board,
   where bookings get removed, the fade rate matters: at the pairwise rung with
   every agent present, a half-life of 0.5 steps solves in 57 steps and a half-life of 50
   takes 246 steps and four times the proposals, carrying 14 stale notes per step. With
   60% of agents absent there is an interior best, half-life 2 to 5 at about 68 steps,
   against 121 at 0.5 and 218 at 50. What does NOT matter is the shape of the fade: a
   fixed per-step forgetting rate reaches 73 steps at its best setting, a tie. So: notes
   must go away, how fast is a real parameter with a real optimum under outages, and a
   half-life is one adequate way to do it among others. The other half of the rule,
   agents re-asserting what their own region shows, is what makes any of this safe, and
   it is the part that matters.*

4. **A region's score should depend only on that region.** If changing one region can
   worsen another, redraw the regions so the interaction falls inside one of them.
   *Status: confirmed, with one addition from the repair regime. When the interaction is a
   room's pattern down the whole board, it cannot be redrawn inside one region, and the
   design loses to a coordinator on repairs that cross a seam. The remedy that works is
   overlap: give each agent reach into the adjacent region (`--reach 1`) and the loss
   closes, at about three times the observation cost. Also, as before, `--signal owned` gives each meeting a home region, which makes every
   part of the score strictly local; a coordinator scoring the whole board and an agent
   scoring one region then behave identically, and no accepted change ever worsened another
   region. It costs half the acceptance rate, because most previously legal moves become
   illegal. Use it to diagnose, not by default.*

5. **Nothing is written without being checked first.** Apply the change to a copy, keep it
   only if the score does not get worse. *Status: confirmed as to the checking; the rule
   used to say "improves", and that was wrong. Every stuck state found in the repair regime is a
   move that changes the score by exactly zero, which a strict rule refuses whoever proposes
   it and however far they can see. Accepting a zero-change move three times in ten costs
   nothing on boards that were already solving and takes the contiguity rung from 15% to
   95% for both arms. That is now the default in `arena.py` (`--flat 0.3`); `--flat 0` is
   the strict rule and reproduces every row measured before 2026-09-10. The harness still
   uses the strict rule. Also, with one important correction to the checking itself. Checking
   against the board as it was at the start of the step is not enough. Two agents can each
   make a correct decision against a board that no longer exists by the time both changes
   land. Re-checking each change against the board the previous change left behind removed
   every cross-region problem the project had recorded, on every board size, and sped
   convergence up to sixfold. Use `--recheck live`. The old behaviour is still the default
   only so that historical numbers in `learnings.md` reproduce.*

6. **Only reward outcomes that actually held up.** Never reward an agent's own report of
   success. *Status: necessary but not sufficient, and this is the sharpest correction in
   the project. A reward was built that obeyed the rule exactly — delayed, decaying,
   checked against the board, no self-reporting — measuring whether an agent's change was
   still there later. It turned out to be close to the opposite of value: when one agent's
   job is to add and another's is to remove, the adder's changes are the ones that get
   undone, so the measure penalised the only agent supplying work. Acting on it made the
   system worse than acting on nothing.*

7. **Keep some exploration, and pause a region briefly after changing it.**
   *Status: the pause is necessary. The exploration budget was never isolated.*

---

## Two things that decide how this system behaves

**How many agents write in the same step.** This governs convergence more than any other
variable measured. Committing one change at a time fixes every failure mode found so far.
Reducing the number of proposals has a similar but weaker effect. Redistributing a fixed
number of proposals between agents does nothing at all, because it does not change how many
writes land.

One qualification: thinning only helps when it is even. Concentrating the reduction on the
agent that supplies the work fails at a *lower* number of writes per step than spreading it
evenly (23% of boards finished versus 100%).

**Whether the failure you are looking at is a choosing problem or a crowding problem.** A
choosing problem — the wrong action is being picked — is helped by better information; the
acceptance check already handles that here. A crowding problem — too many agents writing
against the same out-of-date board — is helped by randomness, and better information makes
it worse, because any informed rule concentrates the reduction on whoever scores worst.
Seven informed rules were built and measured. None beat a random coin flip. The best of
them, a proper counterfactual reward, came close and did not cross.

---

## How to avoid getting a wrong answer here

These come from mistakes made in this repository, each of which produced a confident and
incorrect result before it was caught.

- **Compare every new signal against a coin flip.** `--bandit-inhibit random` exists for
  this. Four rules "worked" only because they reduced how much happened per step, which a
  fixed probability does more cheaply.
- **Sweep the control's whole range, not one setting.** Comparing a tuned rule against one
  arbitrary control value manufactures a win.
- **When a newly added component performs badly, check the harness before blaming the
  component.** A caching bug once made a live model look worse than random. Two separate
  bugs later made a coordinator look like it failed; in both cases the coordinator was
  being scored with a broken objective. Check hardest when the result agrees with what you
  hoped.
- **Hold the budget fixed, and report cost as well as time.** Three agents each making four
  attempts is not comparable to one agent making four. Report attempts and cells read, not
  only steps.
- **Write the prediction down before running.** Two predictions in `learnings.md` were
  wrong, and knowing that they were wrong is more useful than either result.
- **Count shared state in bits, not in "numbers".** "One published number" survived in
  this file for a week. A set of six rooms packs into one integer, so "how many numbers"
  measures nothing; and the number in question turned out to be a query against the whole
  board. If you claim something small is being shared, say how many bits and say what it
  is indexed by.
- **Compare structures by value, never by `repr`.** A set that had been added to and
  discarded from printed differently from an identical set built fresh, which showed up as
  a trace "failing to stay current" on the large board only. It was two minutes from being
  written up as a scaling limit.
- **Check that the search ever undoes anything before trusting a result about repair,
  memory or coordination.** Every arena run from an empty board, on every board size,
  with and without constraints and outages, in both arms, consisted of placements only:
  840 runs, zero clears, zero overwrites. The commit order never let a mistake in, so
  nothing ever had to be taken out. In that regime a presence bit is exact by
  construction, no note ever goes stale, and there is nothing for a coordinator to
  coordinate. Three conclusions were written from it before anyone counted. The `undo`
  column in `arena.py` now reports it; `--start-fill` puts the search in the other regime.
- **Fix the commit order before improving the proposer.** Agents that reason well from
  similar local information reason alike, and their changes collide. A live model was 2.5
  times slower than random guessing until changes were committed one at a time, after which
  it was five times faster than itself. Improve the proposer first and the improvement
  looks like a regression.

---

## Running things

- One run you can watch: `python3 pressure_field.py`
- Statistics: `python3 harness.py --seeds 200 [flags]` — prints a row for `learnings.md`.
  Add `-vv` with `--seed N` for a full trace of one run.
- This design against a coordinator: `python3 arena.py --problem scaled --seeds 100`.
  The constraint ladder: `--constraint {count,member,pair,assign} --param N` sweeps every
  published trace from nothing up to the whole board and prints its size in bits. Add
  `--level part:J` to publish only J of the entities, `--refresh` to let a global observer
  republish the trace each step, `--prior P` to set how hard a worker prices what its
  trace cannot resolve, `--last P` for how strongly a worker removing a booking assumes
  it was the last one behind a note. `--start-fill P` starts from a board with a fraction
  P of cells randomly filled, so the search has to undo things; every row above was run
  from an empty board and never undid anything. `--wake pressure` restores the old
  eligibility rule, under which neither arm can ever repair a whole-board violation.
  `--decays H ...` and `--forgets P ...` sweep the fading notes at one `--level`;
  `--noises P ...` with `--noise-mode flip|drop` is their control, corrupting a worker's
  view of the exact trace at a fixed rate. `--swap P` makes a fraction P of proposals a
  two-cell swap: a worker swaps within its own region, the coordinator across everything
  it can see. `--flat P` accepts a zero-change move with probability P (rule 5 relaxed);
  `--dup-weight W` prices a duplicate placement at W instead of 3; `--reach R` lets a
  worker's swap partner come from a slot within R of its own, charged for the regions it
  can then see. `--perturb K` starts from the planted answer with K bookings displaced to
  empty rooms, so the only thing to repair is K holes in full columns; `--problem long20`
  and `long30` are `scaled` stretched to 20 and 30 slots, so the distance a repair has to
  reach grows with the board.
  Flags: `--budgets N ...` (how many cells the coordinator may read per step),
  `--coupling W` (a cost that spans regions), `--room-budget K` (a whole-board limit),
  `--outage P` / `--death P` (unreliable agents), `--boss-standby`, `--worker-standby`.
- Scores: `--signal occupancy` (deliberately broken, kept as a control),
  `coverage` (the working one), `owned` (strictly local; see rule 4).
- Commit order: `--recheck live`. Use it. The default is the old behaviour. (`arena.py`
  always commits one change at a time and re-checks; it has no such flag.)
- Agent types: `--castes mono|split|sense-only|act-only`, `--caste-gate global|local`.
  Splitting what an agent may *do* speeds things up; splitting what it may *see* reduces
  wasted attempts; splitting the acceptance rule per agent type breaks the system.
- Rewards and budgets: `--caste-budget`, `--bandit-credit`, `--bandit-inhibit`. All
  measured; none beat the random control. Keep them for the controls they provide.
- Tests: `python3 -m unittest -v test_proposers test_ladder` — 79 tests, no network
  needed. `test_ladder` holds the properties the trace-size measurement rests on: the
  planted answer satisfies every constraint, the exact traces really are exact, no trace
  can tell the board was replaced with noise, the maintainable ones survive being kept
  by writers alone, the waking predicate agrees with the truth and never invents a
  violation, a scrambled start leaves the random stream alone and really does force
  removals, and the last-booking guess is the only thing pricing a removal at a
  presence level, the noise control never touches the maintained trace, and a swap priced
  through the trace matches the true penalty change at exact levels.
- Live model: `.venv/bin/python -u harness.py --seeds 25 --problem toy --signal coverage
  --proposer llm --llm-model claude-haiku-4-5 --llm-max-calls 400`. The SDK is in `.venv`.
  Use `-u` and do not pipe the output, or the per-seed progress lines are buffered and you
  cannot tell a slow run from a stuck one.

---

## Files

| file | what it is |
|---|---|
| `pressure_field.py` | The original loop, unchanged, in one readable file. |
| `problems.py` | Board instances. Each is built from a known-good schedule, so a perfect answer is guaranteed to exist and a failure is the search's fault. |
| `harness.py` | The experiment bench. Every constant is a flag. |
| `arena.py` | This design against a single coordinator. Both arms share one tick function so the comparison cannot drift. |
| `castes.py` | Agent types, proposal budgets, and the reward experiments. All measured; mostly negative results. |
| `proposers.py` | Where proposals come from: random, a live model, or a scripted one for tests. |
| `test_proposers.py` | Offline tests, including the properties above written as assertions. |
| `test_ladder.py` | The properties the trace-size result depends on, as assertions. |
| `learnings.md` | Every experiment, with numbers and with what was wrong. This is the project's real output. |
| `mistm.md` | Background reading and source material. |

---

## Where to go next

The one result worth building on is that a small published value let agents satisfy a
whole-board constraint as well as an agent that could see everything. "How much shared
state, and in what form" has now been measured across four constraints, and the answer is
about form rather than size: **a trace is cheap when its index set is the board's own
(one writer owns each entry, so each entry is a bit), and expensive when it is a derived
index many cells write into (each entry must be a counter).** A contiguity requirement
spanning the whole board costs 23% of it; a pairwise requirement over meetings costs 158%.
The ladder is not ordered by complexity.

The maintainability question that followed is now answered, in the regime where it can be
asked. Writers keep a presence note current by re-asserting it, at 27% of the board for
membership and 45% for pairwise, and match both the exact counters and a coordinator with
full sight. The cost of that is a guess: the agent removing a booking must price the
chance that it was the last one behind the note, and that guess is a parameter
(`--last`), not a fact.

One result looked like an exception and is not. At the contiguity rung from a scrambled
board, notes fading on a half-life of 2 solved 80% against the exact trace's 10% and the
coordinator's 4%. The control settled it: an exact trace with a random fifth of its true
notes hidden each step solves 89%, with or without absent agents, so the fading, the
re-assertion and the outages contributed nothing. Hidden notes make rooms look emptier
than they are, which licenses removals a correct view refuses, and that is what a greedy
search needs to leave a local minimum. Errors in the other direction, phantom bookings, take it
to 0%. This is a fact about the problem, not the design: neither arm can make things
temporarily worse on purpose, and under-reporting the constraint is an accidental way of
doing so. Do not cite it as fading helping.

The two-cell move has now been tried (`--swap`), given to the coordinator across its whole
view and to the workers within their region, and the coordinator still does not win: 14%
against the workers' 19% on the contiguity rung, inside the noise, and a tie everywhere
else. The unsolved boards are stuck, not slow, and what is left on them is duplicates
sitting inside a room's occupied run, where clearing one opens a gap that costs more than
the duplicate saves and moving one is a flat move. Rule 5's strict-improvement check
refuses flat moves whoever proposes them and however far they can see. So the stuck state that
has appeared three times today is the acceptance rule, not the proposer and not the view.

That change to rule 5 has been run. Accepting flat moves lifts both arms together, as
predicted. Repricing duplicates did something not predicted: it moved the stuck state
from a duplicate to a gap, and a gap can only be closed by a move between two time slots,
which is the one move the agents cannot make and the coordinator can. That is the first
measured loss for this design, and it is exactly the case rule 4 cannot redraw around.

That control has been run: one slot of reach closes the gap, so the loss is about reach,
and what is left is a cost. Rule 4 therefore has a second remedy for the case it could not
redraw around: let regions overlap by the width of the interaction. The cost of that
remedy has now been measured against board length (`--perturb`, `long20`, `long30`), and
it is the whole answer to the project's question in one line: **where a repair can be
done in local pieces the agents are cheaper; where it cannot, a coordinator is cheaper,
by a factor that grows with the distance the repair spans.** Whether a repair can be done
in local pieces was, on this board, a matter of one weight in the score.

Flat moves are the default now and rule 5 is reworded. What is left, in order: a
per-proposal observation charge in `arena.py`, so the "twice" figure above is measured
rather than bounded; correlated failures; and a problem that is not a scheduling board,
without which every number here is about one problem family.

Two things remain untested and would change what can be claimed: correlated failures, where
many agents fail together rather than independently, and a problem that is not a scheduling
board. Every number in `learnings.md` comes from one problem family.

---

## Terms

- **Region** — one time slot. The unit an agent reads and writes.
- **Score / pressure** — a number saying how bad a region currently is. Lower is better.
- **Validate on a copy** — apply a proposed change to a duplicate of the board and keep it
  only if the score improves.
- **Trace** — anything an agent leaves behind for others to read: a score, a count, a
  published total.
- **Goodhart's law** — a measure that is optimised hard stops measuring what it was chosen
  to measure. Rule 6 above is an example of it happening despite deliberate precautions.
