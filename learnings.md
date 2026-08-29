# Lab notebook

One entry per experiment: the settings, the numbers, and what was wrong. Sections marked
*superseded* or *corrected* are kept rather than deleted, because knowing which results
turned out to be measurement errors is part of the record.

Generate a row with `python3 harness.py --seeds 200 <flags>`.

Terms used throughout: a **step** is one pass of the loop. **Score** is the number an
agent is trying to lower for its region. **Wrong at zero** means the score reached zero
but the schedule is not actually valid — a meeting placed twice, or not at all.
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
slow. It parks at a median score of 3.33 with 22 duplicate placements and 3 meetings never
placed.

Same arithmetic as before, past a tipping point: a zero "empty cells" term needs all 60
cells filled from 20 meetings, and the double-booking term outweighs the empty-cells term
long before that.

This ordering is the problem. The board size where you would prototype is the size where
the defect is invisible.

### 2. Cross-region damage falls as regions get larger — but the explanation was wrong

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
damage, 23.4% to 7.3% — the opposite direction from the board-size series. So damage tracks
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
  becomes nearly unsolvable, and the measurement drowns in stalled runs. The 30-person pool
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
trustworthy at 3 seeds — under the control's own 1.5% rate, seeing at least one solve in
three runs happens about 4% of the time by chance. Quoting "33% versus 1.5%" as a headline
would be dishonest. The stall points barely separate either: 2 unplaced against 3.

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
a call. That is why this cannot casually be run at 200 seeds, and why acceptance rate —
which stabilises much faster than solve rate — is the number to design the experiment
around.

## Reading list

- [ ] (Only if the maths feels shaky) 3Blue1Brown — exponentials and basic probability.
      Alongside Step 0, not as a blocker.
- [ ] Sutton & Barto, ch. 1–2 → Step 1 (build a bandit). Explore/exploit and Thompson
      sampling. Also where the Beta distribution lives, so the one piece of college-level
      maths is learned in context rather than as a whole course.
- [ ] Write your own ant-path solver, then read the ACOpy source → Step 2. That order
      matters; reading first removes the part that makes it stick.
- [ ] Dorigo & Stützle, *Ant Colony Optimization* → optional, around Steps 2–3.

## Open experiments

- [ ] `--no-decay`. Predicted: no effect, because the stored value is written but never
      read. It becomes load-bearing only once selection is probabilistic.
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
it bothers to propose at all — and the activation threshold was already deciding that.
Restricting actions changes the *distribution of proposals*. The random proposer spends
most of its budget on changes that are dead on arrival: overwriting a filled cell with
noise, clearing an empty one. An agent that can only place into empty rooms cannot waste a
draw that way.

So restricting the view buys nothing unless the view is allowed to decide something. That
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
against a test it set itself. Every one of those accepted changes is honest by its own
measure, and 77% of them raise another type's score in the same region. Solve rate on
`scaled` falls from 100% to 25%; on `dense` from 2% to 0%, with 95% of changes landing on a
cell another type just wrote.

A rising acceptance rate alongside a falling solve rate is the signature to watch for. It
is what a self-graded measure looks like from outside, which is what rule 6 exists to
prevent.

Both obvious defences failed. Extending the pause to the whole region
(`--caste-inhibit region`) barely moved it — on toy, median 23 to 18, overwrites 93% to
87% — because the cycle is longer than any reasonable pause. Committing one change at a
time helped a lot on `scaled` (25% to 100%, median 274 to 18) but still lost to the shared
check's median of 10, and did nothing at all on `dense`.

**Agent types may divide up what is perceived. They must not divide up the acceptance
check.** Rule 5 says a change must measurably improve the target; under a per-type check
the word "target" quietly became per-type, and nothing was defending the board.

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
the same step. Both are scored honestly, and together they produce a duplicate that neither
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
single-type control. "Specialists are 2.6 times faster" could have been nothing more than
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

**The confound was real.** The single-type control does buy steps with budget: 26, 19, 16,
15 as its draws go from 4 to 16. Reporting a step count without fixing the budget is partly
reporting the budget.

