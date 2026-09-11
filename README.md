# mistm

A test of one idea: can a group of small programs, each seeing only a small part of a
problem and none of them in charge, solve the problem as well as one program that sees
all of it?

The problem is scheduling meetings into rooms and time slots. The small programs are
called workers. The one that sees everything is called the manager. They never talk to
each other. The workers share a board that all of them can read and write, and that is
the only way they coordinate.

This file tells the story of what was tried, what failed, and what worked. The full
record with every number is in `learnings.md`. The current rules and what has been
measured about each are in `CLAUDE.md`.

---

## The problem

A grid. Rows are time slots, columns are rooms. Each cell holds one meeting or nothing.

```
            R1        R2
slot 0:   [    ]    [    ]
slot 1:   [    ]    [    ]
slot 2:   [    ]    [    ]
slot 3:   [    ]    [    ]
```

Each meeting has people in it. A correct schedule places every meeting exactly once and
never puts one person in two meetings at the same time.

Every board in this project is generated from a correct schedule, so a correct
answer always exists. If the search fails, the search is at fault, not the board.

Boards range from 8 cells (4 meetings) to 600 cells (100 meetings).

---

## The two designs

**Workers.** Each worker owns one time slot. It reads its own row, proposes one change
to one cell, and the change is kept only if it makes that row's score no worse. Workers
can leave notes on a shared board. Nobody tells a worker what to do.

**Manager.** One program that can look at the whole grid, or as much of it as its budget
allows, and proposes changes anywhere.

Both run the same loop, share the same random way of generating proposals, and get the
same number of proposals per step. The only difference is who decides.

One step of the loop:

1. Old notes on the shared board fade a little.
2. Each worker reads its own row and scores it. Lower is better.
3. Rows with a bad score, and not recently changed, get a proposed change.
4. Each change is tried on a copy first. It is kept only if the score does not get worse.
5. Kept changes are applied, one at a time, each re-checked against the board as it now is.
6. A changed row is left alone for a couple of steps.

Cost is counted in cells looked at and proposals tried, not in steps, because the
workers run in parallel and counting steps would favour them.

---

## The story, in order

Each entry says what was tried, what happened, and what we learned. Dates are in
`learnings.md`.

### 1. The first score was wrong, and the search solved it perfectly

The original score rewarded filling cells. With 4 meetings and 8 cells, the only way to
fill every cell is to place meetings twice. The search reached a perfect score every time
and produced an invalid schedule every time.

Fix: score whether every meeting is placed once, not whether every cell is full. Invalid
results went from 100% to 0%.

Lesson: the search optimises the score you wrote, not the goal you had in mind.

### 2. A wrong score looks fine on a small board and broken on a big one

The broken score reached a perfect result on the 8-cell board. On the 24-cell and
60-cell boards it solved nothing, stuck with 22 duplicate placements. The board size you
would prototype on is the size where the defect is invisible.

### 3. The most-quoted problem was a timing bug

For weeks the notebook said that about a fifth of accepted changes made some other row
worse. This was read as a flaw in the design. It was not. Two workers could each make a
correct decision against the same board, and both changes landed, and together they
produced a duplicate neither could have seen.

Fix: apply changes one at a time, re-checking each against the board as it stands after
the previous one. The damage went to 0.0% on every board, and the search got up to six
times faster.

Lesson: check against the board as it is now, not as it was at the start of the step.

### 4. Splitting what a worker may do helps. Splitting how it is judged breaks the system

Workers were split into types: one that only places meetings, one that only removes
clashes, one that only removes duplicates. Restricting what each may do made the search
2.6 times faster on the 60-cell board. Restricting what each may see did not change
speed, but it did cut wasted work by 2.6 times, because a type no longer acted on rows
where it could not measure any problem.

Judging each type only by what it can see was the failure. The placer got double
bookings accepted because it did not measure them. The remover undid them. They cycled.
Solve rate on the 60-cell board fell from 100% to 25%, and 95% of changes landed on a
cell another type had just written.

Lesson: workers may see different things. They must all be judged against the same
score.

### 5. Count what was spent, not how many steps it took

Three worker types each trying four changes spend three times what one worker trying
four does. Reporting steps without holding the budget fixed was partly reporting the
budget. Every result since reports proposals spent and cells looked at.

### 6. Letting the check see the whole board made things worse

If a narrow view was the problem, a check that scored the entire board should help. It
did the opposite: solve rate fell from 100% to 18%. The whole-board score counted "this
meeting is unplaced" once per row, ten times over, so it refused the only repair for a
double booking.

Lesson: adding up local scores does not give you a correct global score if the local
scores share a term.

### 7. Smarter ways to split the effort did nothing

