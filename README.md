# mistm

Can many small programs, each seeing one part of a problem and none of them in charge,
solve it as well as one program that sees all of it?

This repo measured that on one problem: scheduling meetings into rooms and time slots.
The small programs are called workers. The one that sees everything is called the
manager. Workers never talk to each other. They share a board that all of them read and
write, and that is the only way they coordinate.

The library that came out of it is [noticeboard](https://github.com/aidancahill/noticeboard).
This repo is the evidence behind it.

---

## The answer

**Neither design is better.** From 8 to 600 cells, from clean starts and from broken
ones, with and without failures, the workers and the manager finish equally often in
the same number of steps.

**The workers are cheaper when every fix is local.** Two to three times fewer cells
looked at, and no slower.

**The manager is cheaper when a fix has to reach across a boundary in one move.** By a
factor of 6, 17 and 25 on boards 10, 20 and 30 rows long. Workers can be widened to
match, and the widening costs every worker every step.

**Which case you are in is set by the score, not the problem.** The same board changes
from "local fixes" to "reaching fixes" when one weight in the score changes.

---

## What this says about building multi-agent systems

Current frameworks are built around an orchestrator that routes messages and a planner
that decides who acts. On this problem, none of that moved the outcome. These did:

- **One change lands at a time, re-checked against the state the previous one left.**
  This removed every cross-region failure, sped convergence up to six times, and turned
  a language model from slower than random into five times faster. Most frameworks let
  agents write into shared context at once.
- **Accept changes that make things no worse, not only better.** Every stuck state
  found was a zero-change move a strict rule refused. The checker decides quality. The
  proposer decides speed.
- **A shared board instead of messages.** Agents post notes that expire unless re-posted
  by whoever can still see the fact behind them. This carried whole-board rules at a
  fraction of the state a manager needs, and every interaction is in the board's
  history. That is an audit log for free.
- **Random throttling instead of an informed scheduler.** Seven signals for deciding
  which agent acts, including a real counterfactual reward, all lost to a coin flip. When
  the failure is too many agents acting at once, routing intelligence makes it worse.
- **A manager only where a repair spans regions,** as the cheaper way to observe two
  distant things at once. Letting an agent see one region past its own does the same job
  at a cost that grows with distance. That is a setting a framework should expose.

All of this is implemented in [noticeboard](https://github.com/aidancahill/noticeboard),
with the domain-specific parts pulled into an adapter so it can be tried on other
problems. Every number here comes from one problem family. The library is general. The
claims are not yet.

---

## What was tried, in order

Each line is one experiment. Numbers and predictions are in `learnings.md`. The rules
and what was measured about each are in `CLAUDE.md`.

1. **The first score rewarded the wrong thing.** It rewarded full cells. The search
   reached a perfect score every time and an invalid schedule every time. Scoring
   "every meeting placed once" fixed it.
2. **The broken score looked fine on a small board.** It solved the 8-cell board and
   nothing larger. The size you prototype on hides the defect.
3. **The most-quoted flaw was a timing bug.** A fifth of accepted changes made another
   row worse. Two workers each decided correctly against a board that no longer existed
   when both landed. Committing one change at a time took it to zero.
4. **Splitting what a worker may do helped 2.6 times. Splitting how it is judged broke
   the system.** Judged only on what it could see, one type's fix was another's damage,
   and they cycled. Workers must share one score.
5. **Steps are not cost.** Three types trying four changes spend three times what one
   type does. Every result since reports proposals and cells read.
6. **A whole-board check made things worse.** Solve rate fell from 100% to 18% because
   the summed score counted one shared fact ten times and refused the only repair.
7. **Smarter effort allocation did nothing.** The score was already read twice. A third
   reader adds no information.
8. **A correct reward was nearly useless.** It measured whether a change survived. In a
   cycle of adding and removing, the adder's changes are the ones undone, so it starved
   the only type doing the work.
9. **Seven informed rules, none beat a coin flip.** The failure was crowding, and the
   fix for crowding is randomness.
10. **Giving each meeting a home row made the wide check agree with the narrow one.** At
    the cost of half the legal moves.
11. **A language model reached the wrong answer faster,** and on the correct score was
    2.5 times slower than random until changes were committed one at a time, after
    which it was five times faster. Fix the commit order before improving the proposer.
12. **Against a manager: a tie,** after two harness bugs that made the manager look
    broken. Check the harness before blaming the design.
13. **Failures: a small real advantage, and a claim that fell.** Workers slow down less
    when some are absent. Once both sides may replace a failed program, both recover
    completely.
14. **A whole-board rule carried by shared notes, not by one number.** Six bits, one per
    room, matched the manager. One number solved 0%.
15. **Four rules of increasing difficulty.** A note is cheap when one cell owns each
    entry and expensive when many cells write into it. Difficulty was not the ordering.
16. **Nothing had ever been removed.** Across 840 runs from empty boards, zero clears.
    Every claim about memory and repair was measured where neither could happen.
17. **From a scrambled board, re-posted notes work,** if the removing worker may guess
    it cleared the note behind what it removed. Notes that never fade solve 5%.
18. **The fade rate now matters.** Shortest is best with everyone present; there is a
    best value in the middle when workers are absent. The shape of the fade does not
    matter.
19. **Stale notes helped a stuck search, and the control showed why.** Hiding true
    notes at random reproduced the effect; adding false ones destroyed it. A fact about
    the problem, not the design.
20. **Giving the manager a two-cell swap did not help.** Every stuck board was stuck on
    a zero-change move the rule refused, whoever proposed it.
21. **Accepting zero-change moves unstuck both sides.** Repricing duplicates then made
    the stuck state a gap, and closing a gap needs a move across rows. The manager won.
22. **One row of reach closed that gap.** The win was about reach, not about having a
    manager. What was left was cost.
23. **Reach against board length.** The reach a worker needs is the board's repair
    distance, and at that reach the workers look at 6, 17 and 25 times as many cells as
    the manager. Where reach is not needed, the workers are two to three times cheaper.

---

## What produced wrong answers

Each of these gave a confident and incorrect result before it was caught.

- A score that rewarded the wrong thing.
- Comparing two designs after tuning only one.
- A result that depended on the board size used to develop it.
- Reading a timing race as a design property.
- A manager handicapped by the workers' broken score, twice.
- "One shared number" that was secretly a query on the whole board.
- Comparing structures by printed form instead of by value.
- Measuring memory and repair on a search that never removed anything.
- A control run at the wrong setting.

Every experiment writes its prediction down first. Several were wrong, and knowing which
is worth more than the results.

---

## Running it

```bash
python3 pressure_field.py                                     # one run, step by step
python3 harness.py --seeds 200 --problem scaled --recheck live # worker statistics
python3 arena.py --problem scaled --seeds 100                  # workers against a manager
python3 arena.py --constraint count --param 3 --seeds 100      # a whole-board rule
python3 arena.py --constraint pair --param 60 --seeds 100 --start-fill 0.35   # from a broken board
python3 -m unittest -v test_proposers test_ladder              # 79 tests, no network
```

`CLAUDE.md` lists every flag and what it was measured to do.

## Files

| file | what it is |
|---|---|
| `pressure_field.py` | The original loop, in one readable file. |
| `problems.py` | Boards of every size, each built from a known correct answer. |
| `harness.py` | The experiment bench for the worker design. |
| `arena.py` | Workers against a manager through one shared loop, plus every control. |
| `castes.py` | Worker types, budgets and the reward experiments. Mostly negative results, kept as controls. |
| `proposers.py` | Random, a live model, or scripted proposals. |
| `test_proposers.py`, `test_ladder.py` | Offline tests. |
| `learnings.md` | Every experiment with its numbers, its prediction, and what was wrong. |
| `CLAUDE.md` | The design rules and what has been measured about each. |
| `mistm.md` | Background reading and source material. |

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
