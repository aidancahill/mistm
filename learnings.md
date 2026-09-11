# Lab notebook

One entry per experiment: the settings, the numbers, and what was wrong. Sections marked
*superseded* or *corrected* are kept rather than deleted, because knowing which results
turned out to be measurement errors is part of the record.

Generate a row with `python3 harness.py --seeds 200 <flags>`.

Terms used throughout: a **step** is one pass of the loop. **Score** is the number an
agent is trying to lower for its region. **Wrong at zero** means the score reached zero
but the schedule is not actually valid: a meeting placed twice, or not at all.
**Cross-region damage** is the share of accepted changes that raised some other region's
score.

## First experiments, toy board (4 meetings, 8 cells, 4 regions)

| settings | solved | median steps | wrong at zero | what it showed |
|---|---|---|---|---|
| baseline (gapW=1 ovlW=5 thr=0.5 inh=2 bump=0.4 hl=5 prop=4) | 100% | 6 | 100% | It always reaches a zero score and never a correct schedule. Every solve has a duplicated meeting. The score is measured per time slot, but "this meeting is placed twice" is a fact about two slots at once, so no agent can see it. |
| same, acceptance check disabled | 100% | 28 | 100% | Removing the check did not break it, only made it about 5 times slower. The activation threshold acts as a second check: once a region's score drops below 0.5 it is never proposed on again, so the board only moves downhill even when random changes are applied unchecked. On a problem where regions affected each other this would probably diverge. |
| coverage score (gapW=1 ovlW=5 dupW=3 thr=0.5 inh=2 bump=0.4 hl=5 prop=4) | 100% | 4 | **0%** | The fix, and the first diagnosis was only half right. The real cause is arithmetic, not sensor placement. With 8 cells and 4 meetings, the "empty cells" term reaches zero only when all 8 cells are full, which requires at least 4 duplicates. A correct answer was never reachable. Scoring **coverage** (every meeting placed once) instead of **occupancy** (every cell full) takes wrong answers from 100% to 0% and converges faster, 6 steps to 4. The old score was spending steps filling cells nobody wanted filled. |
| cross-region damage, both scores | — | — | — | **Superseded 2026-08-28. See "Cross-region damage was a commit-order bug". The 28.8% below is a race between simultaneous changes, not a property of the score; committing one change at a time makes it 0.0%.** Original text: the duplicate term reads state from other regions, so coverage breaks rule 4 outright — **28.8%** of accepted changes raise another region's score and **26.2%** raise the total (occupancy: 0.0% and 0.0%). Coverage still solved 200/200, faster than the version that never breaks the rule. |
| ovlW=0.4 (double-bookings barely penalised) | 4% | 3 | 100% | Solve rate collapses. A full region with one double-booking scores 0.4, below the 0.5 activation threshold, so it is declared finished and frozen with the conflict still in it. Weights and threshold interact: a score has to point the right way *and* keep every real problem above the threshold. |

## Board sizes (2026-08-18)

Boards live in `problems.py` and are built backwards from a known-good schedule, so a
perfect answer is guaranteed to exist and a low solve rate means the search failed, not
that the board was impossible. All rows: 200 seeds, 500-step cap, random proposer.

| board | meetings | cells | regions | cells/region | score | solved | median steps | wrong at zero | cross-region damage (neighbour / total) |
|---|---|---|---|---|---|---|---|---|---|
| toy | 4 | 8 | 4 | 2 | occupancy | 100% | 6 | **100%** | 0.0% / 0.0% |
| toy | 4 | 8 | 4 | 2 | coverage | 100% | 4 | 0% | **28.8% / 26.2%** |
| medium | 10 | 24 | 6 | 4 | occupancy | **0%** | — | — | 0.0% / 0.0% |
| medium | 10 | 24 | 6 | 4 | coverage | 100% | 9 | 0% | **22.4% / 19.5%** |
| scaled | 20 | 60 | 10 | 6 | occupancy | **0%** | — | — | 0.0% / 0.0% |
| scaled | 20 | 60 | 10 | 6 | coverage | 100% | 26 | 0% | **19.4% / 17.0%** |

### 1. A bad score looks fine on a small board and obviously broken on a large one

With 4 meetings, the occupancy score solves 100% of the time in 6 steps and produces an
invalid schedule every single run. With 10 and 20 meetings it stops solving at all: 0 out
of 200, with an identical final state at 200 steps and at 3000, so it is stuck rather than
slow. It stops at a median score of 3.33 with 22 duplicate placements and 3 meetings never
placed.

Same arithmetic as before, past a threshold: a zero "empty cells" term needs all 60
cells filled from 20 meetings, and the double-booking term outweighs the empty-cells term
long before that.

This ordering is the problem. The board size where you would prototype is the size where
the defect is invisible.

### 2. Cross-region damage falls as regions get larger, but the explanation was wrong

*Corrected 2026-08-28. Every number here reproduces. Every conclusion drawn from them is
confounded: region size and number-of-changes-committed-per-step move together across
these boards, and holding the second at one removes the effect entirely. Read "Cross-region
damage was a commit-order bug" before using any of this.*

The prediction was that the ~26% would shrink as regions multiply, and it does: 26.2% to
19.5% to 17.0% across toy, medium and scaled. The reason given was wrong. Region count is
not what drives it:

| board | meetings | cells | regions | cells/region | cross-region damage |
|---|---|---|---|---|---|
| toy | 4 | 8 | 4 | 2 | 28.8% |
| medium | 10 | 24 | 6 | 4 | 22.4% |
| tall | 20 | 60 | 10 | 6 | 23.4% |
| scaled | 20 | 60 | 10 | 6 | 19.4% |
| wide | 20 | 60 | 4 | 15 | 7.3% |
| huge | 20 | 60 | 2 | 30 | 1.8% |

`wide` and `tall` are a controlled pair: same 20 meetings, same 60 cells, same 30-person
pool, differing only in how the board is divided. Cutting 10 regions down to 4 **lowered**
damage, 23.4% to 7.3%, the opposite direction from the board-size series. So damage tracks
region size rather than region count, and does so consistently: 2 cells gives 28.8%, 4
gives 22.4%, 6 gives about 19–23%, 15 gives 7.3%, 30 gives 1.8%. `huge` was run as a
prediction: region size 30 was expected to fall below `wide`'s 7.3% before it was run, and
it did.

The explanation offered at the time: the only thing coverage shares across regions is the
duplicate term, so a change does damage exactly when the second copy of that meeting is in
a different region. Larger regions put more of those pairs inside one region.

### 3. This appeared to contradict rule 4

*It does not. See the 2026-08-28 correction. What was measured was how many changes commit
at once, not how the board is divided.*

Rule 4 originally read "if fixing one thing can break another, decompose further." At a
fixed board area, decomposing further means smaller regions, which the table says makes
cross-region damage worse. The wording was changed to "re-cut so the interaction falls
inside a region."

### 4. Coverage did not need an exploration rule to stay converged

It solves 100% at every board size the random proposer can search, while a fifth of
accepted changes are harmful somewhere else. The limit it eventually hits is the proposer,
not the score. On `dense` (20 meetings into 24 cells, so 83% of the board must be filled)
only 0.5% of random single-cell proposals are improvements, because escaping needs two
cells to change together and a single-cell edit cannot express that. Solve rate there is
about 2–4%.

### Caveats

- `wide` (87% solved), `huge` (10%) and `dense` (2%) do not fully converge, so their damage
  figures are weighted toward the early part of the run. The ordering is clear; the exact
  percentages for those three are soft.
- Region count and region size are forced to move oppositely once cells and meetings are
  fixed (count × size = cells), so no experiment at a fixed board area can separate them.
- Two earlier attempts at this control were discarded: cutting `scaled` to 4 slots while
  keeping the 12-person pool forces each slot into a near-perfect matching, the board
  becomes nearly unsolvable, and the measurement is dominated by stalled runs. The 30-person pool
  in `wide` and `tall` exists to remove that interference.

## First live model run (2026-08-18)

`dense` (20 meetings into 24 cells), coverage score, 200-step cap, matched control.
Haiku 4.5. The request shape is probed per model, so this run used neither adaptive
thinking nor an effort setting; the API reported both unsupported.

| proposer | seeds | solved | proposals accepted | stalled at | API calls |
|---|---|---|---|---|---|
| random | 200 | 3/200 (**1.5%**) | 7415/617496 (**1.2%**) | score 7.00, 3 unplaced | — |
| claude-haiku-4-5 | 3 | 1/3 (**33%**) | 224/6600 (**3.4%**) | score 6.50, 2 unplaced | 595 (64% from the pool) |

The acceptance rate is the number to trust: about 2.8 times better than random over 6,600
proposals, and it is what this board was chosen to stress. The solve rate is not
trustworthy at 3 seeds: under the control's own 1.5% rate, seeing at least one solve in
three runs happens about 4% of the time by chance. Quoting "33% versus 1.5%" as a headline
would be misleading. The stall points barely separate either: 2 unplaced against 3.

**Two harness bugs surfaced first, and both would have been read as the model failing.**

1. A cache from prompt to response made the proposer return the same answer for the same
   region state. Once the acceptance check rejected a region's candidates, the same
   rejected changes came back forever, while the random proposer kept sampling new ones. It
   measured as a 96% cache hit rate and a worse schedule than random, score 52 against 9.
   Fixed by pooling candidates and drawing them down across visits.
2. The capability probe read the SDK's typed capabilities object with `.get()`, raised on
   every lookup, and reported that the model supported nothing. Accidentally correct for
   Haiku; a silent downgrade for larger models.

Both were visible only because the proposer reports its own call, hit and failure counts.
Without those, the run produces a confident and wrong conclusion about the model.

**Cost:** 595 calls and about 22 minutes for 3 seeds; pooling served 64% of visits without
a call. That is why this cannot casually be run at 200 seeds, and why acceptance rate,
which stabilises much faster than solve rate, is the number to design the experiment
around.

## Reading list

- [ ] (Only if the maths feels shaky) 3Blue1Brown — exponentials and basic probability.
      Alongside Step 0, not as a blocker.
- [ ] Sutton & Barto, ch. 1–2 → Step 1 (build a bandit). Explore/exploit and Thompson
      sampling. Also where the Beta distribution comes up, so the one piece of college-level
      maths is learned in context rather than as a whole course.
- [ ] Write your own ant-path solver, then read the ACOpy source → Step 2. That order
      matters; reading first removes the part that makes it stick.
- [ ] Dorigo & Stützle, *Ant Colony Optimization* → optional, around Steps 2–3.

## Open experiments

- [ ] `--no-decay`. Predicted: no effect, because the stored value is written but never
      read. It starts to matter only once selection is probabilistic.
- [ ] `--inhibition 0` against `--inhibition 10`. Is the pause pure overhead when proposals
      are cheap and checked anyway?
- [ ] `--proposals 1` against `--proposals 16`. The exploration-budget curve.
- [ ] `--threshold 0`. Does removing the activation floor fix the ovlW=0.4 freeze, and does
      it re-break the no-acceptance-check version?
- [x] ~~Fix the score~~ — done, see rows 3–4 above.
- [x] ~~Agent types on different scores~~ — done 2026-08-28. Splitting what an agent may do
      helps; splitting what it may see does not, under a shared acceptance rule; splitting
      the acceptance rule itself breaks the system.
- [x] ~~Live model against both scores~~ — done 2026-08-28, see the last model section.

## Agent types (2026-08-28)

Until this point every agent was identical: one set of weights turned a region's
measurements into a single score, every agent read that score, and every agent could make
any single-cell change. `castes.py` adds two restrictions per agent type (called a *caste*
in the code):

- **What it can see** — the subset of measurements it perceives. Its score is the weighted
  sum over only those.
- **What it can do** — the subset of change types it can propose.

The `split` preset is three types whose measurement sets do not overlap and together cover
everything, so the three scores add up exactly to the original one. A test asserts this.
The group is therefore optimising the same thing as the single-type control, through
narrower views.

| type (code name) | can see | can do |
|---|---|---|
| `forager` | unplaced meetings | put a meeting into an empty room |
| `marshal` | double-bookings | swap or clear an occupied room |
| `pruner` | duplicate placements | clear an occupied room |

The types never address each other, and their order is shuffled every step so that "the
placer goes first" cannot become a fixed priority. `sense-only` and `act-only` are the
controls that isolate one restriction at a time: three views with unrestricted actions, and
one shared view with three restricted action sets.

The setting that matters is **what the acceptance check measures**:

- `--caste-gate global` — every type is judged on the whole region score, including parts
  it cannot see. This is rule 5 read strictly.
- `--caste-gate local` — each type is judged only on what it can see. The placing agent can
  now get a double-booking accepted, because double-bookings are not something it measures.

All rows: 200 seeds, coverage score, random proposer, old commit order. *Damage to another
type* means accepted changes that raised a different type's score in the same region.
*Overwrites* means changes landing on a cell a different type wrote last.

| board | version | solved | median steps | accepted | damage to another region | damage to another type | overwrites |
|---|---|---|---|---|---|---|---|
| toy | single type (control) | 100% | 4 | 34% | 28.8% | — | — |
| toy | split, shared check | 100% | 6 | 62% | 37.0% | 44.2% | 67.5% |
| toy | split, **per-type check** | 100% | 23 | 89% | 38.2% | 61.6% | 93.4% |
| medium | single type (control) | 100% | 9 | 23% | 22.4% | — | — |
| medium | split, shared check | 100% | 8 | 45% | 28.7% | 41.6% | 48.3% |
| medium | split, **per-type check** | 100% | 57 | 71% | 39.4% | 64.4% | 93.0% |
| scaled | single type (control) | 100% | 26 | 12% | 19.4% | — | — |
| scaled | split, shared check | 100% | **10** | 34% | 21.5% | 39.7% | 37.3% |
| scaled | view-split only, shared check | 100% | 26 | 10% | 21.5% | 16.9% | 18.6% |
| scaled | action-split only, shared check | 100% | **9** | 13% | 23.8% | 30.7% | 46.0% |
| scaled | split, **per-type check** | **25%** | 274 | 79% | 35.6% | 77.2% | 97.4% |
| dense | single type (control) | 2% | 41 | 1.2% | 5.3% | — | — |
| dense | split, shared check | 2% | 17 | 2.0% | 5.8% | 16.1% | 17.1% |
| dense | split, **per-type check** | **0%** | — | 66% | 22.4% | 82.5% | 94.9% |

### 1. Restricting what an agent can do helps. Restricting what it can see does not.

On `scaled` the full split cuts median steps from 26 to 10 and nearly triples the
acceptance rate, 12% to 34%. The controls locate the cause: restricting actions alone gets
26 to 9, essentially the whole effect; restricting views alone gets 26 to 26.

The reason, which was not the hypothesis going in: under a shared acceptance check, a
restricted view cannot change any decision. The check scores every candidate on the full
region score regardless of who proposed it, so an agent's private view only decides whether
it bothers to propose at all, and the activation threshold was already deciding that.
Restricting actions changes the *distribution of proposals*. The random proposer spends
most of its budget on changes that are dead on arrival: overwriting a filled cell with
noise, clearing an empty one. An agent that can only place into empty rooms cannot waste a
draw that way.

So restricting the view gains nothing unless the view is allowed to decide something. That
is the next result.

*(Corrected in the next section: measured in steps this is right, measured in proposals
spent it is badly wrong.)*

### 2. Giving each type its own acceptance check is the failure mode

Point the check at each type's own score and the group starts handing work back and forth.
`--seed 3 --problem medium --castes split --caste-gate local`:

```
step 0   placer places 6 meetings    (unplaced count drops; duplicates rise, unseen by it)
step 1   remover clears 2 of them    (duplicates drop; unplaced rises, unseen by it)
step 2   placer places 6 more
step 3   remover clears 6, conflict-fixer clears 2
step 4   placer places 6 more ...
```