Giving each worker type a budget in proportion to how bad its score was, or in proportion
to demand, matched a fixed budget exactly. The reason: the score was already being read
by the activation threshold and the acceptance check. Reading the same number a third time
adds no information.

### 8. A reward that was correct and nearly useless

A reward was built that measured whether a worker's change was still on the board five
steps later. It followed every rule: delayed, checked against the board, not
self-reported. It learned something true: the placer's changes survived 65% of the time,
the remover's 88%.

Used to decide which type should act, it was worse than a coin flip. The placer supplies
all the work. In a cycle where one type adds and another removes, the adder's changes are
by definition the ones that get undone. The reward measured the wrong thing accurately
and cut off the only type doing the work.

Lesson: a measure can obey every rule about honesty and still measure the opposite of
what you want.

### 9. Seven informed rules, and none beat a coin flip

Seven different ways of using information to decide which workers act were built. The
best of them, a proper difference reward that kept a copy of the board for every
pending change, came close but did not beat it.

The reason: the failure was too many workers writing at once against an out-of-date
board. That is a crowding problem, and the fix for crowding is randomness, because it
spreads the reduction evenly. Any informed rule concentrates the reduction on whoever
scores worst, which is the type doing the work.

Lesson: before building a signal, ask whether the failure is about choosing wrong or
about too much happening at once. If the second, random choice is the right method.

### 10. Give every meeting a home row and the wide check agrees with the narrow one

The one shared term in the score was "how many meetings are unplaced anywhere." Giving
each meeting a home row, and charging a row for holding someone else's meeting, made
every part of the score local. The whole-board check and the one-row check then agreed
on every number. The cost was halving the acceptance rate, because most moves became
illegal. Useful for diagnosis, not as a default.

### 11. A real language model reaches the wrong answer faster

With the broken score from experiment 1, a live model reached the invalid result in 4
steps instead of 6. A better proposer makes a wrong score fail sooner, not less often.

With the correct score, the model was 2.5 times slower than random guessing. It proposed
better changes and converged worse, because every row reasoning well from similar
information picked the same obvious change, and the changes collided. Committing one
change at a time removed the collision, and the model was then five times faster than
before.

Lesson: fix the commit order before improving the proposer, or the improvement looks
like a regression.

### 12. Against a manager: a tie, after two of our own bugs

No earlier experiment had run a manager, so nothing was evidence about whether having
one is better. `arena.py` runs both designs through one shared loop so they cannot
differ except in who decides.

Two bugs came first, both of which would have been reported as the manager failing. The
manager had been given no pause after a change, so it got stuck in a local minimum. Then it
had been given the workers' summed score as its goal, which is the broken whole-board
score from experiment 6. Fixed, the manager optimises the real goal directly.

Result: from 8 to 600 cells, the two finish equally often in the same number of steps.
The manager looks at 24% more cells. Not better, not worse.

### 13. Failures: a small real advantage, and a claim that did not hold

When workers are missing on any given step, the rest keep going. At 80% absent, the
workers took 13 steps to the manager's 21. When the manager is absent, nothing happens.

When workers die permanently, both designs degrade by the same amount, and at the highest
failure rate the manager did slightly better. Once both sides may replace a failed
program, both recover completely. The claim that this design survives failure better was
removed.

Lesson: surviving failure depends on whether you built in a replacement, not on whether
you have a manager.

### 14. A whole-board rule handled by a shared note, but not by one number

Rule: at most 3 of the 6 rooms may be used anywhere on the board. No worker can see this
from one row. The first version claimed the workers matched the manager by reading "one
published number." That was a bug: the workers were secretly reading the whole board and
being charged for one cell.

Measured correctly, what works is one yes/no note per room: 6 bits. One number solves 0%
at any setting. Naming 5 of the 6 rooms gets 58%, not 83%.

Lesson: count shared state in bits and say what it is indexed by.

### 15. Four rules of increasing difficulty: what makes a note expensive is who owns it

Four whole-board rules were tried, each with a ladder of shared notes from tiny to the
whole board. In every case a small note let the workers match the manager. The cost was
not ordered by how complicated the rule was. A rule about each room's pattern down the
whole board needed a note the size of 23% of the board. A rule about pairs of meetings
needed 158%.

The difference: a note indexed by a cell, where one worker owns each entry, is one bit
and stays correct. A note indexed by something many cells contribute to has to be a
counter, and a counter is bigger and cannot be kept up to date by workers who cannot see
each other.

### 16. Fading notes: the first version of the result

Design rule 3 says notes must fade unless refreshed. Tested: with every worker present,
the fade rate did nothing. What did matter was workers re-posting what their own row
shows every step. A re-posted note never needs a counter, which cut the shared state by
three to four times.

