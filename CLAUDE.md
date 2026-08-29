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
be specific about which parts of it are load-bearing.

---

## What the evidence says

**The central claim is unproven.** `arena.py` compares this design against a single
coordinating agent on the same board, with the same proposer, the same acceptance rule and
the same budget, using one shared tick function so the two arms cannot drift apart. Across
boards from 8 to 600 cells, with and without agent failures, the two finish about equally
often in about the same number of steps. The evidence says this design is not worse than
having a coordinator. It does not say it is better. Do not write that it is.

**What has been shown to work, specifically:**

- A global constraint can be handled by publishing one shared number that every agent
  reads, instead of by having one agent look at the whole board. Tested with a limit on how
  many distinct rooms may be used across the entire board: agents reading a single
  published count matched a coordinator with full sight at every limit tried. This is the
  most useful result in the project and the one worth building on.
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
   unless refreshed. *Status: untested in isolation. Still enforced.*

4. **A region's score should depend only on that region.** If changing one region can
   worsen another, redraw the regions so the interaction falls inside one of them.
   *Status: confirmed. `--signal owned` gives each meeting a home region, which makes every
   part of the score strictly local; a coordinator scoring the whole board and an agent
   scoring one region then behave identically, and no accepted change ever worsened another
   region. It costs half the acceptance rate, because most previously legal moves become
   illegal. Use it to diagnose, not by default.*

5. **Nothing is written without being checked first.** Apply the change to a copy, keep it
   only if the score improves. *Status: confirmed, with one important correction. Checking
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
   *Status: the pause is load-bearing. The exploration budget was never isolated.*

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
  Flags: `--budgets N ...` (how many cells the coordinator may read per step),
  `--coupling W` (a cost that spans regions), `--room-budget K` (a whole-board limit),
  `--outage P` / `--death P` (unreliable agents), `--boss-standby`, `--worker-standby`.
- Scores: `--signal occupancy` (deliberately broken, kept as a control),
  `coverage` (the working one), `owned` (strictly local; see rule 4).
- Commit order: `--recheck live`. Use it. The default is the old behaviour.
- Agent types: `--castes mono|split|sense-only|act-only`, `--caste-gate global|local`.
  Splitting what an agent may *do* speeds things up; splitting what it may *see* reduces
  wasted attempts; splitting the acceptance rule per agent type breaks the system.
- Rewards and budgets: `--caste-budget`, `--bandit-credit`, `--bandit-inhibit`. All
  measured; none beat the random control. Keep them for the controls they provide.
- Tests: `python3 -m unittest -v test_proposers` — 47 tests, no network needed.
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
| `learnings.md` | Every experiment, with numbers and with what was wrong. This is the project's real output. |
| `mistm.md` | Background reading and source material. |

---

## Where to go next

The one result worth building on is that a single published number let agents satisfy a
whole-board constraint as well as an agent that could see everything. That suggests the
useful question is not whether to have a coordinator, but how much shared state a group of
local agents needs, and in what form. Everything else measured here is either a tie or a
negative result.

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