The acceptance rate goes **up**, 12% to 79% on `scaled`, because each type is now marked
against a test it set itself. Every one of those accepted changes is correct by its own
measure, and 77% of them raise another type's score in the same region. Solve rate on
`scaled` falls from 100% to 25%; on `dense` from 2% to 0%, with 95% of changes landing on a
cell another type just wrote.

A rising acceptance rate alongside a falling solve rate is the sign to watch for. It
is what a self-graded measure looks like from outside, which is what rule 6 exists to
prevent.

Both obvious defences failed. Extending the pause to the whole region
(`--caste-inhibit region`) barely moved it (on toy, median 23 to 18, overwrites 93% to
87%) because the cycle is longer than any reasonable pause. Committing one change at a
time helped a lot on `scaled` (25% to 100%, median 274 to 18) but still lost to the shared
check's median of 10, and did nothing at all on `dense`.

**Agent types may divide up what is perceived. They must not divide up the acceptance
check.** Rule 5 says a change must measurably improve the target; under a per-type check
the word "target" became per-type, and nothing was defending the board.

### 3. A better-organised group reaches a wrong answer faster

Same experiment on the occupancy score, the one that is invalid at zero by construction:

| version | solved | median steps | wrong at zero | accepted |
|---|---|---|---|---|
| single type | 100% | 6 | 100% | 28% |
| split, shared check | 100% | **3** | 100% | 55% |
| split, per-type check | 100% | 8 | 100% | 92% |

Specialisation halves the time to a fully invalid schedule and leaves the invalid rate at
100%. Whatever makes the proposers better makes a wrong score arrive sooner. This is the
same point the live model run later makes with real API calls, reached here for free.

## Cross-region damage was a commit-order bug (2026-08-28)

Found while building the agent types, and it invalidates the most-quoted number in this
notebook.

The original loop applies **every** winning change as scored against the board at the start
of the step. That is fine while regions do not affect each other, and wrong the moment they
do: under the coverage score, two regions can each place the same still-unplaced meeting in
the same step. Both are scored correctly, and together they produce a duplicate that neither
proposal could have seen. `--recheck live` re-checks each winning change against the board
the previous change left behind. The old behaviour stays the default so earlier rows still
reproduce.

200 seeds, coverage, random proposer. The first column reproduces the published table
exactly:

| board | cells/region | damage, commit-all | damage, one-at-a-time | median steps, all → one |
|---|---|---|---|---|
| toy | 2 | 28.8% | **0.0%** | 4 → 1 |
| medium | 4 | 22.4% | **0.0%** | 9 → 4 |
| tall | 6 | 23.4% | **0.0%** | 32 → 5 |
| scaled | 6 | 19.4% | **0.0%** | 26 → 7 |
| wide | 15 | 7.3% | **0.0%** | 26 → 17 |
| huge | 30 | 1.8% | **0.0%** | 33 → 33 |

Zero on every board at every region size. The coverage score does not break rule 4. Every
cross-region violation ever measured here came from committing two changes that were each
valid against a board that no longer existed. Convergence also gets up to 6 times faster.

**This reinterprets the board-size series above.** The trend where damage falls as regions
grow is real as a measurement and wrong as an explanation. It is not measuring how the
board is divided; it is measuring how many changes are committed per step. More regions
means more simultaneous winners, which means more chances for two of them to claim the same
unplaced meeting. Larger regions reduce the concurrency, not the coupling. Region size and
commit concurrency move together in that table, and the one-at-a-time column separates
them: hold concurrency at one and the size effect disappears.

The amendment to rule 4 in CLAUDE.md was inferred from that confound. The numbers actually
say "commit one change at a time." Both may be good advice; only the second was measured.

Solve rates barely move on the boards that were already failing: `wide` 87% to 88%, `huge`
10% to 14%, `dense` 2% to 2%. Their limit is still the single-cell proposer. Committing one
change at a time fixes a bookkeeping race; it does not make the search smarter.

### Open after this round

- [ ] Give each agent type a proposal budget proportional to its own score, rather than a
      fixed one. Two-line change.
- [x] ~~The budget control~~ — done, next section. The confound was real, the conclusion
      survived it, and result 1 above was wrong in the other direction.
- [ ] Agent types with a live model. The prompt already narrows to the type's measurements
      and legal actions, so `--castes act-only --proposer llm` is ready to run.
- [ ] Re-run the `wide`/`tall` comparison with one-at-a-time commits and a proposer that can
      actually solve them, to see whether any effect of board division survives.

## The budget control (2026-08-28)

Result 1 above was measured in steps, and steps are not a fair unit. Three agent types each
drawing `--proposals` candidates spend up to three times as much per region per step as the
single-type control. "Specialists are 2.6 times faster" could have been only
"twelve guesses beat four."

So: sweep the budget on both sides and compare on **proposals spent per solved run**, which
is budget-neutral by construction. `scaled`, coverage, 200 seeds, 500-step cap.

| version | draws per region per step | total proposals | median steps | proposals per solve |
|---|---|---|---|---|
| single type | 4 | 112,668 | 26 | 563 |
| single type | 8 | 159,432 | 19 | 797 |
| single type | 12 | 258,480 | 16 | 1,299 |
| single type | 16 | 261,392 | 15 | 1,307 |
| action-split only | 3 × 1 | 123,870 | 17 | 622 |
| action-split only | 3 × 2 | 125,842 | 10 | 629 |
| action-split only | 3 × 4 | 196,016 | 9 | 980 |
| full split | 3 × 1 | 39,396 | 18 | **197** |
| full split | 3 × 2 | 46,692 | 12 | **233** |
| full split | 3 × 4 | 74,156 | 10 | **371** |

**The confound was real.** The single-type control does trade budget for steps: 26, 19, 16,
15 as its draws go from 4 to 16. Reporting a step count without fixing the budget is partly
reporting the budget.

**The conclusion survives it.** The full split at 4 draws per type spends 34% fewer
proposals in total than the control (74,156 against 112,668) and still solves in 10 steps
against 26. It is spending less, not more. Against the budget-matched control (12 draws,
258,480 proposals, median 16) the split is 3.5 times cheaper and still faster. Even at one
draw per type, a third of the control's total spend, it beats the control on steps, 18
against 26.

**And result 1 was wrong.** Restricting the view was called worthless because view-split
and single-type both land on median 26. In steps that is true. In proposals spent it is
not:

| | proposals per solve | median steps |
|---|---|---|
| full split (view **and** actions) | 371 | 10 |
| action-split only | 980 | 9 |

Same steps, **2.6 times the work**. The per-type detail says why. In the full split, the
conflict-fixing type contributes 0.0% of applied changes on this board: `scaled` is sparse,
so double-bookings barely arise, and a type that cannot perceive anything else never crosses
its activation threshold and never proposes at all. In the action-split version all three
types read the full score, so all three wake up on every active region and spend 12 draws
where 8 would do.

Restricting what an agent can see does not make its proposals better. It keeps agents from
turning up to problems that are not theirs, which reduces total work without changing the
step count. Measuring only steps hides that entirely.

## How much of the board does the acceptance check need to see? (2026-08-28)

The lesson from the agent-type round was that whatever decides whether a change is good has
to judge it against the whole board as it stands right now. That has two independent parts,
and they had only ever been changed together:

- **the whole board** — how wide is the check's view? (`--gate-scope region|board`)
- **as it stands right now** — is it scored against the current board? (`--recheck fork|live`)

Run as a 2×2. `scaled`, coverage, random proposer, 200 seeds, 500-step cap.

| what the check scores | which board | solved | median steps | proposals/solve | raises a neighbour | raises the total |
|---|---|---|---|---|---|---|
| this region | start of step | 100% | 26 | 563 | 19.4% | 17.0% |
| this region | current | 100% | **7** | **404** | **0.0%** | **0.0%** |
| whole board | start of step | **18%** | 42 | 16,584 | 25.3% | 18.5% |
| whole board | current | **9%** | 6 | 37,558 | 0.0% | 0.0% |

### 1. Only the timing matters

A check that scores the **total board score** (the widest view available) still lets
**18.5% of applied changes raise the total board score**. It is scoring the exact quantity
it fails to protect. Widening the view cannot fix that, because the defect was never the
view: two changes are each scored correctly against a board that stops existing the moment
the first one lands.

So the lesson should have been: judge against the board as it stands right now. "The whole
board" was not the part that mattered.

### 2. Widening the view did not just fail to help, it broke the goal

Solve rate falls from 100% to 18%, and proposals per solve rise **29-fold**. The stalled
runs are diagnostic: median final score 10.0, with **zero duplicates and zero meetings
never placed**. They are frozen holding two double-bookings, with 98% of proposals rejected.

The cause is arithmetic. Under coverage, a region's unplaced-meetings term is
`min(unplaced anywhere, empty cells here)`. "Unplaced anywhere" is a single global fact
that every region counts separately. Measured on the `scaled` board:

```
clearing one meeting → its own region:  0.0 → 1.0   (+1)
                       whole board:     0.0 → 10.0  (+10)
```

One unplaced meeting costs 1 locally and 10 globally, because ten regions each notice it.
Now take the only repair for a double-booking: clear the offending cell. Locally that is
−5 on double-bookings and +1 on unplaced, a net −4, and it is accepted. Board-wide it is
−5 and **+10**, a net +5, and it is **rejected**. The wider check forbids the only change
that fixes the problem, so the board freezes with the conflicts still in it.

Committing one change at a time makes this *worse*, 18% to 9%, because it adds a second
rejection layer on top of a check that is already refusing the necessary change.

### 3. The prediction that follows, and it holds

If the damage comes from a shared term counted once per region, it should scale with the
**number of regions**, and it should only have an effect when repairs that un-place something are
actually needed.

| board | regions | people available | region check | whole-board check |
|---|---|---|---|---|
| huge | 2 | 30 | 10% | 11% |
| wide | 4 | 30 | 87% | 90% |
| medium | 6 | 10 | 100% | **63%** |
| tall | 10 | 30 | 100% | **72%** |
| scaled | 10 | 12 | 100% | **18%** |

Both factors appear. Two and four regions: no damage. Six and ten: real damage. The two
ten-region boards separate on the second factor: `tall` has 30 people so conflicts are
rare (72%), `scaled` has 12 so conflicts are constant and every repair is vetoed (18%).

### What this says about the design

Letting the check see everything is the strongest version of the argument against this
design, and it is worse than the local check at every size where the two differ. That is
evidence in favour of rule 4, not against it.

Adding up per-region scores does not produce a valid whole-board score. Any term the
regions share is counted once per region, so the total overcounts shared costs and rejects
the local repairs that incur them. A total is only a meaningful goal when the parts do not
share terms.

Local checking was never the weakness; stale checking was. The fix for stale checking costs
nothing: commit one change at a time. The fix for "not enough view" costs locality and
makes the system worse.

### Open after this round

- [x] ~~Vary the check's view~~ — done. The region is enough; wider is worse.
- [ ] The duplicate term is what makes the unplaced term shared. A coverage score where
      each meeting belongs to one region would make the board total a real sum. Would the
      whole-board check then match the region check exactly? Predicted yes.
- [x] ~~Demand-driven proposal budgets~~ — done, next section. Null result with a reason.

## Demand-driven proposal budgets: a null result, and why (2026-08-28)

Until now every active agent type sent the same number of attempts everywhere. Two
alternatives were added to `castes.allocate`:

- **share** — one fixed pool per region per step, divided between the eligible types in
  proportion to their scores. Conserves total effort exactly. Computing a share requires
  knowing the other types' scores, which is mildly central even though no agent decides
  anything.
- **response** — the standard response-threshold function, `p = s²/(s²+θ²)`. A type holds
  `--proposals` individuals, each decides independently based only on what it can measure,
  and the type sends `base × p` of them. It refers to no other type, and it can only ever
  send **fewer** than the flat allocation, so it cannot win by outspending the control.

`scaled`, coverage, 200 seeds. Nothing happened.

| allocation | solved | median steps | total proposals | proposals/solve |
|---|---|---|---|---|
| flat (control) | 100% | 10 | 74,156 | 371 |
| share | 100% | 10 | 74,328 | 372 |
| response | 100% | 10 | 73,414 | 367 |

### Why: the response curve was already saturated

Measuring what each type actually senses at the moment it becomes eligible, against the
0.5 threshold the curve was using:

```
placer   (84.9% of activations)
    stimulus  6.0 -> engages 99.3% -> sends 4/4   (471 times)
    stimulus  1.0 -> engages 80.0% -> sends 3/4   (894 times)
remover  (15.1% of activations)
    stimulus  3.0 -> engages 97.3% -> sends 4/4   (332 times)

71.4% of activations sit above 90% engagement.
```

The scores here are whole numbers times weights: unplaced counts are 1, 2, 3… times 1;
duplicates times 3; double-bookings times 5. So the smallest live stimulus is 1.0, already
twice the 0.5 threshold. There is no middle range. The value jumps from absent (0, filtered
out by the activation threshold) straight to twice the threshold.

A yes/no threshold at θ and a graded curve centred on θ are the same function when the
input can only take values that are multiples of 2θ. The activation threshold was already
doing everything a graded curve could do. The curve's midpoint had been defaulted to the
activation threshold, which conflated two different parameters; `--response-scale`
separates them.

### With the curve's midpoint inside the real range of values

| midpoint | median steps | proposals/solve |
|---|---|---|
| flat (control) | 10 | 371 |
| 1 | 11 | 353 |
| 2 | 13 | 300 |
| 3 | 15 | 296 |
| 6 | 16 | 209 |
| 12 | 18 | 197 |

Now it does something: a trade of steps against effort. Against the simplest alternative,
which is turning the flat budget down:

| | median steps | proposals/solve |
|---|---|---|
| flat, 4 per type | 10 | 371 |
| **flat, 2 per type** | **12** | **233** |
| flat, 1 per type | 18 | 197 |
| response, midpoint 2 | 13 | 300 |
| response, midpoint 6 | 16 | 209 |
| response, midpoint 12 | 18 | 197 |

A constant beats the demand-driven rule across the whole useful middle (12 steps for 233
against 13 steps for 300) and ties it at the cheap end. There is no setting where reacting
to demand is worth its cost.

### The reason

The value the allocator reads is the same one the activation threshold already filters on
and the acceptance check already scores. It is consulted at two points already:

```
threshold  ->  may this type act here at all?   (reads the score)
[allocate  ->  how hard should it try?]         (reads the same score)
check      ->  is the result kept?              (reads the same score)
```

A third reader of one number adds no information. It only redistributes effort along a
curve that a constant reaches more cheaply. A demand-driven rule would need something the
other two cannot see (cost, fatigue, a record of past success) to be more than an
expensive setting.

Kept in the tree rather than deleted: the code is small, the negative result is measured,
and the next person who thinks the group should allocate its own effort now has the
measurement and the reason.

## A reward the acceptance check cannot see (2026-08-28)

Every allocation rule so far failed for the same reason: it read the region score, which
the threshold already filters on and the check already scores. So the next attempt was to
find something nothing else in the loop can observe.

The check compares the score immediately before and immediately after a change. It cannot
know whether that change is *still there* five steps later. Whether a change survives is
invisible to it, and the overwrite counters said that is exactly what was being lost: 37%
of accepted changes land on a cell a different type wrote last.

`castes.Bandit` implements it within the rules rather than around them:

- **A stored value** — decayed win/loss counts per agent type.
- **Rewarded only on delayed, checked outcomes (rule 6)** — a win is not "the check
  approved it" and not a self-report. It is: `--bandit-settle` steps later, the cell has
  *not* been returned to the value it held before. That distinction matters. A remover
  clears a duplicate and a placer later puts a *different* meeting in the same cell; the
  remover's work stood, the cell only moved on. Only a real reversal counts as a loss.
- **Decay (rule 3)** — counts fade on `--bandit-half-life`, so a type that was useful early
  does not keep collecting credit late.