**The conclusion survives it.** The full split at 4 draws per type spends 34% fewer
proposals in total than the control (74,156 against 112,668) and still solves in 10 steps
against 26. It is spending less, not more. Against the budget-matched control — 12 draws,
258,480 proposals, median 16 — the split is 3.5 times cheaper and still faster. Even at one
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
conflict-fixing type contributes 0.0% of applied changes on this board — `scaled` is sparse,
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

A check that scores the **total board score** — the widest view available — still lets
**18.5% of applied changes raise the total board score**. It is scoring the exact quantity
it fails to protect. Widening the view cannot fix that, because the defect was never the
view: two changes are each scored honestly against a board that stops existing the moment
the first one lands.

So the lesson should have been: judge against the board as it stands right now. "The whole
board" was doing no work in it.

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
**number of regions**, and it should only bite when repairs that un-place something are
actually needed.

| board | regions | people available | region check | whole-board check |
|---|---|---|---|---|
| huge | 2 | 30 | 10% | 11% |
| wide | 4 | 30 | 87% | 90% |
| medium | 6 | 10 | 100% | **63%** |
| tall | 10 | 30 | 100% | **72%** |
| scaled | 10 | 12 | 100% | **18%** |

Both factors appear. Two and four regions: no damage. Six and ten: real damage. The two
ten-region boards separate on the second factor — `tall` has 30 people so conflicts are
rare (72%), `scaled` has 12 so conflicts are constant and every repair is vetoed (18%).

### What this says about the design

Letting the check see everything is the strongest version of the argument against this
design, and it is worse than the local check at every size where the two differ. That is
evidence in favour of rule 4, not against it.

Adding up per-region scores does not produce a valid whole-board score. Any term the
regions share is counted once per region, so the total overprices shared costs and rejects
the local repairs that pay them. A total is only a meaningful goal when the parts do not
share terms.

Local checking was never the weakness; stale checking was. The fix for stale checking costs
nothing — commit one change at a time. The fix for "not enough view" costs locality and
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
twice the 0.5 threshold. There is no middle range. The value jumps from absent — 0, filtered
out by the activation threshold — straight to twice the threshold.

A yes/no threshold at θ and a graded curve centred on θ are the same function when the
input can only take values that are multiples of 2θ. The activation threshold was already
doing everything a graded curve could do. The curve's midpoint had been defaulted to the
activation threshold, which conflated two genuinely different parameters; `--response-scale`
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

A constant beats the demand-driven rule across the whole useful middle — 12 steps for 233
against 13 steps for 300 — and ties it at the cheap end. There is no setting where reacting
to demand pays for itself.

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
other two cannot see — cost, fatigue, a record of past success — to be more than an
expensive dial.

Kept in the tree rather than deleted: the code is small, the negative result is measured,
and the next person who thinks the group should allocate its own effort now has the
measurement and the reason.

## A reward the acceptance check cannot see (2026-08-28)

Every allocation rule so far failed for the same reason: it read the region score, which
the threshold already filters on and the check already scores. So the next attempt was to
find something nothing else in the loop can observe.

The check compares the score immediately before and immediately after a change. It cannot
know whether that change is *still there* five steps later. Whether a change survives is
invisible to it, and the overwrite counters said that is exactly what was being lost — 37%
of accepted changes land on a cell a different type wrote last.

`castes.Bandit` implements it within the rules rather than around them:

- **A stored value** — decayed win/loss counts per agent type.
- **Rewarded only on delayed, checked outcomes (rule 6)** — a win is not "the check
  approved it" and not a self-report. It is: `--bandit-settle` steps later, the cell has
  *not* been returned to the value it held before. That distinction matters. A remover
  clears a duplicate and a placer later puts a *different* meeting in the same cell; the
  remover's work stood, the cell merely moved on. Only a genuine reversal counts as a loss.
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
a dial down is always available and costs nothing:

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
257, a roughly 4% difference, which on 200 seeds is a rounding error.