This turned out to be measured in the wrong conditions. See experiment 17.

### 17. Nothing had ever been removed

Every experiment so far started from an empty board. Counting after the fact: across 840
runs on every board size, with and without rules and failures, in both designs, the
number of changes that removed or overwrote a booking was zero. The search only ever
added. Every claim about memory, fading and repair had been measured where none of those
things could happen.

A new flag starts from a board with random meetings scattered on it, with clashes and
duplicates already present, so the search has to clean up.

A second bug came with it: a row that was fine locally but part of a whole-board
violation was never eligible to act, in either design. Both could avoid a violation but
never repair one. Fixed for both.

### 18. Re-posted notes work from a scrambled board, if the worker may guess

From a scrambled board, yes/no notes that nobody re-posts solve 20% of membership boards.
Re-posted notes solve 90%, the same as the exact counters at three and a half times the
size, and the same as the manager.

One condition. A worker removing a booking cannot know whether it was the last one behind
a note. If it assumes it never was, no cleanup is ever credited and the rate is 27%. If
it assumes it always was but the notes are not re-posted, they never clear and the rate
is 5%. Re-post and guess "probably," and it works.

### 19. The fade rate matters now, and its shape does not

With removals happening, notes go stale. With every worker present, the shortest fade
is best: 57 steps at a half-life of half a step, 246 steps at a half-life of 50. With 60%
of workers absent, there is a best value in the middle, around 2 to 10 steps.

Whether notes fade gradually or are cleared at random makes no difference. Design rule 3 is
now: notes must go away, the speed is a real setting with a real best value, and how they
go away does not matter.

### 20. Wrong notes helped, and the control showed why

On the hardest cleanup task, workers with slightly stale notes solved 80% against the
manager's 4%. The obvious explanation was that stale notes acted as random disturbance
that let a stuck search move. That was written down as a hypothesis with the control
named.

The control: keep the notes exact and randomly corrupt what a worker reads. Hiding true
notes at random reproduced the whole effect, 89%, with or without absent workers. Adding
false notes at random took it to 0%. Hidden notes make a room look emptier than it is,
so a removal that would open a gap looks harmless and is accepted. That is the move a
stuck search needs. It is a fact about the problem, not a property of the design.

### 21. Give the manager a bigger move, and it still does not win

Every earlier test used a proposer that changes one cell. A swap of two cells is the
smallest move that can make one thing worse while making another better. Workers were
allowed to swap within their own row. The manager could swap any two cells it could see.

The manager did not win. On the task both mostly failed at, it went from 8% to 14%. The
unsolved runs were stuck, not slow, and every stuck board had the same thing on it: a
duplicate meeting sitting inside a room's run of bookings. Removing it opens a gap that
costs more than the duplicate saves. Moving it to the end of the run first changes the
score by exactly zero, and the rule said a change must improve the score.

### 22. Accept zero-change moves, and both get unstuck. Reprice duplicates, and the manager wins

Accepting a zero-change move three times in ten took the stuck task from 15% to 95% for
both designs, at no cost on the tasks that already worked. Design rule 5 now reads "keep
a change if the score does not get worse." This is the default.

The other fix, making a duplicate cost more than the gap it leaves, did something not
predicted. The duplicate now gets removed and leaves a gap, and a gap is the new stuck
state. Closing it means moving a booking from one time slot to another in the same room.
Workers own time slots. None can make that move. The manager can. Manager 100% in 95
steps, workers 78% in 196, at 300 seeds. The first real manager win.

### 23. It was about reach, not about having a manager

Let each worker swap with the row on either side of its own. The gap closes: 98%, then
100% with two rows of reach. The manager's win came from being able to see across the
boundary where the repair happens, not from being in charge.

What is left is cost. The reaching workers look at three times as many cells as the
manager, because every worker pays for its wider view every step and the manager pays
once.

### 24. How far a repair reaches decides who is cheaper

Boards 10, 20 and 30 slots long, started from the correct answer with three bookings
moved out of place, so the only thing to fix is three gaps and the distance to fix each
grows with the board.

First run, at the default duplicate price: workers with no reach solved everything. A
worker can copy the stray meeting into the gap, then delete the stray. The duplicate is a
temporary copy that lets a booking move across a boundary one row at a time. Whether a
repair "spans regions" depends on the score, not on the geometry.

Second run, with duplicates priced so that copying is not allowed. The reach a worker
needs is the board's repair distance: 1, 5 and 8 rows. At that reach the workers look at
6, 17 and 25 times as many cells as the manager. Under the most generous billing, about
twice. Never fewer.

---

## What we know now

**The two designs tie on solution quality**, from 8 to 600 cells, from empty boards and
from scrambled ones, with and without failures. Neither is better.