- **Probabilistic choice with built-in exploration (rule 7)** — the budget is split by
  Thompson sampling from each type's Beta posterior, never by its average. A type with no
  record has a flat Beta(1,1) and samples across the whole range, so exploration comes from
  the prior rather than from a tuned constant.

### The reward works. It learns a real difference.

200 seeds on `scaled`, coverage, shared acceptance check:

```
1203 changes judged | 898 survived, 305 reversed (25.4%)
  placer   survives 65.1%   (decayed 15.7 survived / 8.0 reversed)
  remover  survives 88.1%   (decayed  8.7 survived / 0.3 reversed)
```

That gap is real and invisible to the acceptance check, which approved every one of those
changes. Placers put meetings down that later get cleared; removers take duplicates out and
the removal stays.

### And it changes nothing when used to allocate effort

Working board (`scaled`, shared check). The flat budget is the comparator, because turning
a setting down is always available and costs nothing:

| allocation | median steps | proposals/solve |
|---|---|---|
| flat, 3 per type | 10 | 303 |
| flat, 2 per type | 12 | 233 |
| flat, 1 per type | 18 | 197 |
| reward-weighted share, group-wide | 10 | 385 |
| reward-weighted share, per region | 10 | 375 |
| reward-scaled absolute, group-wide | 11 | 340 |
| reward-scaled absolute, per region | 11 | **257** |

Interpolating the flat results to 11 steps gives about 268. The best reward-based version is
257, a roughly 4% difference, which on 200 seeds is negligible.

Broken board (`scaled`, per-type check, where the check is provably blind, 97% of changes
overwrite another type's work, and every type's own check says "improvement"). This is where
a survival-based reward should help most:

| allocation | solved | median steps | proposals/solve |
|---|---|---|---|
| flat, 4 per type (broken) | 25% | 274 | 81,316 |
| reward-weighted share (redistributes only) | 24% | 212 | 85,554 |
| reward-scaled absolute (can reduce the total) | 32% | 170 | 44,639 |
| **flat, 1 per type (no signal at all)** | **88%** | 179 | **3,130** |
| response, midpoint 6 (demand-weighted) | 93% | 136 | 4,048 |

Cutting the budget uniformly, with no information in it at all, takes the board from 25% to
88%. The reward-based rule, reading the one thing the check cannot see, reaches 32%.

### Why: the variable that governs this system

Measuring what each fix actually does to the board, over 40 seeds:

| version | changes landing per step | solved |
|---|---|---|
| reward-weighted share | 10.86 | 18% |
| flat 4 (broken) | 10.78 | 25% |
| reward-scaled absolute | 10.59 | 28% |
| reward-scaled absolute, per region | 9.89 | 48% |
| response, midpoint 6 | 7.97 | 98% |
| flat, 1 per type | 4.93 | 90% |
| **one change at a time** | 4.80 | **100%** |
| shared check (working board) | 4.30 | 100% |

Solve rate tracks **changes landing per step** and nothing else. The reversal *rate* stayed
near 43% across every rescued version: none of them removed the back-and-forth. They only
ran it more slowly, and more slowly was enough.

So four experiments were never four mechanisms. They were four ways of changing one number:

```
commit one at a time     exactly one change per step         -> 4.80/step, 100%
flat budget of 1         fewer draws, so fewer regions win   -> 4.93/step,  90%
response midpoint        reduce the type creating the churn  -> 7.97/step,  98%
reward-weighted share    redistribute; total unchanged       -> 10.9/step,  18%
```

This also explains the null. Cutting draws from 4 to 2 barely moves changes-per-step,
because under a per-type check the acceptance rate is 79%: the best of 2 draws is nearly as
likely to pass as the best of 4, so a region still produces a winner either way. **Changes
per step is governed by how many region-and-type pairs are eligible, not by how many
proposals they make.** A rule that only redistributes a fixed pool cannot change that number
at all, which is why it measures identical to the broken control.

The variable that governs this system is how many independent writers commit per step. Not
how many proposals they make, not which type makes them, and not how well-informed the
allocator is.

### Verdict

The reward is about 150 lines, satisfies every rule it touches, is tested, and demonstrably
learns something true that nothing else in the system can see. It is still not useful,
because allocating effort is not where this system's behaviour is decided. A mechanism can
be correct, well-grounded and informative and still be aimed at a variable that does not
move the outcome.

## The same reward, used to decide attendance, and beaten by a coin flip (2026-08-28)

The reward failed as a way of allocating effort for a structural reason: how many attempts
a type makes does not decide how many changes land, and changes-per-step is what governs
this system. The pause after a change is the mechanism that touches that number directly.
So instead of asking the reward how hard a type should try, ask it whether the type should
act here at all.

Three new uses of the same stored value, and because the previous four experiments all
turned out to be one throttle in different forms, the control was written first:

- **attendance** — a type acts in a region with probability equal to its sampled survival
  rate. Types whose work keeps getting reversed are absent.
- **pause length** — a type always acts, but its pause after a change is stretched by
  1/survival-rate.
- **coin flip** — the identical throttle with the information removed: act with a fixed
  probability, blind to everything. Any informed rule has to beat this at the same
  changes-per-step, or it is not a signal, only a setting.

`scaled`, coverage, per-type check (the broken board), 60 seeds:

| rule | solved | median steps | changes/step | proposals/solve |
|---|---|---|---|---|
| flat (broken control) | 28% | 280 | 10.74 | 70,726 |
| **survival-based attendance** | **93%** | 138 | 5.77 | 5,297 |
| survival-based pause length | 43% | 199 | 4.63 | 17,078 |
| coin flip, p=0.8 | **100%** | 64 | **6.38** | 2,588 |
| coin flip, p=0.65 | **100%** | 39 | 4.71 | **1,319** |
| coin flip, p=0.5 | 100% | 48 | 3.72 | 1,220 |

It works and it loses. Pointing the reward at attendance does what the theory predicted:
changes-per-step falls from 10.74 to 5.77 and the board is rescued, 28% to 93%. And a coin
flip at a *higher* changes-per-step (6.38 against 5.77) still beats it, 100% to 93%, for a
fifth of the proposals. Same on the working board: 309 proposals per solve against the coin
flip's 289.

The informed rule is not only no better than random. It is worse than random.

### Why: survival is close to the opposite of usefulness

Where the absences land, over 40 seeds:

| rule | type | share of all absences | share of the work done | survival rate |
|---|---|---|---|---|
| survival-based | placer | **90.3%** | 46.8% | 51.6% |
| survival-based | conflict-fixer | 4.7% | 16.1% | 90.6% |
| survival-based | remover | 5.0% | 37.1% | 95.0% |
| coin flip | placer | 61.8% | 50.9% | 57.1% |
| coin flip | conflict-fixer | 14.6% | 17.8% | 94.0% |
| coin flip | remover | 23.7% | 31.3% | 96.9% |

The coin flip spreads absence roughly in proportion to how much work each type does. The
survival-based rule puts **90% of all absences on the placer**, the only type that puts
meetings on the board.

And its survival score is correct. When one type adds and another removes, and they cycle,
the adder's changes are by construction the ones that get reversed. Survival faithfully
measures whether work lasts, which in this situation measures which side of the cycle you
are on, not whether you are worth having.

### Isolating it: the information, or the pattern it picks?

Reproduce the survival rule's attendance pattern using a coin flip with no information in
it at all:

| attendance pattern | solved | changes/step |
|---|---|---|
| uniform 0.65 (spread evenly) | **100%** | 4.71 |
| placer 0.35, others 1.0 | 45% | 5.38 |
| placer 0.20, others 1.0 | **23%** | **3.44** |
| remover 0.20, others 1.0 | **100%** | 5.30 |

Cutting the placer's attendance fails identically whether a reward chose it or a coin did, so the
pattern is what does the damage and the reward's only role was to pick it. Cutting the
remover's attendance by the same amount is harmless. Note the third row: 3.44 changes per step, **lower**
than the uniform version that solves 100%, and it fails at 23%.

### This corrects the changes-per-step statement

The earlier statement was that convergence tracks changes-per-step and nothing else. It
held across four experiments and is wrong as written. Corrected: changes-per-step is the
governing variable **when the reduction is applied evenly**. A reduction concentrated on
the type that supplies the work fails at a *lower* changes-per-step than spreading it out.
Independent, uninformed reduction is not a weak version of informed reduction; for breaking
up simultaneous changes it is the better mechanism, because it spreads absence out instead
of concentrating it.

### This is a measure that followed every rule and still measured the wrong thing

Rule 6 says reward only delayed, checked outcomes, never a self-report and never the
appearance of success. This reward obeys that exactly. It is not a self-report, it is not
the check's opinion; it is a delayed, decayed, physically verifiable fact about the shared
board: is the cell still the way I left it.

It is also, in the situation it was built for, close to the exact opposite of value.

Grounding a measure makes it accurate about what it measures. It does nothing to make what it
measures the thing you want. "Did my work survive" and "was my work worth doing" separate
completely as soon as another agent's job is to undo yours, and the more faithfully you
ground the first, the more confidently you deprive the second.

### Verdict

The reward stays: about 200 lines, tested, obeying every rule it touches, and now the
worked example in this repository of a correctly-built measure aimed at the wrong thing.
The coin-flip control stays permanently, as the comparison every future signal has to beat.

## Credit assignment: three rules, all beaten by the coin flip (2026-08-28)

The survival reward blamed whichever type supplied the work, because in a two-sided cycle
the adder's changes are the ones that get undone. The fix is credit assignment: tell apart
*"my change was reversed"* from *"my change was reversed by somebody who then made
progress."* Three rules, `--bandit-credit`:

| rule | the question it asks | what it knows that the check does not |
|---|---|---|
| `revert` | is the cell back to what it was? | that a change did not last |
| `progress` | same, but a reversal is **excused** if the region improved over the window | that being undone is not always failure |
| `marginal` | is the region better than an instant before I wrote, on the **full** score? | under a per-type check, the parts the proposing type cannot see |