Broken board (`scaled`, per-type check — where the check is provably blind, 97% of changes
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

So four experiments were never four mechanisms. They were four ways of touching one number:

```
commit one at a time     exactly one change per step         -> 4.80/step, 100%
flat budget of 1         fewer draws, so fewer regions win   -> 4.93/step,  90%
response midpoint        reduce the type creating the churn  -> 7.97/step,  98%
reward-weighted share    redistribute; total unchanged       -> 10.9/step,  18%
```

This also explains the null. Cutting draws from 4 to 2 barely moves changes-per-step,
because under a per-type check the acceptance rate is 79% — the best of 2 draws is nearly as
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

## The same reward, used to decide attendance — and beaten by a coin flip (2026-08-28)

The reward failed as a way of allocating effort for a structural reason: how many attempts
a type makes does not decide how many changes land, and changes-per-step is what governs
this system. The pause after a change is the mechanism that touches that number directly.
So instead of asking the reward how hard a type should try, ask it whether the type should
act here at all.

Three new uses of the same stored value, and because the previous four experiments all
turned out to be one throttle in different forms, the control was written first:

- **attendance** — a type acts in a region with probability equal to its sampled survival
  rate. Types whose work keeps getting reversed are simply absent.
- **pause length** — a type always acts, but its pause after a change is stretched by
  1/survival-rate.
- **coin flip** — the identical throttle with the information removed: act with a fixed
  probability, blind to everything. Any informed rule has to beat this at the same
  changes-per-step, or it is not a signal, it is a dial.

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

The informed rule is not merely no better than random. It is worse than random.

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
survival-based rule puts **90% of all absences on the placer** — the only type that puts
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

Starving the placer fails identically whether a reward chose it or a coin did, so the
pattern is what does the damage and the reward's only role was to pick it. Starving the
remover by the same amount is harmless. Note the third row: 3.44 changes per step, **lower**
than the uniform version that solves 100%, and it fails at 23%.

### This corrects the changes-per-step statement

The earlier statement was that convergence tracks changes-per-step and nothing else. It
held across four experiments and is wrong as written. Corrected: changes-per-step is the
governing variable **when the reduction is applied evenly**. A reduction concentrated on
the type that supplies the work fails at a *lower* changes-per-step than spreading it out.
Independent, uninformed reduction is not a weak version of informed reduction; for breaking
up simultaneous changes it is the better instrument, because it spreads absence out instead
of concentrating it.

### This is a measure that followed every rule and still measured the wrong thing

Rule 6 says reward only delayed, checked outcomes, never a self-report and never the
appearance of success. This reward obeys that exactly. It is not a self-report, it is not
the check's opinion; it is a delayed, decayed, physically verifiable fact about the shared
board — is the cell still the way I left it.

It is also, in the situation it was built for, close to the exact opposite of value.

Grounding a measure makes it honest about what it measures. It does nothing to make what it
measures the thing you want. "Did my work survive" and "was my work worth doing" separate
completely as soon as another agent's job is to undo yours, and the more faithfully you
ground the first, the more confidently you starve the second.

### Verdict

The reward stays: about 200 lines, tested, obeying every rule it touches, and now the
worked example in this repository of a correctly-built measure aimed at the wrong thing.
The coin-flip control stays permanently, as the comparison every future signal has to clear.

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

**The literal distinction does nothing.** `progress` fired 4,160 times over 60 seeds — a
quarter of all verdicts, not a rare case — and moved the solve rate from 93% to 93%.
Excusing reversals changes who gets blamed by 2 percentage points and changes nothing else.

**The difference reward works.** `marginal` takes the broken board to 100% and cuts cost
2.7-fold against `revert`. It is the first informed rule here that fixed something the
simpler rule could not.

**And it still loses.** At a *lower* changes-per-step (4.03 against 4.71) it is twice as
slow (77 steps against 39) and half again as expensive (1,937 against 1,319).

### Working board, with the control's whole range swept

Comparing one tuned rule against one arbitrary control setting is how a win gets
manufactured, so: 120 seeds, coin flip swept across its probability.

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
and there is a test asserting it. The problem is that **the job does not want information.**

What the throttle does is stop changes landing at the same moment. The failure is not that
the wrong type is writing — the acceptance check already decides that, correctly, on
everything it can see. The failure is that too many writers commit against the same
out-of-date board at once. That is a crowding problem, and the right instrument for
breaking up a pile-up is randomness. Any informed rule necessarily makes the reduction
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

`--bandit-credit difference` keeps a **shadow board** for every pending change — the board
as it would be if that one change had never landed — and replays every *later* change into
it. At settling time it compares the two for that region. This is the real version of the
difference reward rather than an approximation: the same history, minus one action. It is
the only rule here that isolates a single change's contribution; `marginal` credits every
type in a region for a region its neighbours may have fixed.

The case it can newly express is **neutral**. A change that was undone, or that somebody
else would have made anyway, scores exactly zero — no evidence either way. Under `revert`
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
biased estimate of who should stay home, and that bias is the only thing separating it from
the even rule — so the better the estimate gets, the closer it comes to being a coin, and
the best it can do is become indistinguishable from one.

So the crowding argument survives in a stronger form than it was first stated. It did not
predict "no improvement"; that prediction was wrong, and a better reward produced a large
real gain. What it correctly predicts is the **ceiling**: informed reduction approaches even
reduction from below, because evenness is the goal rather than a stubborn baseline.

### Cost

`difference` keeps a full board copy per pending change and replays every commit into all of
them. On `scaled` with `--bandit-settle 3` that is about 30 live copies of 60 cells — cheap
here, and proportional to pending changes times commits in general. The most expensive
machinery in the repository, built to reach a tie.

## Giving each meeting a home region (2026-08-28)

Two earlier claims — that cross-region damage was a commit-order bug, and that the
whole-board check collapsed because the unplaced-meetings term is shared across regions —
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

The `foreign` term is what keeps it honest. Without it, parking a neighbour's meeting here
fills a cell, lowers the empty-cell count, caps the unplaced term lower and reads as an
improvement. It is charged for instead, and it is still strictly local.

The total is now a genuine sum of independent parts, so a whole-board check and a
per-region check must agree. `scaled`, 200 seeds, 500-step cap, old commit order:

| score | check sees | solved | median steps | accepted | raises a neighbour | raises the total |
|---|---|---|---|---|---|---|
| `owned` | one region | 100% | 21 | 6% | **0.0%** | **0.0%** |
| `owned` | **whole board** | **100%** | **21** | **6%** | **0.0%** | **0.0%** |
| `coverage` | one region | 100% | 26 | 12% | 19.4% | 17.0% |
| `coverage` | **whole board** | **18%** | 42 | 2% | 25.3% | 18.5% |

Identical on every column, as predicted, and the damage is zero even with the old commit
order — a race between simultaneous changes cannot produce cross-region damage when there
is no cross-region term to damage. The coverage rows reproduce the collapse.

So the two claims separate cleanly and both survive:

1. Coverage's cross-region damage was a commit race. Committing one change at a time drives
   it to 0.0% while leaving the score alone.
2. The whole-board check's collapse was the shared term. Giving meetings a home drives it to
   0.0% while leaving the commit order alone. Remove the sharing and the wider check stops
   being a different, worse goal and becomes literally the same one.

The cost is why this is a diagnostic rather than a recommendation: the acceptance rate
halves, 12% to 6%, because ownership makes most previously legal changes illegal. It buys
exact independence between regions by shrinking the set of available answers.

## A live model on the toy board (2026-08-28)

Every result above used a uniformly random proposer. The standing prediction was that a
stronger proposer would make the **occupancy** version worse, not better — that a better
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

Median 6 to 4, and the separation is cleaner than the medians suggest: the model's **worst**
run (5 steps) beats random's 90th percentile (10). The invalid rate stays at 100% — every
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

Random proposals do not do this. They are uncorrelated across regions by construction —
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
have read as "the model is 2.5 times worse than random guessing" — true, reproducible, and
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
sharpest results — the commit race, the coin-flip result, the correlated-proposer cost —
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

Fixed: the coordinator optimises the real goal directly — every meeting once, no conflicts,
counted once — against a picture of the board that is exact where it has just looked and
out of date elsewhere. That is a coordinator playing well.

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

Identical steps, proposals and changes. The coordinator simply pays more to look. On
`dense`, where the search is genuinely hard, both fail equally, because the limit there is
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
each other **further than the agents can see** — or whether the cost is genuinely global,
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

## The three experiments that could discriminate (2026-08-29)

Three experiments were named as the ones that could tell the designs apart. All three run.
`arena.py`, one loop function, both versions.

### A. Unreliable agents

The claim was that the system keeps working when any one agent fails. The comparison applies
the same per-agent hazard to one agent or to many.

**Temporary absence** (agent missing this step, back later) — `medium`, 120 seeds:

| per-agent absence rate | no coordinator, steps | coordinator, steps |
|---|---|---|
| 0% | 5 | 5 |
| 40% | 6 | 7 |
| 60% | 8 | 12 |
| 80% | **13** | **21** |

A real advantage, and the first one measured in this project. When 80% of agents are missing
the remaining 20% still make progress; when the coordinator is missing, nothing happens.

**Permanent failure** — `scaled`, 100 seeds. This is where the claim fails:

| per-agent failure rate/step | agents, not replaced | agents, **replaced** | coordinator, no standby | coordinator, **standby** |
|---|---|---|---|---|
| 3% | 79% | **100%** | 70% | **100%** |
| 6% | 51% | **100%** | 48% | **100%** |
| 12% | 15% | **100%** | 23% | **100%** |

Two things, both against the project.

First, **without replacement the two designs degrade together** — 79 against 70, 51 against
48 — and at the highest failure rate the coordinator does better, 23% against 15%. A failed
agent leaves its region with nobody to work on it; a failed coordinator stops everything but
leaves nothing permanently unowned.

Second, **with replacement both are perfect.** The first version of this experiment gave the
coordinator a standby and left failed agents unreplaced, producing a clean 100%-against-15%
result in the coordinator's favour. That was rigged: the project's own text says agents are
small, interchangeable and replaceable. Allowing both sides what the design already claims,
it is a wash.

Fault tolerance here is not a property of the design. It is a property of whether redundancy
was built in. A single point of failure is a design choice, not a consequence of having a
coordinator — and having many agents is not redundancy if each one owns a region no other
agent can take over.

The one remaining asymmetry is real but small: a replaced coordinator costs 2–3 extra steps
rebuilding its picture of the board, and a replaced agent costs nothing because it holds no
state. That is an argument for statelessness, which a coordinator can also adopt.

### B. A whole-board constraint — prediction wrong, and this one is a genuine win

"At most K distinct rooms may be used across the entire board." No region can compute that
from its own cells at any range. Recorded prediction: *the coordinator wins outright, and
the agents cannot represent the constraint without global state that amounts to a
coordinator anyway.*

Wrong. The agents read it as **one published number**, charged one cell of observation.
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
where it has been tested against the alternative and held. It is also the cheapest possible
mechanism: one number, no messages, no planner.

### C. A board too big for one agent to hold — 600 cells, same answer as 60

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
against time — four times cheaper observation for six times the steps. The agents sit at one
fixed point and cannot move along that trade-off. That is the only advantage for having a
coordinator found anywhere in this project.

### Where this leaves the project

Defensible, after four experiments and a fair comparison:

- **On solution quality, at every size tested from 8 to 600 cells, with and without agent
  failures: indistinguishable.** No crossing point exists on this problem family.
- **Fault tolerance is a wash** once both sides may replace a failed agent. The claim that
  this design survives failure better is not supported.
- **Two narrow real advantages for having no coordinator:** it degrades more gently when
  agents are *temporarily* missing (13 steps against 21 at 80% absence), and replacement is
  free because agents hold no state.
- **One real advantage for having a coordinator:** it can buy time with observation, or
  observation with time.
- **One genuine win, and it is the design's central claim:** a whole-board constraint needs
  a shared value, not an agent that sees everything. One number was enough.

Not defensible, and removed from CLAUDE.md: that this beats a coordinator, and that it
survives failures better.

### Caveats

- One problem family throughout — meeting scheduling built backwards from a known-good
  answer, with regions that barely affect each other. Every result is conditional on that,
  and rule 4 requires it.
- The coordinator is a single greedy agent with perfect memory of what it inspected. A
  coordinator that plans several steps ahead, or reasons about the whole board at once, was
  not modelled.
- Failure is modelled as an independent per-agent hazard. Correlated failure — the kind that
  actually happens — would probably favour the version without a coordinator, and was not
  tested.