**The workers are cheaper when every fix is local.** Two to three times fewer cells
looked at, and no slower.

**The manager is cheaper when a fix must reach across rows in one move.** By a factor
that grows with the distance: 6, 17, 25 times on boards 10, 20, 30 rows long. Workers
can be widened to match, and the widening costs every worker every step.

**Which case you are in is set by the score, not the problem.** The same board changes
from "local fixes" to "reaching fixes" when one weight changes.

**Shared notes can carry a whole-board rule** at a small fraction of the board, if
workers re-post what they can see and old notes fade. The note must name every thing the
rule ranges over. One number is not a small version of the right note.

**Small real advantages for the workers:** they slow down less when some are
temporarily absent, and replacing one is free because it holds no memory.

**One real advantage for the manager:** it can trade how much it looks at against how
long it takes. The workers have no such setting.

---

## What produced wrong answers, and how each was caught

- A score that rewarded the wrong thing. Caught by checking whether the answer was
  actually valid.
- Comparing two designs after tuning only one of them. Caught by running the other.
- A result that depended on the board size used to develop it. Caught by scaling up.
- Reading a timing race as a design property. Caught by committing one change at a time.
- A manager handicapped by the workers' broken score, twice. Caught by asking why it
  failed before reporting that it failed.
- "One shared number" that was secretly a query on the whole board. Caught by counting
  bits.
- Comparing structures by printed form instead of value. Caught just before it was
  written up as a scaling limit.
- Measuring memory and repair on a search that never removed anything. Caught by
  counting removals.
- A control run at the wrong setting. Caught because the prediction failed in a way that
  made no sense.

Every experiment writes its prediction down before running. Several were wrong, and
knowing which is more useful than the results.

---

## Running it

```bash
# one run, printed step by step
python3 pressure_field.py

# statistics over many random boards; prints a row for learnings.md
python3 harness.py --seeds 200 --problem scaled --signal coverage --recheck live

# workers against a manager on the same board
python3 arena.py --problem scaled --seeds 100

# the whole-board rules, each with its ladder of shared notes
python3 arena.py --constraint count --param 3 --seeds 100

# the cleanup regime: start from a scrambled board
python3 arena.py --constraint pair --param 60 --seeds 100 --start-fill 0.35

# reach against board length
python3 arena.py --problem long30 --constraint assign --perturb 3 --swap 0.5 \
    --dup-weight 6 --reach 8 --seeds 100 --max-ticks 2000

# tests, no network needed
python3 -m unittest -v test_proposers test_ladder
```

`CLAUDE.md` lists every flag and what each was measured to do.

A live language model can replace the random proposer:

```bash
export ANTHROPIC_API_KEY=...
.venv/bin/python -u harness.py --seeds 25 --problem toy --signal coverage \
    --proposer llm --llm-model claude-haiku-4-5 --llm-max-calls 400
```

Use `-u` and do not pipe the output, or the progress lines are buffered and a slow run
looks like a stuck one.

---

## Files

| file | what it is |
|---|---|
| `pressure_field.py` | The original loop, in one readable file. |
| `problems.py` | Boards of every size, each built from a known correct answer. |
| `harness.py` | The experiment bench for the worker design. Every constant is a flag. |
| `arena.py` | Workers against a manager, through one shared loop. Also the whole-board rules, shared notes, fading, noise, swaps, reach and the scrambled and perturbed starts. |
| `castes.py` | Worker types, budgets and the reward experiments. Mostly negative results, kept as controls. |
| `proposers.py` | Where proposals come from: random, a live model, or scripted for tests. |
| `test_proposers.py` | Offline tests for the worker design. |
| `test_ladder.py` | Offline tests for everything the shared-note and repair results depend on. |
| `learnings.md` | Every experiment with its numbers, its prediction, and what was wrong. This is the project's output. |
| `CLAUDE.md` | The design rules, and what has been measured about each. |
| `mistm.md` | Background reading and source material. |

---

## Credit

`pressure_field.py` is a Python port of the core mechanics from
[Govcraft/pressure-field-experiment](https://github.com/Govcraft/pressure-field-experiment) (Rust).
The score equation and the fading rule are that project's, from its paper:

> Rodriguez, R. *Emergent Coordination in Multi-Agent Systems via Pressure Fields and Temporal
> Decay.* arXiv:2601.08129, January 2026. <https://arxiv.org/abs/2601.08129>

The experiments, the manager comparison, the tests and everything in `learnings.md` are
this project's own.

## License

MIT, see [LICENSE](LICENSE). The upstream project is offered under MIT OR Apache-2.0; this
port uses the MIT option, with its copyright notice and license text kept in
[NOTICE](NOTICE) as that license requires.