`marginal` is a cheap form of a difference reward (Wolpert and Tumer's version), without
needing to simulate a counterfactual. It is also the only one that can blame a change that
is still in place, which is where its extra information is.

### Broken board (`scaled`, per-type check), 60 seeds

| rule | solved | median steps | changes/step | proposals/solve | placer's share of absences |
|---|---|---|---|---|---|
| flat (broken control) | 28% | 280 | 10.74 | 70,726 | — |
| `revert` | 93% | 138 | 5.77 | 5,297 | 90.7% |
| `progress` | 93% | 110 | 6.43 | 5,425 | 88.3% |
| `marginal` | **100%** | 77 | 4.03 | 1,937 | 81.5% |
| coin flip p=0.65 | **100%** | **39** | 4.71 | **1,319** | 61.9% |
| coin flip p=0.5 | **100%** | 48 | 3.72 | 1,220 | 63.4% |

**The literal distinction does nothing.** `progress` fired 4,160 times over 60 seeds (a
quarter of all verdicts, not a rare case) and moved the solve rate from 93% to 93%.
Excusing reversals changes who gets blamed by 2 percentage points and changes nothing else.

**The difference reward works.** `marginal` takes the broken board to 100% and cuts cost
2.7-fold against `revert`. It is the first informed rule here that fixed something the
simpler rule could not.

**And it still loses.** At a *lower* changes-per-step (4.03 against 4.71) it is twice as
slow (77 steps against 39) and half again as expensive (1,937 against 1,319).

### Working board, with the control's whole range swept

Comparing one tuned rule against one arbitrary control setting is how a false win gets
produced, so: 120 seeds, coin flip swept across its probability.

| rule | median steps | changes/step | proposals/solve |
|---|---|---|---|
| coin flip p=0.7 | 10 | 2.77 | 274 |
| coin flip p=0.6 | 11 | 2.47 | 258 |
| coin flip p=0.5 | 12 | 2.06 | 244 |
| coin flip p=0.4 | 13 | 1.73 | **227** |
| `marginal`, group-wide | 10 | 2.70 | 259 |
| `marginal`, per region | 11 | 2.16 | 283 |

`marginal` at 259 proposals and 10 steps sits on the line between p=0.6 (258 at 11 steps)
and p=0.7 (274 at 10). The per-region version is worse than the coin flip at the same step
count. There is no setting where having information beats having none.

### Six informed rules, no wins, and the reason

Every one of these consumed a real signal:

```
share, by demand                      no effect
response, attendance by demand        no effect (rescues; so does a constant)
allocate by survival                  no effect (cannot change changes-per-step)
reduce total by survival              worse than random
attendance by survival                WORSE than random
attendance by difference reward       ties random
```

The signals are not bad. `marginal` demonstrably carries information the check cannot have,
and there is a test asserting it. The problem is that **the job does not need information.**

What the throttle does is stop changes landing at the same moment. The failure is not that
the wrong type is writing. The acceptance check already decides that, correctly, on
everything it can see. The failure is that too many writers commit against the same
out-of-date board at once. That is a crowding problem, and the right mechanism for
breaking up crowding is randomness. Any informed rule necessarily makes the reduction
*less* even, because it concentrates absence on whoever scores worst.

Credit assignment answers who is good. This system has no unanswered question about who is
good; the acceptance check answers it every step. It has a question about how many act at
once, and knowing who deserves what will not answer it.

Before building a signal, check whether the failure is about choosing wrong or about too
much happening at once. If it is the second, the correct mechanism is a coin, and a better
signal makes it worse.

The cheapest fix to the crowding problem is still the one found by accident four
experiments earlier: commit one change at a time. 100% at 4.80 changes per step, with no
signal, no stored values and no tuning parameter.

## The real difference reward: the prediction was wrong, the conclusion held (2026-08-28)

Recorded prediction from the section above: *"Expensive, and the crowding argument predicts
it changes nothing."* Wrong, and worth recording as wrong.

`--bandit-credit difference` keeps a **shadow board** for every pending change (the board
as it would be if that one change had never landed) and replays every *later* change into
it. At settling time it compares the two for that region. This is the real version of the
difference reward rather than an approximation: the same history, minus one action. It is
the only rule here that isolates a single change's contribution; `marginal` credits every
type in a region for a region its neighbours may have fixed.

The case it can newly express is **neutral**. A change that was undone, or that somebody
else would have made anyway, scores exactly zero: no evidence either way. Under `revert`
every one of those counted as a loss, and about **39%** of all changes fall in that group.
That is exactly the population that made `revert` an inverse of value.

### Much the best informed rule so far, and still beaten

Broken board (`scaled`, per-type check). 180 seeds for the close versions, 60 for the rest:

| rule | solved | median steps | 90th percentile | proposals/solve | placer's share of absences |
|---|---|---|---|---|---|
| flat (broken control) | 28% | 280 | — | 70,726 | — |
| `revert` | 93% | 138 | — | 5,297 | 91% |
| `marginal` | 100% | 77 | — | 1,937 | 81% |
| `difference`, group-wide | 100% | 57 | — | 2,079 | 73% |
| **`difference`, per region** | **100%** | 52 | 112 | **1,525** | **69%** |
| coin flip p=0.6 | 100% | 46 | 83 | 1,292 | 62% |
| coin flip p=0.5 | 100% | 47 | 90 | 1,128 | 63% |
| coin flip p=0.4 | 100% | 53 | 94 | **941** | 65% |

A 3.5-fold improvement on `revert`, and the share of absences falling on the placer drops
from 91% to 69%. And it is still beaten: p=0.5 is both faster (47 against 52) and cheaper
(1,128 against 1,525); p=0.4 matches its speed for 38% less; and its 90th-percentile tail is
worse than every coin-flip setting, 112 against 83–94.

Working board, 120 seeds: `difference` reaches median 9 at 269 proposals per solve, against
the coin flip's best of median 10 at 274. That is a tie, not a win.

### How it loses is the result

Ordering the credit rules from crudest to most principled:

| rule | placer's share of absences | proposals/solve |
|---|---|---|
| `revert` | 91% | 5,297 |
| `marginal` | 81% | 1,937 |
| `difference`, group-wide | 73% | 2,079 |
| `difference`, per region | 69% | 1,525 |
| **coin flip** | **62%** | **1,128** |

Both columns move together and converge on the same place. As the credit assignment gets
better, its attendance pattern gets more even and its cost falls toward the coin flip's. It
approaches from above and does not cross.

That is not a coincidence or a tuning failure. A throttle exists to stop changes landing
simultaneously, so the ideal reduction is even and independent. Every credit rule is a
biased estimate of who should be absent, and that bias is the only thing separating it from
the even rule, so the better the estimate gets, the closer it comes to being a coin, and
the best it can do is become indistinguishable from one.

So the crowding argument survives in a stronger form than it was first stated. It did not
predict "no improvement"; that prediction was wrong, and a better reward produced a large
real gain. What it correctly predicts is the **ceiling**: informed reduction approaches even
reduction from below, because evenness is the goal rather than only a baseline.

### Cost

`difference` keeps a full board copy per pending change and replays every commit into all of
them. On `scaled` with `--bandit-settle 3` that is about 30 live copies of 60 cells, cheap
here, and proportional to pending changes times commits in general. The most expensive
code in the repository, built to reach a tie.

## Giving each meeting a home region (2026-08-28)

Two earlier claims (that cross-region damage was a commit-order bug, and that the
whole-board check collapsed because the unplaced-meetings term is shared across regions)
were both argued from measurements on a score that had the problem built into it.
`--signal owned` removes it.

Each meeting is given a **home region**, read off the known-good schedule so the known
answer stays reachable. Then every part of the score reads only its own region's cells:

```
unplaced   meetings belonging to this region that are not placed here,
           capped by this region's empty cells
duplicates extra copies of anything sitting in this region
foreign    cells here holding a meeting that belongs elsewhere        <- new
conflicts  attendee clashes inside this region                        (already local)
```

The `foreign` term is what keeps it correct. Without it, parking a neighbour's meeting here
fills a cell, lowers the empty-cell count, caps the unplaced term lower and reads as an
improvement. It is charged for instead, and it is still strictly local.

The total is now a real sum of independent parts, so a whole-board check and a
per-region check must agree. `scaled`, 200 seeds, 500-step cap, old commit order:

| score | check sees | solved | median steps | accepted | raises a neighbour | raises the total |
|---|---|---|---|---|---|---|
| `owned` | one region | 100% | 21 | 6% | **0.0%** | **0.0%** |
| `owned` | **whole board** | **100%** | **21** | **6%** | **0.0%** | **0.0%** |
| `coverage` | one region | 100% | 26 | 12% | 19.4% | 17.0% |
| `coverage` | **whole board** | **18%** | 42 | 2% | 25.3% | 18.5% |

Identical on every column, as predicted, and the damage is zero even with the old commit
order: a race between simultaneous changes cannot produce cross-region damage when there
is no cross-region term to damage. The coverage rows reproduce the collapse.

So the two claims separate and both survive:

1. Coverage's cross-region damage was a commit race. Committing one change at a time drives
   it to 0.0% while leaving the score alone.
2. The whole-board check's collapse was the shared term. Giving meetings a home drives it to
   0.0% while leaving the commit order alone. Remove the sharing and the wider check stops
   being a different, worse goal and becomes literally the same one.

The cost is why this is a diagnostic rather than a recommendation: the acceptance rate
halves, 12% to 6%, because ownership makes most previously legal changes illegal. It gains
exact independence between regions by shrinking the set of available answers.

## A live model on the toy board (2026-08-28)

Every result above used a uniformly random proposer. The standing prediction was that a
stronger proposer would make the **occupancy** version worse, not better: that a better
generator is only safe to the extent the checker is correct. Toy board, Haiku 4.5, 25 seeds
per model version against the 200-seed random controls. 490 API calls, about 35 minutes.

| score | commit order | proposer | solved | median steps | 90th pct | wrong at zero | accepted | raises a neighbour |
|---|---|---|---|---|---|---|---|---|
| occupancy | all at once | random | 100% | 6 | 10 | **100%** | 28% | 0.0% |
| occupancy | all at once | **Haiku** | 100% | **4** | **5** | **100%** | 33% | 0.0% |
| coverage | all at once | random | 100% | **4** | 9 | 0% | 34% | 28.8% |
| coverage | all at once | **Haiku** | 100% | **10** | 16 | 0% | **44%** | **45.9%** |
| coverage | one at a time | random | 100% | **1** | 3 | 0% | 50% | 0.0% |
| coverage | one at a time | **Haiku** | 100% | 2 | 3 | 0% | **57%** | 0.0% |

### 1. The prediction holds: the model reaches a wrong answer faster

Median 6 to 4, and the separation is clearer than the medians suggest: the model's **worst**
run (5 steps) beats random's 90th percentile (10). The invalid rate stays at 100%: every
solve on both versions has a duplicated meeting. So the better proposer did not find the
flaw *more often*; it found it sooner and more reliably. A better generator moved the
correctness of the result by nothing, because correctness was never the generator's job.

This is the third time the same thing has appeared here: splitting agent types also halved
the time to a wrong answer, 6 steps to 3. It is now measured with a real model rather than
argued from a substitute.

### 2. The surprise: on the working score the model is 2.5 times slower than random

Median 4 to 10, while its acceptance rate goes **up**, 34% to 44%. It proposes
better-than-random changes and converges worse.

The damage column explains it: **45.9% against 28.8%.** The model's accepted changes harm
other regions far more often than random ones do.

### 3. Why

Prediction recorded before the run: the model is slower because its proposals are less
varied, so different regions independently choose the same obvious change and collide.
Under coverage, a region that sees "meeting 3 is unplaced anywhere" and has an empty cell
has one obvious change to make. Every region reasoning competently from a similar local
view picks it. Commit them all against the same start-of-step board and you get the
duplicate race.

Random proposals do not do this. They are uncorrelated across regions by construction,
which is not a weakness a better proposer overcomes, it is a property a better proposer
removes.

The test: commit one change at a time, which removes exactly that collision and nothing
else.

```
model, coverage, all at once     median 10 steps   damage 45.9%
model, coverage, one at a time   median  2 steps   damage  0.0%
```

A **fivefold speedup** from a change that touches no score, no prompt and no model. The
entire disadvantage was the commit race. Against random's median of 1 the model is now
within one step, with a better tail (worst case 4 against 6) and a higher acceptance rate
(57% against 50%).

A stronger proposer makes the crowding problem worse. Independent agents that reason well
from similar local information reason alike, and simultaneous commits cannot absorb that.
The random proposer was uncorrelated by accident; competence correlates.

So the order matters: fix the commit order **before** improving the proposer, or the
improvement shows up as a regression and gets blamed on the model. On this board it would
have read as "the model is 2.5 times worse than random guessing": true, reproducible, and
completely misleading.

### Caveats

- 25 seeds per model version against 200-seed random controls. The two large separations
  (median 4 against 10, and 10 against 2 under one-at-a-time commits) are well outside
  plausible noise at that sample size. The 6-against-4 occupancy gap is smaller and rests
  on the 90th-percentile and worst-case separation rather than the medians alone.
- One model, one small board. "Stronger proposer" is demonstrated against uniform random,
  not across a range of model capability.
- Toy is 8 cells. The correlation effect should get worse with more regions, since more
  simultaneous writers means more chances to collide. Untested.

### Open

- [ ] Random, then Haiku, then a larger model, on the same two scores. Predicted: time to a
      wrong answer on occupancy falls steadily, and cross-region damage under all-at-once
      commits rises steadily. If both hold, "a better generator is only safe to the extent
      the checker is correct" has a dose-response curve behind it rather than one point.
- [ ] The same pair on `scaled` (10 regions), to check whether the correlation cost grows
      with region count.

## Backing up: a fair comparison against a coordinator (2026-08-29)

Everything above was measured without ever running a version with a coordinator, so nothing
in this notebook was evidence about whether having one is better or worse. Three of the
most important results (the commit race, the coin-flip result, the correlated-proposer cost)
are descriptions of problems a coordinator does not have. They are the cost of not having
one, and they were being read as insights about the design.

`arena.py` is a clean-room comparison. It imports nothing from `castes.py` or the tuned
parts of `harness.py`, because every mechanism in those was shaped by this board and would
bias the comparison.

**Fairness is structural rather than asserted.** Both versions run *the same loop function*.
Same threshold, same pause, same one-change-per-region, same one-at-a-time commit with
re-checking, same random proposer, same shared proposal budget per step. Exactly two things
differ, and they are what having a coordinator means: who pays to look, and what counts as
better. Cost is counted in **cells inspected** and **proposals evaluated** rather than steps,
because steps favour the parallel version by construction.

### Two of my own bugs first, both of which would have looked like findings

1. **The coordinator was given an inner loop with no pause**, so it descended into a local
   minimum and solved 10% of boards with full sight, while the paused agents escaped.
2. **The coordinator was given the sum of region scores as its goal.** That sum is the
   broken whole-board goal identified earlier: it counts "meeting M is unplaced" once per
   region and rejects the only repair for a double-booking. It still solved 10%.

Both would have been published as "having a coordinator fails on this problem." Both were
the coordinator being handicapped by the *agents'* decomposition. The rule: when the new
version loses, check the harness before the design, and check hardest when the result
agrees with what you hoped.

Fixed: the coordinator optimises the real goal directly (every meeting once, no conflicts,
counted once) against a picture of the board that is exact where it has just looked and
out of date elsewhere. That is a coordinator working as it should.

### The result: with full sight the two are indistinguishable

60 seeds, coverage score, random proposer, 24 proposals per step shared.

| board | version | solved | steps | cells inspected | proposals | changes |
|---|---|---|---|---|---|---|
| toy (8 cells) | no coordinator | 100% | 2 | 10 | 48 | 4 |
| toy | coordinator, full sight | 100% | 2 | 16 | 48 | 4 |
| medium (24) | no coordinator | 100% | 5 | 84 | 112 | 10 |
| medium | coordinator, full sight | 100% | 5 | 120 | 112 | 10 |
| scaled (60) | no coordinator | 98% | 11 | 552 | 237 | 20 |
| scaled | coordinator, full sight | 100% | 12 | 690 | 240 | 20 |
| dense (24) | no coordinator | 3% | 27 | 534 | 612 | 20 |
| dense | coordinator, full sight | 2% | 34 | 816 | 816 | 20 |

Identical steps, proposals and changes. The coordinator pays more to look. On
`dense`, where the search is hard, both fail equally, because the limit there is
the proposer, which both versions share.

The coordinator *can* trade observation for time in a way the agents cannot: at 10% sight on
`scaled` it inspects 138 cells against the agents' 552, at the cost of 23 steps instead of
11 and 2.3 times the proposals. That is a real and exclusive capability. It is not a win.

### How much it can see was the wrong variable

The recorded prediction was that the coordinator wins wherever it can hold the whole board,
and that the two cross somewhere below full sight. Wrong on the first half: it does not win
at full sight, so restricting its sight cannot reveal a crossing that was never there.

The reason: the coordinator's advantage is in *choosing*, and choosing is not the limit
here. With a random proposer the limit is *generating* a good change, not picking among
them, and both versions generate identically. On top of that, the coverage score is nearly
independent between regions, so a per-region score already approximates the whole-board goal
almost exactly. There is nothing left for a wider view to add.

### Nor does adding a cost that spans regions, if the agents can see that far

Second attempt: a turnaround cost for reusing a room in adjacent slots, which no single
region's own cells reveal. Agents get a bounded look at the adjacent cell per room and are
charged for it. `medium`, 60 seeds:

| coupling weight | version | solved | steps | cells inspected | proposals |
|---|---|---|---|---|---|
| 0 | no coordinator | 100% | 5 | 84 | 112 |
| 0 | coordinator, full sight | 100% | 5 | 120 | 112 |
| 1, 3, 8 | no coordinator | 95% | 9 | 540 | 204 |
| 1, 3, 8 | coordinator, full sight | 93% | 8 | 180 | 172 |

Still a tie. The three weights give identical results because single-cell changes make the
*sign* of the improvement decisive: any positive weight turns the turnaround cost into a
hard requirement, and the magnitude rarely flips a decision. Verified that the setting
propagates.

The useful part: an agent whose view reaches as far as the coupling does absorbs the
coupling. Range-1 coupling with a range-1 look gives a coordinator no advantage. So the
distinguishing variable is not whether regions affect each other, but whether they affect
each other **further than the agents can see**, or whether the cost is global,
like a whole-board total, which no local view can evaluate at any range.

### The tension this exposes

Rule 4 requires that a region's score depend only on that region, and the amendment says to
re-cut regions until interactions fall inside one. Follow that and you have built a problem
where regions barely affect each other.

That is exactly the situation in which a coordinator has nothing to add, and also exactly
the situation in which not having one costs nothing. So this design cannot win on solution
quality in the conditions it requires. If it has a case, it rests on the things never
measured: cost of observation at scale, tolerance of agent failure, auditability, and
problems no single agent can hold at all.

### Caveats

- 60 seeds, one problem family, one score, a random proposer. "Indistinguishable" means
  indistinguishable here; three boards at three sizes agreeing is suggestive, not general.
- The coordinator is a single greedy agent with perfect memory of what it inspected. A
  coordinator that plans several steps ahead, or decomposes the task, was not modelled —
  though on `dense` the limit is the proposer, which no planner fixes.
- Steps are not wall-clock. The agents' inspections happen in parallel and the coordinator's
  do not, so on a real clock the tie on steps favours the agents by however much parallelism
  is actually available.

## Three experiments that could tell the designs apart (2026-08-29)

Three experiments were named as the ones that could tell the designs apart. All three run.
`arena.py`, one loop function, both versions.

### A. Unreliable agents

The claim was that the system keeps working when any one agent fails. The comparison applies
the same per-agent hazard to one agent or to many.

**Temporary absence** (agent missing this step, back later), `medium`, 120 seeds:

| per-agent absence rate | no coordinator, steps | coordinator, steps |
|---|---|---|
| 0% | 5 | 5 |
| 40% | 6 | 7 |
| 60% | 8 | 12 |
| 80% | **13** | **21** |

A real advantage, and the first one measured in this project. When 80% of agents are missing
the remaining 20% still make progress; when the coordinator is missing, nothing happens.

**Permanent failure**, `scaled`, 100 seeds. This is where the claim fails:

| per-agent failure rate/step | agents, not replaced | agents, **replaced** | coordinator, no standby | coordinator, **standby** |
|---|---|---|---|---|
| 3% | 79% | **100%** | 70% | **100%** |
| 6% | 51% | **100%** | 48% | **100%** |
| 12% | 15% | **100%** | 23% | **100%** |

Two things, both against the project.

First, **without replacement the two designs degrade together** (79 against 70, 51 against
48) and at the highest failure rate the coordinator does better, 23% against 15%. A failed
agent leaves its region with nobody to work on it; a failed coordinator stops everything but
leaves nothing permanently unowned.

Second, **with replacement both are perfect.** The first version of this experiment gave the
coordinator a standby and left failed agents unreplaced, producing a 100%-against-15%
result in the coordinator's favour. That was biased: the project's own text says agents are
small, interchangeable and replaceable. Allowing both sides what the design already claims,
it is a tie.

Fault tolerance here is not a property of the design. It is a property of whether redundancy
was built in. A single point of failure is a design choice, not a consequence of having a
coordinator, and having many agents is not redundancy if each one owns a region no other
agent can take over.

The one remaining asymmetry is real but small: a replaced coordinator costs 2–3 extra steps
rebuilding its picture of the board, and a replaced agent costs nothing because it holds no
state. That is an argument for statelessness, which a coordinator can also adopt.

### B. A whole-board constraint: prediction wrong, and this one is a real win

"At most K distinct rooms may be used across the entire board." No region can compute that
from its own cells at any range. Recorded prediction: *the coordinator wins outright, and
the agents cannot represent the constraint without global state that amounts to a
coordinator anyway.*

Wrong. The agents read it as **one published number**, charged one cell of observation.

> **Corrected 2026-08-29 — see "A ladder of whole-board constraints" below.** This is not
> what the code did. A worker called `room_penalty` on the whole forked board: a
> counterfactual oracle over all 60 cells, billed as one cell. A true one-number trace
> solves **0%** of boards, at every setting tried and even when a global observer
> republishes it every tick. The real trace for this rung is one in-use bit per room: 6
> bits, still small, but Theta(rooms) rather than 1, and it must name every room.
`scaled`, 100 seeds:

| room budget | no coordinator: solved / steps / cells | coordinator: solved / steps / cells |
|---|---|---|
| 6 of 6 | 99% / 11 / 637 | 100% / 12 / 720 |
| 5 of 6 | 100% / 14 / 847 | 100% / 13 / 780 |
| 4 of 6 | 100% / 19 / 1197 | 100% / 20 / 1200 |
| 3 of 6 | **100%** / 29 / 1897 | 98% / 31 / 1860 |

Indistinguishable, and at the tightest budget the agents are marginally ahead. A single
shared number carried the entire whole-board constraint.

**A whole-board constraint needs a shared value, not an agent that can see everything.**
This is the design's central claim stated precisely, and it is the one place in this project
where it has been tested against the alternative and held. It is also a cheap mechanism: a
handful of bits, no messages, no planner.

> **Corrected 2026-08-29.** "One number" was wrong; see above. The claim that survives is
> narrower and better specified: a whole-board constraint needs a published value indexed
> by *every entity the constraint ranges over*. Naming five of six rooms gets 58%, not 83%.

### C. A board too big for one agent to hold: 600 cells, same answer as 60

`big`: 100 meetings, 20 rooms, 30 slots. A coordinator on a realistic budget can only ever
see a slice, so its picture of the rest is permanently out of date. 40 seeds:

| version | solved | steps | cells inspected | proposals |
|---|---|---|---|---|
| no coordinator (each sees 20 of 600) | 100% | **17** | 8,220 | 904 |
| coordinator, sees 3% | 100% | 106 | **2,110** | 6,330 |
| coordinator, sees 20% | 100% | 26 | 3,120 | 1,560 |
| coordinator, sees 50% | 100% | **17** | 5,100 | 1,020 |
| coordinator, sees 100% | 100% | **17** | 10,200 | 916 |

A tenfold larger board and the picture is unchanged: a tie on steps and proposals at full
sight, with the coordinator paying 24% more to observe. A permanently out-of-date picture
costs it nothing, because when regions barely affect each other, what is happening far away
does not matter.

The coordinator keeps one capability the agents do not have: it can trade observation
against time: four times cheaper observation for six times the steps. The agents sit at one
fixed point and cannot move along that trade-off. That is the only advantage for having a
coordinator found anywhere in this project.

### Where this leaves the project

Defensible, after four experiments and a fair comparison:

- **On solution quality, at every size tested from 8 to 600 cells, with and without agent
  failures: indistinguishable.** No crossing point exists on this problem family.
- **Fault tolerance is a tie** once both sides may replace a failed agent. The claim that
  this design survives failure better is not supported.
- **Two narrow real advantages for having no coordinator:** it degrades more gently when
  agents are *temporarily* missing (13 steps against 21 at 80% absence), and replacement is
  free because agents hold no state.
- **One real advantage for having a coordinator:** it can trade observation for time, or
  time for observation.
- **One real win, and it is the design's central claim:** a whole-board constraint needs
  a shared value, not an agent that sees everything. (How big that value has to be was
  measured later and is not one number; see the ladder section.)

Not defensible, and removed from CLAUDE.md: that this beats a coordinator, and that it
survives failures better.

### Caveats

- One problem family throughout: meeting scheduling built backwards from a known-good
  answer, with regions that barely affect each other. Every result is conditional on that,
  and rule 4 requires it.
- The coordinator is a single greedy agent with perfect memory of what it inspected. A
  coordinator that plans several steps ahead, or reasons about the whole board at once, was
  not modelled.
- Failure is modelled as an independent per-agent hazard. Correlated failure, the kind that
  actually happens, would probably favour the version without a coordinator, and was not
  tested.

## A ladder of whole-board constraints: how big must the published trace be? (2026-08-29)

The one win in this project is that a whole-board constraint ("at most K distinct rooms
across the board") was met by agents reading a published number, matching a coordinator
with full sight. This asks how far that goes: build a ladder of whole-board constraints of
increasing structure, and for each, find the **smallest published trace** that lets local
agents match the coordinator. The trace size is the measurement.

The ladder, chosen so that each rung's *sufficient statistic* is provably larger than the
last, and so that the planted schedule satisfies every rung by construction (feasibility is
a fact, not a hope):

| rung | constraint | exact sufficient statistic |
|---|---|---|
| 1 count | at most K distinct rooms used board-wide | one capped count per room, Θ(R) |
| 2 membership | each person's meetings within at most Q distinct rooms | Θ(P·R) |
| 3 pairwise | listed meeting pairs may not share a room | Θ(M·R) |
| 4 assignment | each room's occupied slots must be contiguous | the whole occupancy layer, Θ(R·S) |

Trace size is reported in **bits**, not "numbers". Measuring in numbers is gameable (a set
of R rooms packs into "one number") and the previous claim of "one published number" is an
instance of exactly that error.

### Predictions, recorded before running

Aidan's: the trace grows with constraint complexity and at some rung equals the whole board,
at which point the design is effectively a coordinator. Locating that rung is the result.

Mine, which differs on where and why:

1. **Rung 1's "one published number" will not survive a correct re-run.** The current code
   lets a worker call `room_penalty` on the *forked whole board*, a counterfactual oracle
   over all 60 cells, not a published scalar. The correct trace is one capped count per room,
   Θ(R): ~10 bits on a 60-cell board. Still tiny, still a win, but it is Θ(rooms), not 1,
   and with a true 1-scalar trace I expect the agents to fall behind at tight K, because
   a bare count cannot tell an agent whether its own removal is what frees a room.

2. **The empirical minimum will sit far below the sufficient statistic wherever it works at
   all.** The acceptance check only needs the *sign* of the delta to be right most of the
   time, not its value, the same reason coupling weights 1, 3 and 8 gave identical results.
   So a lossy trace should tie.

3. **The collapse is at rung 3, not rung 2.** The governing variable is not complexity but
   whether the constraint decomposes into a sum of independent per-entity penalties that an
   agent can name from its own region. Rungs 1 and 2 do (per room, per person). Rung 3 does
   not: the penalty depends on the joint identity of two placements, so no per-entity
   summary is a sufficient statistic. I predict rung 2 ties on a Θ(P) trace, far below its
   Θ(P·R) statistic, and rung 3 needs something at or above the board.

4. **Rung 4 collapses to the whole occupancy layer**, but with a twist worth checking: a
   3-scalar-per-room summary (first, last, count of occupied slots) is *exact while a room
   is contiguous* and lossy only when it is not. So a tiny trace should be sufficient near
   the feasible set and insufficient during search. If the search spends most of its time
   feasible, the small trace will tie anyway.

The most likely way to be wrong here: conclude "the trace must be big" when the real cause is
that the constraint made the board unsolvable for *both* arms. Every rung is calibrated
first against the coordinator at full sight; a rung both arms fail is reported as
uninformative, not as a finding.

### What the harness had to be fixed for first

The old experiment did not publish a number. A worker evaluating a move called
`room_penalty` on the **whole forked board** (a counterfactual oracle over all 60 cells,
answering "what would the board-wide room count be if I did this?") and was charged one
cell of observation for it. Every rung below therefore enforces one rule: a worker's
constraint term is a function of the published trace and its own region, and of nothing
else. The old behaviour is kept as a level named `oracle`, sized correctly at the whole
board, so the historical numbers still reproduce (they do, exactly: 100%/97%, 26 and 31
steps, 518 and 626 proposals) and their real cost is now visible: 15,906 cells inspected
rather than 1,687.

Three checks make that rule more than an intention, and they live in `test_ladder.py`:

- **Tamper.** Every trace level is run again with the board argument replaced by noise.
  Every level is bit-identical; `oracle` drops from 100% to 0%, which is what proves the
  check has any power. A version of this test that exempted `oracle` passed while proving
  nothing.
- **Maintenance.** The trace starts as an empty board (the same public knowledge the
  coordinator's belief starts from) and is thereafter updated only by writers folding in
  the single cell each one changed. Nothing rescans the board. Whether the maintained
  trace still matches a recomputation is measured every tick, not assumed.
- **Binding.** With nothing published, every rung solves **0%**. No rung is decorative.

One correction inside the correction: the drift check first compared `repr()`, which made
a set that had been added to and discarded from look different from an identical set built
fresh. That reported a drift on the 600-cell board that was not there. It compares by value
now. It would have been published as "this trace cannot be maintained at scale".

### The ladder, and the two different answers it gives

`scaled`, 100 seeds, board = 60 cells = 264 bits. Trace sizes in bits, because "one
number" is exactly the accounting error being corrected: a set of six rooms packs into
one integer.

| rung | smallest trace that ties the coordinator | bits | % board | solved |
|---|---|---|---|---|
| 1 count | one in-use bit per **room** | **6** | 2.3% | 100% vs 98% |
| 2 membership | one bit per **person × room** | **72** | 27% | 84% vs 94% |
| 3 pairwise | one room index per **meeting** | **56** | 21% | 89% vs 93% |
| 4 assignment | one occupancy bit per **room × slot** | **60** | 23% | 91% vs 95% |

At 400 seeds all four gaps vanish: z = 0.00, 0.77, 0.66, 0.26, every one inside the
95% interval. **No rung is won by the coordinator, and no rung's trace approaches the
board.** Both recorded predictions are wrong as stated: mine that pairwise would collapse,
Aidan's that some rung would need the whole board.

But that is only true if a trace may be *published* without anyone being able to *keep it*.
Every trace in that table is a set of bits or capped counts, and none of them can be
maintained by the writers: a worker that removes a booking cannot tell whether it removed
the last one, so it can never clear a bit it once set. Capped counts fail the same way: a
writer that sees "two or more" cannot decrement out of the cap. Demanding that the writers
keep the trace current, with no global scan anywhere, gives the second answer:

| rung | smallest trace the **writers can keep** | bits | % board |
|---|---|---|---|
| 1 count | uncapped count per room | 21 | 8% |
| 2 membership | uncapped count per person × room | 249 | **95%** |
| 3 pairwise | uncapped count per meeting × room | 415 | **158%** |
| 4 assignment | occupancy bit per room × slot | 60 | 23% |

**That is the rung Aidan predicted, and it is rung 2.** Set membership already costs
essentially the whole board, and pairwise costs more than the board holds. On the 600-cell
board the same trace sizes are 2.5%, 99%, 248% and 15% of the board; the collapse is not
an artifact of a small board, it gets worse. (`count`, `pair` and `assign` were run there;
the `member` figure is the size of its statistic, not a solve rate.)

### The ladder is not monotone, and that is the main result

Rung 4 (the board-spanning assignment, the one that was supposed to be the top of the
ladder) is the **cheapest** of the last three, at 23% and fully maintainable, while the
pairwise rung is the most expensive at 158%. Complexity is not what sets the cost. What sets it
is whether the trace's entries are **owned by a single cell**:

- Contiguity is indexed by (room, slot), which *is* the board's own index. Every entry has
  exactly one writer, who knows its value exactly, so each entry is one bit and stays
  correct forever. The trace is the board projected onto occupancy, and that projection is
  cheap and self-maintaining.
- Pairwise is indexed by (meeting, room), which no cell owns. Any number of cells can
  contribute to one entry, so the entry must be a counter, at log2(slots+1) bits instead of
  1, and there are meetings × rooms of them.

So the question "how much shared state does a group of local agents need" has a more specific
answer than a size: **a trace is cheap exactly when its index set is the board's own, and
expensive when it is a derived index that many cells write into.** A count over rooms is
cheap because rooms are few. A relation over meeting pairs is expensive because the relation is
not something any cell owns.

### The requirement is coverage, not volume

Publishing *part* of the support and guessing the rest fails, and fails badly. Naming J
of the entities the constraint ranges over, everything else guessed from an aggregate:

| named | rung 1 (of 6 rooms) | rung 2 (of 12 people) | rung 3 (of 20 meetings) | rung 4 (of 6 rooms) |
|---|---|---|---|---|
| half | 7% | 0% | 1% | 0% |
| all but two | 23% | 39% | 48% | 0% |
| all but one | 58% | 84% | 69% | 7% |
| all | **100%** | **84%** | **89%** | **91%** |

A trace that covers 5 of 6 rooms is not 83% as good; it is 58%. The one-number level is the
J=0 end of that same curve and it never leaves 0%, including when a global observer
republishes it, perfectly current, every tick (`--refresh`), and at every setting of the
coefficient controlling how hard a worker prices what it cannot see (0, 0.1, 0.25, 0.5,
0.75, 1, 2: all 0%). **A single published number is not a small version of the right
trace. It is the wrong kind of object**: it says how bad the board is and nothing about
which move would help.

### Why the lossy traces work anyway, which is the one hopeful result

Every cheap trace in the first table is provably wrong on some moves (the pairwise one
gets 16% of its deltas wrong, membership 20%, contiguity 0.5%) and provably drifts under
arbitrary writes. Yet across every tick of every seed of every run, **none of them drifted
at all**, and each produced decisions identical to the exact statistic.

The reason is the acceptance check. A move that would break contiguity raises the penalty
and is rejected, so the board never leaves the contiguous states, which are exactly the
states on which the three-numbers-per-room summary is exact. The acceptance check confines the
search to the region where the cheap trace happens to be sufficient. The sufficient
statistic for *the states a constrained search actually visits* is much smaller than the
sufficient statistic for all states, and the constraint itself is what does the confining.

That is worth building on, and it is also the caveat: it is a property measured on these
trajectories, not proved. A trace chosen this way is correct until the search visits
somewhere new.

### Cost

Board observation and trace reads are now counted separately, because charging every active
worker for the whole trace every tick (which is what the table does, conservatively)
otherwise dominates the column. On `scaled` at 400 seeds the workers inspect **fewer board
cells** than the coordinator at full sight (1,686 vs 1,860 at rung 1; 1,566 vs 1,620 at
rung 3) and pay a trace-read charge on top. The coordinator keeps the capability found
earlier: it can trade observation for time, most visibly on the 600-cell contiguity rung,
where 3% sight costs it 9,680 cells against 227,820, at 484 steps instead of 383, and a
drop to 72% solved.

### Caveats

- **The agents were never local to begin with.** The coverage signal's own `unplaced` and
  `dup_here` terms are computed from a board-wide table of how many times each meeting is
  placed: 32 bits on `scaled` (12% of the board), 158 bits on `big` (4%). Every trace size
  above is *additional* to that. Nothing here says local agents need only 6 bits; it says
  the *constraint* needs 6 bits on top of a signal that already reads the whole board.
- Two rungs are calibrated tighter than both arms can solve: `count` at K=2 (27% vs 33%)
  and `member` at Q=2 (10% vs 13%). Both arms fail together, so they discriminate nothing
  and are reported here rather than used.
- One problem family, one score, a random proposer, single-cell moves. The "index set the
  board owns" story is a claim about this board's structure and would need a second problem
  family to be more than a hypothesis.
- The maintainability requirement is mine, not the project's, and it is what turns the
  first table into the second one. If a global observer publishing a summary each
  tick is acceptable, the first table is the answer and nothing collapses. If it is not,
  the design is carrying the whole board by rung 2. Which of those is the right standard
  depends on what the shared board is supposed to be, and this project has never said.

## Fading notes: does design rule 3 fix the maintainability problem? (2026-08-29)

The ladder above ended on a blocker. Every cheap trace fails the same way (a worker that
removes a booking cannot tell whether it removed the last one, so it can never clear a note
it once set) and the fix, counters, costs 95% to 158% of the board.

Design rule 3 says stored values fade unless refreshed. Its status line has said "untested
in isolation" since the rule was written. It is exactly the missing mechanism: if a note
fades, nobody has to know when to erase it. Workers re-assert what their own region shows,
every step, and anything nobody re-asserts disappears by itself.

`--decay H` gives every published note a half-life of H steps. `--forget P` is the control:
notes are cleared at a fixed rate instead of on a half-life, so a win for decay has to be a
win for the *shape* of the fade and not only for the fact that notes go away at all.
Both are swept across their whole range, because four earlier mechanisms in this notebook
"worked" only by reducing how much happened per step.

Worth being explicit about what this is not. The regions together cover the board, so a
refreshed noticeboard holds what a global recomputation would hold. What differs is that
nobody performs that recomputation, and no agent reads anything but its own region, which
it was already reading and already paying for.

### Predictions, recorded before running

1. **With every agent present, memory is not needed and is mildly harmful.** The shortest
   possible fade wins, because all regions are re-asserted every step anyway, and any
   memory only preserves notes that have since become false. `--forget 1.0` (notes last
   exactly one step) should be at or near the best setting, which would mean the answer
   is not "fade slowly" but "keep nothing and re-derive".
2. **Decay will not beat the fixed-rate control** in that regime, for the same reason.
3. **Memory matters only when agents go missing.** With outages, a region nobody
   visited this step has nothing to re-assert its notes, so a short fade erases true facts
   and workers think rooms are free when they are not. There should be an interior best
   half-life once outage is switched on, and that is the only place decay should beat both
   no-memory and never-forget.
4. Rung 3 is where I expect it to fail if it fails: fading turns its counts into presence
   notes, and presence cannot distinguish a meeting placed twice from one placed once.

### Result: the fading is not what helps. The re-asserting is.

**With every agent present, the half-life does nothing at all.** Predictions 1 and 2 hold.
Measured directly: the number of standing notes that are no longer true is **0.00 per step**,
at every rung, at every half-life from 0.5 to 50. A note is false for at most one step,
because every region is re-read and re-asserted every step anyway. Solve rates are identical
to not fading at all: 100%, 84%, 89%, 91% across the four rungs, the same numbers to the
step and the proposal.

**What did change is the size, and that is a real gain.** Notes that are re-asserted do not
need to be counted. That converts every counter-based trace into a presence-based one:

| rung | maintainable trace, counters | maintainable trace, re-asserted notes | solved |
|---|---|---|---|
| 1 count | 21 bits (8%) | **6 bits (2%)** | 100% either way |
| 2 membership | 249 bits (95%) | **72 bits (27%)** | 84% either way |
| 3 pairwise | 415 bits (**158%**) | **120 bits (45%)** | 89% either way |
| 4 assignment | 60 bits (23%) | 60 bits (23%) | 91% either way |

The collapse found in the previous section is undone. No rung now needs more than 45% of the
board, and nothing is maintained by anyone who sees more than one region. A worker that
removes a booking no longer has to know whether it removed the last one; it stops
re-asserting, and the note goes.

**Memory only matters when agents are missing, and then any slow forgetting will do.** With
60% of agents absent per step, a region nobody visited has nothing to re-assert its notes,
so a short half-life erases true facts. Prediction 3 said there would be an interior best
half-life. There is not: the curve rises and flattens (`count` rung: 1%, 42%, 86%, 97%,
98%, 100%, 100%, 100% at half-lives 0.5, 1, 2, 3, 5, 10, 20, 100). Longer is better,
up to never forgetting.

**And that is where decay loses to its own control.** Swept only down to p = 0.05, the
fixed-rate control looked clearly worse (79% against decay's 100%) and this was nearly
written up as the first mechanism in this notebook to beat a coin flip. It is not. Sweeping
the control to its actual low end:

| rung, 60% outage | never forget | forget p=0.005 | forget p=0.01 | best decay |
|---|---|---|---|---|
| count | 98% | 99% | 97% | 100% |
| assignment | 88% | 89% | 93% | 93% |
| pairwise | 89%* | 89% | 87% | 91% |

*(the never-forget row at the pairwise rung is the 415-bit counter version, because
never-forgetting a presence note is unsound; the others are the 120-bit presence version.)

Tied, everywhere. **A half-life gains nothing over never forgetting.** The seventh informed
mechanism measured in this project, and the seventh not to beat its control.

So design rule 3 still contributes nothing, and the benefit that looked like decay's
belongs to a different mechanism that was introduced at the same time: **agents re-writing
what they can already see.** That needs no fade rate, no tuning, and no parameter, and it
is what cut the traces by a factor of three to four.

The rule that survives, and it is worth adding: *a shared note should be re-asserted by
whoever can see it, not erased by whoever changes it.* Erasure requires knowing you were
the last one, which no local agent can know. Re-assertion requires only reading your own
region, which every agent does anyway.

### Caveats

- Zero stale notes is a property of this board, where every region is read every step. If
  agents were sampled rather than all active, notes would go stale and the half-life would
  start to matter. That regime was not built.
- The outage numbers are one absence rate (60%) on one board. The flat top of the half-life
  curve is what the control comparison rests on, and it was measured, not derived.
- A fading note needs somewhere to store its freshness. Sizes above count one readable bit
  per note and ignore that, which is generous to decay by a few bits per note, and decay
  still does not win, so the direction of that error does not matter here.

## The repair regime: every arena result above was measured on a search that never undid anything (2026-09-09)

Found by counting, after the fact, something that should have been counted first. For
every arena run in this notebook (toy through `big`, both arms, with and without
constraints, with and without outages) the number of writes that cleared or overwrote a
booking is **zero**. 840 runs, 12,290 writes, all of them placements into empty cells.

The reason is not subtle once seen. The board starts empty. The sequential re-checked
commit never lets a duplicate or a conflict in. The planted boards have slack. So greedy
placement always suffices, and nothing is ever worth taking out. The search is monotone.

That regime is exactly the one in which several of the claims above are true by
construction rather than by measurement:

- **"With every agent present, no note is ever stale."** Nothing is ever removed, so no
  note ever becomes false. Zero stale notes at a half-life of 1000 was the sign.
- **"The lossy traces work anyway, and the acceptance check is why."** A presence bit is exact on
  an addition and wrong only on a removal. No removals, so no wrong deltas, no drift, and
  decisions identical to the exact statistic. The acceptance-check explanation is a special case
  of a simpler one.
- **"The writers cannot keep a bit-trace current."** True, and measured in `test_ladder`
  under arbitrary random writes, a regime the search never enters. The 95% and 158%
  figures are sizes of traces that survive arbitrary writes, not measured failures.
- **The coordinator tie.** With monotone placement and one shared random proposer, both
  arms perform the same greedy construction. Nothing a coordinator is *for* (backtracking,
  repair, undoing) ever comes into play.

Two harness changes put the search into the other regime, and one hidden assumption had to
be made explicit before the results meant anything.

### The harness

**`--start-fill P`** fills a fraction P of cells with random meetings at step 0, drawn from
a stream keyed on the seed so a run with P=0 consumes exactly the random numbers it always
did. The start board is public on both sides: the coordinator's belief and the published
trace are both built from it, the same way the empty board was. All rows below use P=0.35:
about 21 cells on `scaled`, with duplicates, conflicts and constraint violations already
in place. Every earlier row reproduces with the flag at 0 (checked: `count` K=3, 100%/98%,
29 and 31 steps).

**`--wake constraint`**, now the default. Eligibility used to read the region's own
pressure only, which excludes the constraint. A region whose cells are locally fine but
which is part of a whole-board violation was therefore never eligible, in either arm: the
system could avoid a violation but never repair one. From an empty board that is invisible;
from a scrambled board it is 0% for both arms on any rung where a violation is present at
step 0. Now a worker also wakes when the published trace says the constraint is broken
(`violated()`, from the trace alone; tested to agree with the truth at exact levels and
never to invent a violation at lossy ones), and the coordinator wakes when its belief says so. It
is worth about five points to both arms equally: membership 84% to 90% for the workers and
84% to 91% for the coordinator, pairwise 89% to 95% and 91% to 95%. `--wake pressure` restores the
old rule.

**`--last P`.** A worker removing a booking behind a presence note ("room R is in use",
"person P is in room R") cannot tell whether it is removing the last booking behind the
note, so it cannot tell whether the note will still be true afterwards. From an empty board
this never comes up. From a scrambled board it decides everything, and each rung's delta
had been making the guess silently and differently: the count and membership rungs assumed
the note stays (a removal is never credited), the pairwise rung assumed it clears. It is
now one number, 0 (the note stays) to 1 (I was the last), and it gets swept.

### 1. The coordinator tie survives the repair regime

No constraint, 100 seeds, both arms starting from the same scrambled board:

| board | version | solved | steps | cells inspected | proposals | undo writes |
|---|---|---|---|---|---|---|
| medium | no coordinator | 100% | 6 | 88 | 138 | 4 |
| medium | coordinator, full sight | 100% | 6 | 144 | 132 | 4 |
| scaled | no coordinator | 100% | 34 | 1,353 | 730 | 16 |
| scaled | coordinator, full sight | 100% | 36 | 2,160 | 786 | 14 |
| scaled | coordinator, sees 10% | 99% | 64 | 384 | 840 | 12 |

Now the search removes things (16 undo writes per run on `scaled`) and the tie holds
anyway. This is a stronger version of the earlier result, because it is no longer a
comparison of two identical greedy constructions. It is still a comparison with one shared
single-cell random proposer, and that is still where a coordinator's global view would
actually differ (see caveats).

On `big` at 35% fill neither arm solves anything in 400 steps at 24 proposals per step, so
that row is uninformative at this budget. At 10% fill and 800 steps (40 seeds) the
workers solve 18% and the coordinator 20% at full sight and 22% at a quarter, with
matched proposals and undo writes: a tie again, in a regime where 24 proposals per
step spread over 30 regions is the limit for both.

### 2. The ladder from a scrambled board: unmaintained bits collapse, counters tie the coordinator

`scaled`, 100 seeds, 35% fill, waking on the constraint. Solve rates:

| rung | bits nobody re-asserts | exact counters | oracle | boss, full sight |
|---|---|---|---|---|
| 1 count, K=3 | 0% | 0% | 0% | **0%** |
| 2 membership, Q=3 | 20% (72 bits) | **90%** (249 bits) | 90% | 91% |
| 3 pairwise, 60 pairs | 10% (56 bits) | **95%** (415 bits) | 95% | 95% |
| 4 contiguity | 3% (62 bits) | **15%** (60 bits) | 15% | 8% |

The prediction from the previous section (that from a scrambled board the cheap bit
traces would fail and the counters would be needed) holds exactly: 20% and 10% against
90% and 95%, with the maintained-trace check reporting drift on every bit level and none
on the counters. The counters tie the coordinator on both rungs that discriminate.

Two rungs do not discriminate. **Count** is a local minimum: to get from six rooms in use down to
three, every booking in three rooms must go, and each removal but the last is uphill by one
(a meeting becomes unplaced) with no constraint credit until the room is empty. A
single-cell greedy step cannot escape that, and the coordinator with exact information cannot
either. **Contiguity** is nearly one: closing a gap in a room means clearing one side of it
booking by booking, each step uphill. Both arms fail together, so both rungs are reported
here and not used. (The workers' 15% against the coordinator's 8% on contiguity is inside the
noise at 100 seeds.)

### 3. Re-asserted notes tie the counters, but only with the last-booking guess

The claim under test was that re-assertion makes a presence note maintainable, so that a
bit can replace a counter. `scaled`, 100 seeds, 35% fill, membership rung, notes fading
on a half-life of 1 step:

| notes | `--last` | solved | steps | undo writes |
|---|---|---|---|---|
| bits, never re-asserted | 0 | 20% | 85 | 15 |
| bits, never re-asserted | 1 | **5%** | 104 | **2,284** |
| re-asserted | 0 | 27% | 52 | 15 |
| re-asserted | 0.5 | **89%** | 61 | 25 |
| re-asserted | 1 | 86% | 54 | 30 |
| exact counters (249 bits) | — | 90% | 54 | 19 |
| boss, full sight | — | 91% | 59 | 18 |

Both halves are needed. Assume the note never clears and nothing is ever credited for a
repair: 27%. Assume it always clears without re-assertion and the notes never come back
into line with the board: the workers keep crediting removals that fix nothing, 2,284 undo
writes per run, 5%. Re-assert **and** guess, and 72 bits does what 249 did. The same holds
at the pairwise rung, where 120 re-asserted bits solve 99% against the counters' 95% at
415 bits, and fall to 9% when the guess is turned off (`--last 0`), with the notes
otherwise unchanged.

The guess is a real parameter. It is the consequence of replacing a counter with a bit: a
counter knows whether it is at one, a bit has to be told how likely that is. Sweeping it
across the whole half-life range at the membership rung:

| half-life | `--last` 0.5 | `--last` 1 |
|---|---|---|
| 0.5 | 92% / 64 steps | 87% / 56 |
| 1 | 89% / 61 | 86% / 54 |
| 2 | 90% / 62 | 92% / 58 |
| 5 | 92% / 58 | 88% / 66 |
| 10 | 92% / 76 | 95% / 115 |
| 50 | 91% / 226 | **8%** / 99 |

Flat across the useful range at either setting, with the difference that full optimism
collapses at long memory (8% at a half-life of 50, with 2,247 undo writes and 28 stale
notes per step) because the notes it has wrongly credited as cleared take fifty steps to
go away, while at 0.5 the same notes take fifty steps to go away and are only half-credited.

### 4. The half-life matters now, by a factor of three or four in cost, and its shape does not

The earlier result, "the fade rate is a parameter with no measured effect", was measured where
no note ever went stale. With removals, presence notes go stale at a rate that scales with
the half-life, and the cost scales with it. Pairwise rung, every agent present, notes at
120 bits:

| half-life | solved | steps | proposals | undo writes | stale notes/step |
|---|---|---|---|---|---|
| 0.5 | 99% | 57 | 1,191 | 24 | 0.00 |
| 1 | 98% | 62 | 1,286 | 26 | 0.26 |
| 2 | 97% | 58 | 1,227 | 28 | 0.53 |
| 5 | 98% | 64 | 1,314 | 32 | 1.19 |
| 10 | 96% | 80 | 1,636 | 45 | 2.84 |
| 50 | 98% | **246** | **4,920** | **128** | **13.69** |
| forget p=1 (control) | 94% | 55 | 1,150 | 24 | 0.00 |
| counters, never forget (415 bits) | 95% | 60 | 1,245 | 22 | — |

With every agent present the shortest memory is best, as predicted the first time and
confirmed now for a real reason: a note is re-asserted every step, so memory only preserves
notes that have become false, and each false note is a removal the workers will wrongly
credit and then have to undo. Half-life 50 does four times the work for the same answer.

With 60% of agents absent each step there is an interior optimum, which the earlier
section predicted and could not find:

| half-life | pairwise: solved / steps | membership (`--last` 0.5): solved / steps |
|---|---|---|
| 0.5 | 100% / 121 | 18% / 286 |
| 1 | 99% / 80 | 94% / 187 |
| 2 | 100% / 70 | 100% / 96 |
| 5 | 100% / **68** | 100% / 80 |
| 10 | 98% / 77 | 97% / **73** |
| 50 | 96% / 218 | 99% / 197 |
| forget p=1 | 100% / 128 | 16% / 494 |
| forget p=0.2 | 100% / 73 | 100% / 109 |
| forget p=0.05 | 98% / 98 | 100% / 102 |
| counters, never forget | 97% / 59 | 26% / 144 (bits; the 249-bit counters were not rerun) |
| boss, full sight | 96% / 154 | 93% / 135 |

Too short and an absent region's true notes are erased before anyone can re-assert them,
so the workers believe rooms are free that are not: 121 and 286 steps. Too long and false
notes linger: 218 and 197. The best is in between, at a half-life of 2 to 10 steps, and it
beats the coordinator at full sight by a factor of two (68 against 154, 73 against 135),
because the coordinator loses whole steps to its own absences while the workers who are
present keep going: the temporary-absence advantage measured earlier, now with memory in
the loop.

**And the shape of the fade still does not matter.** The fixed-rate control at its best
setting reaches 73 steps on pairwise and 102 on membership, against decay's 68 and 73. On
100 seeds that is a tie on pairwise and a modest edge for decay on membership, not enough
to call. So the rule that survives is: notes must go away; how fast is a real parameter
with a real optimum when agents go missing; and a half-life is one adequate way to arrange
it among others.

### 5. On the contiguity rung, stale notes beat an exact trace and the coordinator, and it is noise, of one particular kind

The rung both arms fail from a scrambled board becomes solvable when the notes go wrong at
the right rate. Contiguity, 60% of agents absent, 100 seeds:

| trace | solved | steps | stale notes/step |
|---|---|---|---|
| exact bitmap, maintained by writers (60 bits) | 10% | 160 | — |
| notes, half-life 0.5 | 11% | 366 | 0.00 |
| notes, half-life 1 | 64% | 318 | 0.12 |
| notes, half-life 2 | **80%** | 302 | 0.18 |
| notes, half-life 5 | 70% | 321 | 0.21 |
| notes, half-life 10 | 13% | 206 | 0.29 |
| forget p=0.2 | 73% | 297 | 0.36 |
| boss, full sight | **4%** | 259 | — |

The exact trace and the exact coordinator are both stuck in the local minimum described in section
2. Notes that are wrong at the right rate get out of it. The hypothesis recorded before the
control was run: a faded note for an absent region makes a room's occupancy pattern look
different from what it is, some move that is really uphill looks downhill and is accepted,
and the search is displaced: noise injected by staleness. Prediction: an exact trace with
random errors at a matched rate does the same thing.

**The control** (`--noises`, `--noise-mode`): the trace stays exact and maintained by the
writers; what a worker *reads* each step is a copy with a random fraction of its notes
wrong. Two kinds of wrong. `drop`: a true note goes missing, which is the only error a
faded note can make. `flip`: any note may be wrong in either direction. The `wrong` column
is notes wrong per step, both directions, so the fading rows and the noise rows are on
the same scale. Contiguity rung, 100 seeds, 35% fill:

| notes | 60% absent: solved | wrong/step | every agent present: solved | wrong/step |
|---|---|---|---|---|
| exact, no noise | 10% | 0 | 15% | 0 |
| fading, half-life 2 (best) | 80% | 5.2 | 9% | 0.05 |
| **drop** p=0.05 | 63% | 1.2 | 54% | 1.2 |
| **drop** p=0.1 | 75% | 2.3 | **78%** | 2.3 |
| **drop** p=0.2 | **89%** | 4.7 | 72% | 4.7 |
| **drop** p=0.3 | 75% | 6.8 | 80% | 7.0 |
| flip p=0.005 | 19% | 0.3 | 25% | 0.3 |
| flip p=0.02 | 4% | 1.2 | 10% | 1.2 |
| flip p=0.05 | 1% | 3.0 | **0%** | 3.0 |
| flip p=0.1 and above | 0% | 6+ | 0% | 6+ |
| boss, full sight | 4% | — | 8% | — |

The prediction holds, and more strongly than stated. **Randomly hiding true notes
reproduces the entire effect** (89% against fading's 80% at a matched error rate) and it
does so with every agent present, where fading gave 9%, because fading needs absences to
produce errors and the control does not. The half-life, the outages and the re-assertion
had nothing to do with it. What helped was that a fifth of the "room R is booked at slot
S" notes were missing each step.

**And it is not "any noise".** Errors in both directions at the same rate go to 0%. A
missing note makes a room look emptier than it is, so clearing a booking that would really
open a gap looks harmless and gets accepted: the search is pushed off its local minimum
in the direction of *removing things*. A phantom note makes a room look fuller, invents
gaps that are not there, and the workers spend their proposals trying to fill them. So the
mechanism is not noise as such; it is systematic under-reporting of the constraint's
presence, which licenses removals a correct view would refuse. That is the same direction
as the `--last` guess in section 3 and the count-rung curiosity above: on this problem,
what gets a greedy search out of a local minimum is optimism about removals, and wrong
information helps exactly when it errs on that side.

What that says about design: nothing in favour of fading, re-assertion or local agents.
The exact coordinator could presumably do the same by ignoring a random fifth of its own
calendar each step, though that was not run. It says something about the *problem*: the
contiguity rung from a scrambled board needs a search that will make things temporarily
worse, and neither arm has one. A trace that under-reports is a crude, accidental way of
supplying it.

The count rung shows a smaller version of the same thing: with the optimistic guess and
re-asserted notes the workers solve 8% of scrambled boards at 398 steps, where every exact
arm, coordinator included, solves none. The workers credit removals that free nothing, which is
wrong, and the wrongness occasionally moves them out of the local minimum.

### What this does to the design rules

Rule 3's status line is rewritten in CLAUDE.md. The version of it that survives:

- **Notes must go away.** From an empty board that is untestable. From a scrambled one,
  never-forgotten presence notes solve 5% of membership boards; notes that fade solve 90%.
- **How fast is a parameter with a real optimum.** With every agent present, as short as
  possible. With agents missing, a half-life of 2 to 10 steps on these boards, and both
  ends of the range cost a factor of two to three.
- **The shape does not matter.** Fixed-rate forgetting ties a half-life at every rung.
- **Re-assertion is the half that matters**, as before, and it needs the removing agent
  to be allowed to guess that it might have been the last one. That guess is what a bit
  costs relative to a counter.

### Caveats

- 35% fill is one point. It was chosen because it puts violations of every rung on the
  board at step 0; a lighter scramble would make the count and contiguity rungs
  informative and was not run.
- The `--last` sweep is three settings. 0.5 and 1 behave the same over the useful
  half-life range and differ only at long memory. Nothing was fitted.
- The section-5 noise control is one rung, one board, and drop-noise applied to the
  workers only. Whether the coordinator gets the same benefit from under-reporting its own
  belief was not run.
- The contiguity rung's absolute rates under outage (10% exact, 80% faded) come with 300+
  step medians against a 600-step cap, so the solved runs are the slower tail of a
  distribution that mostly does not finish. The ordering is clear; the percentages are soft.
- One problem family, one score, a random single-cell proposer, as everywhere in this
  notebook. The tie in section 1 is between two arms sharing that proposer. A coordinator
  that could propose a two-cell swap from its global view was not modelled, and from a
  scrambled board that is the first thing a real coordinator would do.

## A move that can make things worse: swaps (2026-09-10)

Every result in this notebook shares one proposer, which changes one cell at a time. Three
findings from the repair regime were explained by exactly that: the count and contiguity
rungs are local minima nobody escapes because every intermediate step is uphill; hidden notes
helped only by tricking workers into removals a correct view refuses; and the coordinator
ties the agents because the move its wider view would actually enable (exchanging two
distant cells) is one the harness never let it make.

`--swap P` makes a fraction P of proposals a swap of two cells. A worker swaps two cells of
its own region. The coordinator swaps any two cells in the window it inspected this tick. That
asymmetry is the experiment: it is the first place in the arena where the coordinator's view gives
it a *move* the workers lack, rather than a wider check on the same moves. A worker prices
a swap on the constraint as its two writes in sequence, folding the first into a private
copy of the trace before pricing the second, so the no-peeking rule still holds. With P=0
every earlier row reproduces (checked).

### Predictions, recorded before running

1. **Contiguity, scrambled start: the coordinator wins, and it is the first win.** Closing a gap
   in a room means moving a booking from one slot to another in the same room, a
   cross-slot swap, which the coordinator can propose and a worker cannot. Both arms sit at 8-15%
   with single-cell moves; the coordinator should rise well clear of that and the workers should
   not move.
2. **Count, scrambled start: both stay stuck.** Moving a booking out of a room that holds
   several is *flat* (a move that changes the score by exactly zero: no gap, no duplicate,
   no constraint change until the room is empty), and the acceptance check demands a strict improvement. Swaps do not turn a flat
   move into a downhill one. 0% for both, as before.
3. **Membership, pairwise and the plain comparison: the tie persists.** Nothing in those
   needs a two-cell move; a clear-then-place in two steps already does what a swap does in
   one.
4. The workers' within-region swaps gain little on their own, because a region's cells are
   already independently reachable by single-cell edits.

If 1 fails (the coordinator does not win contiguity even with the move the workers lack) then
the local minimum is not about moves at all and the tie is more robust than the caveats say.

### Result: prediction 1 fails, and the failure locates the local minimum

`scaled`, 100 seeds, 35% fill, half the proposals swaps:

| rung | version | single-cell only | with swaps |
|---|---|---|---|
| none | no coordinator | 100% / 34 steps | 100% / 65 steps |
| none | coordinator, full sight | 100% / 36 | 100% / 54 |
| membership | no coordinator (counters) | 90% | 92% |
| membership | coordinator, full sight | 91% | 94% |
| pairwise | no coordinator (counters) | 95% | 98% |
| pairwise | coordinator, full sight | 95% | 96% |
| count | both | 0% | 0% |
| contiguity | no coordinator (exact bitmap) | 15% | 19% |
| contiguity | coordinator, sees 25% | — | 11% |
| contiguity | **coordinator, full sight** | 8% | **14%** |

Predictions 2, 3 and 4 hold. Prediction 1 does not: the coordinator, given the cross-slot
move the workers cannot make, goes from 8% to 14% on contiguity, inside the noise, and
stays behind the workers. Sweeping the swap fraction does not change that (25%: 8%, 75%:
13%, 100%: 0% for everyone, because a proposer that only permutes cells can never place a
missing meeting). Swaps make the plain comparison *slower* for both arms, 34 to 65 steps
and 36 to 54, because most swaps are flat and the budget spent on them is wasted; the
coordinator wastes slightly less, which is the first time it has come out ahead on steps
at full sight, by a margin that would not survive a caveat.

**The unsolved runs are stuck, not slow.** Median final score at 300, 600 and 1,500 steps
is identical for each arm (9 for the coordinator, 3 for the workers, from 160 at the
start). What is left on those boards, over 40 seeds:

| | duplicates per board | gaps | missing | clashes | duplicate inside a run | at an end |
|---|---|---|---|---|---|---|
| coordinator, 37 unsolved | 3.1 | 0 | 0 | 0 | 5.7 | **0** |
| workers, 32 unsolved | 1.9 | 0 | 0 | 0 | 3.9 | **0** |

Nothing is left but duplicates, and every one sits strictly inside a room's contiguous
run. From there:

- **Clear it**: the duplicate goes (−3) and a gap opens (+5). Uphill. Rejected.
- **Move it to the end of the run, then clear it**: the first step changes nothing (no
  gap, no duplicate, no clash). Flat. Rejected, because the check demands a strict
  improvement.
- **Swap it with another booking**: also flat. Rejected.

So the local minimum was never about the move set. A swap is a move that can make one thing worse
while making another better, and the check will take it when the net is negative; the
moves that are needed here have a net of exactly zero, and rule 5's "keep only if the score
improves" refuses them whoever proposes them and however far they can see. The
coordinator's wider view gives it a move the workers lack, and that move is as flat for it
as for them.

This is the same stuck state the count rung hits (every removal but the last is uphill or flat),
and it is why hidden notes "helped" in the previous section: a missing note made a flat or
uphill move *look* downhill. It is also, in hindsight, what rule 7's inhibition has been
working around since the beginning: the pause after a change is what stops the
system oscillating, and a strict-improvement gate is what stops it exploring.

### What this changes

The caveat at the bottom of every section, that the tie is between two arms sharing a
single-cell proposer, is now retired. Given a two-cell move, and given it asymmetrically,
the coordinator still does not win. The tie is more robust than the caveats said, and the
recorded fallback in the predictions is the finding: *the local minimum is not about moves at
all.*

The variable that would let these boards be solved is the acceptance rule, not the proposer
or the view: a check that accepts a flat move some of the time, or a score in which a
duplicate costs at least as much as the gap that clearing it opens (`dup` is weighted 3
against the constraint's 5, which is exactly the ratio that leaves it stuck). Either is a change
to a design rule and should be run as one, with the prediction written down: both arms
escape together, and the tie holds.

### Caveats

- One swap fraction table at 100 seeds, one board, one fill. The 8% to 14% movement is
  within noise and is reported as such.
- The worker's swap pricing on the constraint is sequential against a private copy of the
  trace. At exact levels it equals the true change (tested); at presence levels it inherits
  the `--last` guess twice.
- Swaps were drawn uniformly. A coordinator that chose *which* two cells to swap from its
  view, rather than drawing them at random, was not modelled, and is the remaining version
  of the "smarter coordinator" caveat. On these boards it would face the same flat moves.

## Rule 5 relaxed: letting a flat move through (2026-09-10)

The swap experiment ended on a diagnosis: every stuck board in the repair regime is stuck
on a move that changes the score by exactly zero, and rule 5 refuses it. Two ways to test
that, each one flag, each a change to a design rule and run as one:

- `--flat P`: a move that changes the score by exactly zero is accepted with probability
  P. Everything else about the check is unchanged.
- `--dup-weight W`: a duplicate placement costs W instead of 3. At W ≥ 5 clearing a
  duplicate inside a room's run is no longer uphill, so the stuck state is removed by pricing
  rather than by relaxing the check.

### Predictions, recorded before running

1. **Both arms escape together and the tie holds.** The stuck state is the same for both, so
   removing it should lift both, and there is nothing left for a wider view to add.
2. **Flat moves need swaps to matter.** With single-cell moves the only flat move on a
   stuck board is overwriting a cell with the same value; moving a duplicate to the end
   of its run is a swap. So `--flat` without `--swap` does little, and with it does a lot.
3. **`--dup-weight 6` alone lifts contiguity without swaps**, since clearing the interior
   duplicate becomes downhill. It will not touch the count rung, whose flat moves are
   moves between rooms, not duplicates.
4. **Flat moves cost steps.** Accepting zero-change moves keeps regions busy; expect the
   plain comparison to slow for both arms, roughly in proportion to P.

### Results

Every earlier row reproduces with both flags at their defaults (checked: `count` K=3,
100%/98%, 29 and 31 steps, 584 and 616 proposals).

**Prediction 1 holds: let a flat move through and both arms escape together.** Contiguity,
`scaled`, 100 seeds, 35% fill, exact bitmap for the workers:

| flat P | swaps | no coordinator | coordinator, full sight |
|---|---|---|---|
| 0 | no | 15% | 8% |
| 0.1 | no | 48% / 338 steps | 45% / 366 |
| 0.3 | no | **95%** / 234 | **95%** / 244 |
| 0.5 | no | 99% / 219 | 95% / 244 |
| 0.1 | half | 80% / 299 | 43% / 334 |
| 0.3 | half | 100% / 200 | 98% / 238 |
| 0.5 | half | 100% / 188 | 100% / 210 |

The rung that was a local minimum for everyone is solved by everyone once a zero-change move may
land three times in ten. Membership and pairwise go to 100% for both arms, from 92-98%.
The plain comparison is unchanged at 34 and 36 steps, so prediction 4 (flat moves cost
steps) fails: a region below the activation threshold is not eligible, so flat moves are
only ever tried where there is work to do.

**Prediction 2 fails: swaps are not needed.** Flat moves without swaps reach 95%. The
single-cell flat move that does it is overwriting the interior duplicate with some *other*
meeting that is already placed once: the duplicate changes identity, not position, and
moves around the board until one copy sits at the end of a run, where clearing it shrinks
the run instead of opening a gap. Swaps get there faster (200 steps against 234) and that
is all they add.

**Prediction 3 fails, and the failure is the first real coordinator win in this project.**
Pricing a duplicate at 6, so that clearing it inside a run is downhill, was supposed to
lift contiguity on its own. Alone it does nothing (19% / 17%): the duplicate is cleared and
leaves a gap, and the gap is the new stuck state. With swaps, and no flat moves at all:

| duplicate weight | flat | swaps | no coordinator | coordinator 25% sight | 50% | **full** |
|---|---|---|---|---|---|---|
| 6 | 0 | half | 45% / 162 steps | 69% / 98 | 94% / 106 | **100% / 108** |
| 6 | 0.3 | no | 27% / 221 | 14% | 24% | 12% |
| 6 | 0.3 | half | 77% / 204 | 90% / 156 | 100% / 110 | **100% / 92** |
| 5 | 0.3 | half | 88% / 196 | 92% / 238 | 100% / 174 | **100% / 148** |
| 6 | 0.3 | half, **300 seeds** | 78% / 196 | — | — | **100% / 95** |

Twenty-two points at 300 seeds, and half the steps. What the workers are stuck on, over 40
seeds of the flat-and-swap version: **1.2 gaps per unsolved board, and nothing else**: no
duplicates, nothing missing, no clashes. A gap inside a room's run is closed by moving the
booking at the end of the run into it, which is a move between two time slots in the same
room. The coordinator's swap can reach across slots; a worker's cannot, by construction,
and filling the gap from within its own slot means placing a meeting that is already
placed, which costs 6 for a gain of 5. So the workers wait for a sequence of flat moves that does not
exist for gaps the way it does for duplicates, and the coordinator closes the gap in one
move. Restrict the coordinator's window and its advantage shrinks with it: 69% at a
quarter of the board, where most gaps and their partner bookings are not both in view.

This is the situation the coupling experiment predicted on 2026-08-29 and could not
produce: *"the distinguishing variable is whether regions affect each other further than
the agents can see."* A gap is a fact about two slots of one room; repairing it is a move
between those slots; and the agents own slots. The coordinator wins exactly when the
repair, not only the cost, spans regions.

### What this changes

- **The tie has an edge, and the edge is located.** On every board and rung tried since
  2026-08-29 the two designs were indistinguishable. They separate when a repair requires
  moving something between two regions and the score does not let it be moved there in
  flat steps. Whether that situation arises is decided by the *score's weights*: the same
  board with duplicates priced at 3 leaves both arms equally stuck and the flat moves rescue
  both; priced at 6 only the workers get stuck.
- **Rule 5 as written causes the stuck states.** "Keep only if the score improves" makes any zero-change
  move impossible, and every local minimum found in the repair regime was a zero-change move.
  Accepting a flat move three times in ten costs nothing on the boards that were already
  solving and turns 15% into 95% on the one that was not. It should be a default, with the
  fraction as a flag, and the rule reworded: keep only if the score does not get worse.
- **Rule 4 gets its missing case.** "Redraw regions so the interaction falls inside one"
  cannot be done when the interaction is a room's pattern down the whole board. That is
  the condition under which the design loses, and it now has a measured example.

### Caveats

- One rung, one score weighting, one board size. The effect is large at 300 seeds but
  its *existence* depends on the weights placing the stuck state on a gap rather than a
  duplicate, which is a choice about the score, not a fact about the problem.
- The flat-move fraction was swept at three values. 0.3 was not tuned; it was the middle
  one, and 0.5 is at least as good everywhere.
- The coordinator's swap partner is drawn at random from its window. A coordinator that
  chose the partner from its view would presumably win by more; that was not modelled.
- Workers were given within-region swaps only. A worker allowed to swap with one adjacent
  slot (the bounded neighbourhood the coupling experiment used) was not run, and is the
  obvious next control: if range-1 reach closes the gap, the loss is about reach and not
  about having a coordinator.

## Reach or coordinator? A worker that can swap with the next slot (2026-09-10)

The coordinator's one win rests on a move between two time slots in one room. The
question is whether that needs a coordinator or only a worker that can see one slot
further. `--reach R` lets a worker's swap partner come from any slot within R of its own;
the worker scores every region its move touches and is charged for all of them (three
regions' worth at R=1). Same rows as the win: duplicates priced at 6, half the proposals
swaps, with and without flat moves (moves that change the score by exactly zero).

### Prediction, recorded before running

Reach 1 closes the gaps. A gap in a room's run is closed by moving the booking at either
end of the run into it, and on `scaled` most runs are short, so the end is usually within
one slot of the gap. Workers at R=1 should land near the coordinator's 100%, and the loss
should read as "about reach". If they do not, the gaps are longer than they look and R=2
is the next check; if R=2 does not either, the loss is about something other than reach
and the coordinator keeps its win.

### Result: it is about reach

Contiguity, `scaled`, 35% fill, duplicates priced at 6, half the proposals swaps:

| worker reach | flat moves | solved | steps | cells inspected | proposals |
|---|---|---|---|---|---|
| own region | no | 45% | 162 | 8,982 | 3,228 |
| ±1 slot | no | 76% | 116 | 18,171 | 2,350 |
| ±2 slots | no | 92% | 97 | 25,395 | 2,022 |
| own region | 0.3 | 78% (300 seeds) | 196 | 10,248 | 3,900 |
| ±1 slot | 0.3 | **98% (300 seeds)** | 120 | 16,164 | 2,517 |
| ±2 slots | 0.3 | **100%** | 109 | 26,235 | 2,344 |
| coordinator, full sight | no | 100% | 108 | 6,510 | 2,216 |
| coordinator, full sight | 0.3 | **100% (300 seeds)** | **95** | **5,700** | 2,046 |

One slot of reach closes the gap that was the coordinator's whole advantage: 78% to 98%
at 300 seeds, with two slots reaching 100%. Without flat moves the same reach gets 76% and
92%, so both mechanisms contribute and neither alone is enough. On the boards where reach
was not needed it does no harm: the original-weights contiguity row stays at 100%, and
the plain comparison at 61 steps against the coordinator's 54.

**So the coordinator's win was a reach effect.** A repair that spans two adjacent regions
needs an agent that can see two adjacent regions. It does not need one that can see all
of them. The distinction matters because of what it costs: the ±1 worker inspects
16,164 cells to the coordinator's 5,700 and takes 25% more steps, because every worker
that is awake is charged for three regions and, with the constraint broken, every worker
is awake. Reach is charged per agent per step; the coordinator's sight is charged once per
step. That is the same trade the coordinator was found to have exclusively on
2026-08-29 (observation against time) and it is now the only thing separating the two
on the one rung where they separated at all.

### What this changes

The design's first measured loss becomes a measured cost. Restated:

- When a repair spans regions, an agent has to be able to see across the boundary between regions. A slightly
  wider agent does it; a coordinator does it cheaper in observation and slightly faster
  in steps.
- Rule 4's remedy (redraw regions so interactions fall inside one) has a second form
  that works when redrawing cannot: let regions overlap by the width of the interaction.
  Reach 1 is regions overlapping by one slot. On this board that is enough, and it is
  worth measuring on a board where the interaction is longer than one slot before
  claiming more.

### Caveats

- The gaps here are short because runs on `scaled` are short. A board with long runs would
  need longer reach, and reach 2 already costs 26,000 cells. Where the needed reach
  approaches the board, the "wider agent" is the coordinator.
- Reach was given to swaps only. A worker's single-cell edits still land in its own region.
- The observation charge for a reaching worker (three regions whenever it is awake) is the
  conservative one; a worker that reads the neighbouring regions only when it proposes a
  swap would be charged less. That would narrow the cost gap and was not modelled.

## Where reach stops being worth its cost: repairs longer than one slot (2026-09-10)

Two changes first. **Flat moves (moves that change the score by exactly zero) are now the default** (`FLAT = 0.3`; `--flat 0` reproduces
every row before today). On the empty-board `count` row the default changes 29/31 steps and
100%/98% to 29/32 and 100%/100%, which is nothing. **`--perturb K`** starts from the planted
answer with K bookings each moved to a distinct empty room at a random slot, so the board
has exactly K holes in otherwise full columns and no other violation. The fix for a hole at
slot s whose stray sits at s' is one move of distance min(|s − s'|, s, S − 1 − s). Two new
boards, `long20` and `long30`, are `scaled` stretched to 20 and 30 slots. Measured over 100
start boards with K=3, the median repair distance is 1, 3 and 5 slots on `scaled`, `long20`
and `long30`, with upper quartiles 2, 4 and 8.

### Predictions, recorded before running

1. **The reach a worker needs tracks the board's repair distance.** Workers should match
   the coordinator's solve rate at reach 1-2 on `scaled`, 3-5 on `long20`, 5-8 on `long30`.
2. **The coordinator is cheaper in observation on every board, and the gap widens with
   length.** Reach is charged to every awake worker every step, and under a broken
   constraint every worker is awake; the coordinator pays once per step. On `scaled` at
   reach 1 that was already 16,164 cells to 5,700.
3. **Workers keep an edge in proposals at small reach and lose it as reach grows.** A
   worker draws its swap partner from a window of 2R+1 regions; the coordinator from its
   whole view. Locality focuses the search. As R approaches the reach the board demands,
   the worker's window approaches the coordinator's and the edge should close, so
   `long30` is where the two should look most alike in proposals and least alike in cells.
4. The coordinator at 50% sight loses solve rate on the long boards, because a hole and
   its column end are often not both in a half-board window.

### First run: prediction 1 fails, because the stuck state was not there

Run at the default duplicate weight of 3. Workers at **reach 0** solve 100%, 100% and 88%
on the three boards, against the coordinator's 100%, 100% and 91%. Reach changes nothing
but cost (on `long20`, 18,111 cells at reach 0 to 235,671 at reach 8, for the same solve
rate and the same steps).

The reason is the one found two sections ago and not carried forward: at duplicate weight
3, a hole in a full column is closed from *inside* the hole's own region. Place the stray's
meeting into the hole: a duplicate now exists (+3) but the hole is gone (−5), net
downhill; then clear the stray, which sits alone in its room and costs nothing to remove.
Two single-cell moves, no reach, no flat move. The duplicate acts as a carrier, a temporary copy that lets a
booking cross the boundary between regions one region at a time. That path closes only when a duplicate costs
more than a hole, which is what `--dup-weight 6` did, and which is what made the
coordinator's win. The first sweep therefore measured reach on a board that did not need
it, and the prediction was wrong because the setup was. Rerun at duplicate weight 6, where
copy-then-delete is uphill and the only fix is a real move across the boundary between regions.

Kept, because it is a result on its own: **whether a repair "spans regions" depends on
the score, not the geometry.** With duplication cheap, a booking can be moved across any
number of regions by copy and delete, and local agents need no reach at all. The
coordinator's advantage exists only in a score that forbids the temporary copy.

### Second run, duplicate weight 6: reach tracks length, and the coordinator is cheaper at every length

100 seeds, 3 holes, half the proposals swaps, flat moves at the default, 2,000-step cap.
Median repair distance 1, 3 and 5 on the three boards; upper quartile 2, 4 and 8.

| board | worker reach | solved | steps | cells inspected | proposals |
|---|---|---|---|---|---|
| scaled (10 slots) | 0 | 93% | 154 | 8,364 | 3,036 |
| | 1 | 100% | 98 | 15,858 | 1,984 |
| | 2 | 100% | 46 | 12,285 | 970 |
| | **3** | **100%** | **35** | 12,915 | 753 |
| | coordinator, full | 100% | 34 | **2,070** | 737 |
| long20 (20 slots) | 0 | 37% | 565 | 66,270 | 11,045 |
| | 1 | 59% | 750 | 259,236 | 14,402 |
| | 3 | 87% | 413 | 331,128 | 7,884 |
| | **5** | **100%** | 320 | 405,702 | 6,147 |
| | 8 | 100% | 223 | 434,622 | 4,274 |
| | coordinator, 50% | 99% | 217 | 13,020 | 4,340 |
| | coordinator, full | 100% | **192** | **23,100** | 3,665 |
| long30 (30 slots) | 0 | 10% | 656 | 113,181 | 19,156 |
| | 2 | 36% | 738 | 638,100 | 21,270 |
| | 5 | 84% | 682 | 1,290,861 | 19,558 |
| | **8** | **99%** | 498 | 1,444,728 | 14,203 |
| | coordinator, 50% | 89% | 690 | 62,100 | 10,350 |
| | coordinator, full | 100% | **326** | **58,680** | 9,327 |

**Prediction 1 holds.** The reach a worker needs to match the coordinator's solve rate is
the board's upper-quartile repair distance: 1-2 on `scaled`, 5 on `long20`, 8 on `long30`.
Below it, solve rate falls off steadily with the shortfall (long30: 10%, 36%, 52%, 84%, 99%
at reach 0, 2, 3, 5, 8).

**Prediction 2 holds, and the gap grows.** At the reach that matches the coordinator, the
workers inspect 6 times as many cells on `scaled`, 17 times on `long20`, 25 times on
`long30`. Reach is charged to every awake worker every step, and under a broken
constraint every worker is awake; the coordinator's window is charged once. That
accounting is the conservative one for the workers. Under the most generous one (charge
a worker its own region plus one partner region *per swap it proposes*, rather than the
whole reach every step) an upper bound on their cost (every region awake every step) is
about 4,400, 57,000 and 132,000 cells against the coordinator's 2,070, 23,100 and 58,680.
**Between twice and twenty-five times, depending on how reach is billed, and never cheaper.**

**Prediction 3 fails.** The workers' edge in proposals at small reach does not exist: at
the reach that matches the coordinator they tie on `scaled` (753 to 737) and lose on the
longer boards (6,147 to 3,665; 14,203 to 9,327). A worker's smaller swap window does not
focus its search enough to offset the coordinator's ability to pair a hole with its
column end in one draw.

**Prediction 4 holds.** The half-sight coordinator drops to 89% on `long30` with double the
steps, because a hole and its partner are often not both in a 15-slot window.

### The answer to "where does reach stop being cheaper than a coordinator"

It never was cheaper, on any board where reach is needed. The crossing is at reach 0. When
a repair spans regions (the score forbids carrying a booking across a region boundary by
copy-and-delete, so the move has to be made in one piece) the design that can see both
ends of the move at once pays less to see them, by a factor that grows with how far apart
the ends are. Local agents can be made to match it by widening every agent's view, and
that costs every agent the widening, every step.

Where the workers *are* cheaper is the case they were built for: when a repair does not
span regions, or when the score lets it be done in local pieces. On the same boards at
duplicate weight 3 (the first run above) the workers at reach 0 inspect 2,826 cells to the
coordinator's 6,060 on `scaled` and 18,111 to 51,300 on `long20`, and match its solve rate.

### What this changes

The tension recorded on 2026-08-29 (that this design cannot win on quality in the
conditions rule 4 requires, and has no case where they fail) now has numbers on both
sides of that condition. Where rule 4's condition holds, the workers are two to three times cheaper
to run and no slower. Where it does not hold, the coordinator is two to twenty-five times cheaper,
and widening the workers' reach to compensate scales with the interaction length. Which
side a problem falls on is decided by whether its score admits a local temporary copy for the
repair, which on this board was a matter of one weight.

### Caveats

- The first sweep was run at the wrong weight and is kept as a result about temporary copies, not
  about reach. The prediction failing there was a setup error, not a finding.
- Three board lengths, one hole count, one swap fraction. The 6x / 17x / 25x sequence is
  monotone but three points is not a curve.
- The `long30` rows are at a 2,000-step cap, and the coordinator's 50% row and the low-reach
  worker rows are still climbing at the cap, so their solve rates are soft downward.
- "Generous accounting" was computed as an upper bound from the reported columns, not
  measured; a per-proposal charge should be added to the harness before that number is
  quoted as more than a bound.
