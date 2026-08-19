# Lab notebook — pressure_field experiments

One row per experiment. Generate rows with `python3 harness.py --seeds 200 <knobs>`
(it prints a paste-ready row). Add what surprised you in the last column — that's
the part that compounds.

Baseline metric: **median ticks-to-solve over 200 seeds**, plus solve rate and
"gamed %" (fraction of solves where pressure==0 but meetings are duplicated/missing).

| knobs | solve rate | median ticks | gamed | what I learned |
|---|---|---|---|---|
| baseline (gapW=1 ovlW=5 thr=0.5 inh=2 bump=0.4 hl=5 prop=4) | 100% | 6 | 100% | Always solves the *proxy*, never the *intent*: every single solve has duplicate meetings. The signal is structurally gameable — gap/overlap sensors are per-slot, "meeting placed twice" is cross-slot, so no agent can see it. |
| same + NO-VALIDATE | 100% | 28 | 100% | Killing the gate didn't break it — it made it ~5× slower. Why it still converges: the activation threshold is a *second*, hidden gate. Once a slot's pressure drops below 0.5 it's never proposed on again, so the system ratchets downhill even applying random edits. Lesson: the gate isn't the only thing preventing chaos; threshold + separability also ratchet. On a *non-separable* problem this would likely diverge. |
| sig=coverage gapW=1 ovlW=5 dupW=3 thr=0.5 inh=2 bump=0.4 hl=5 prop=4 | 100% | 4 | **0%** | The Goodhart fix, and the diagnosis in row 1 was only half right. The sensors being per-slot is downstream; the root cause is arithmetic. 8 cells, 4 meetings → `gap_ratio` hits zero only when all 8 cells are full → pressure 0 *requires* ≥4 duplicates. The proxy didn't drift from the intent under pressure, it contradicted it by construction, so a clean solve was never reachable. Measuring **coverage** (every meeting placed once) instead of **occupancy** (every cell full) drops gaming 100%→0% *and* converges faster (median 6→4): the old signal was spending ticks filling cells the intent never wanted filled. |
| separability probe, both arms | — | — | — | Cost accounting for the fix. The `dup` term reads cross-region state, so coverage violates non-negotiable #4 outright: **28.8%** of accepted moves raise another region's pressure and **26.2%** raise TOTAL pressure (occupancy: 0.0% and 0.0%, provably). And yet coverage still solves 200/200, faster than the separable arm. So separability is *sufficient* for convergence, not *necessary* — at this scale the ratchet (threshold + inhibition + validate) absorbs ~26% globally-harmful accepted moves without diverging. Worth re-testing at 20 meetings before trusting it; the tolerance is probably scale-dependent. |
| ovlW=0.4 (overlap barely matters) | 4% | 3 | 100% | Solve rate collapses. A fully-booked slot with one double-booking has pressure 0.4 < threshold 0.5 → declared "fine" and frozen forever with a conflict in it. Weights and threshold interact: signal design isn't just about gradient *direction*, it must keep every real problem above the activation floor. |

## Scale series (2026-08-18)

Instances live in `problems.py` and are **planted**: a conflict-free schedule is laid
down first and the meetings read off it, so a perfect solution provably exists and a
low solve rate is the search failing, not the instance being unsatisfiable. All rows
are 200 seeds, max 500 ticks, random proposer.

| instance | meetings | cells | regions | cells/region | signal | solve | median ticks | gamed | collateral (neighbour / total) |
|---|---|---|---|---|---|---|---|---|---|
| toy | 4 | 8 | 4 | 2 | occupancy | 100% | 6 | **100%** | 0.0% / 0.0% |
| toy | 4 | 8 | 4 | 2 | coverage | 100% | 4 | 0% | **28.8% / 26.2%** |
| medium | 10 | 24 | 6 | 4 | occupancy | **0%** | — | — | 0.0% / 0.0% |
| medium | 10 | 24 | 6 | 4 | coverage | 100% | 9 | 0% | **22.4% / 19.5%** |
| scaled | 20 | 60 | 10 | 6 | occupancy | **0%** | — | — | 0.0% / 0.0% |
| scaled | 20 | 60 | 10 | 6 | coverage | 100% | 26 | 0% | **19.4% / 17.0%** |

### What the scale-up actually showed

**1. The broken signal's failure mode changes qualitatively with scale, and the toy
was the dangerous case.** At 4 meetings, occupancy solves 100% of the time in 6 ticks
and silently violates the intent on every single run. At 10 and 20 meetings it stops
solving at all: 0/200, hard-plateaued (identical final state at 200 ticks and at 3000,
so it is stuck, not slow), parked at median pressure 3.33 with 22 duplicate placements
and 3 meetings never placed. The reason is the same arithmetic as before, just past a
tipping point: zero gap pressure needs all 60 cells filled from 20 meetings, and the
overlap term outweighs the gap term long before that. So a signal that is merely
*wrong* looks *perfect* at small scale and looks *broken* at large scale. That is the
worst possible ordering — the regime where you would prototype is the regime where the
defect is invisible.

**2. The separability tolerance shrinks with scale, as predicted — but not for the
predicted reason.** The open item guessed the ~26% would shrink as regions multiply,
and it does (26.2% -> 19.5% -> 17.0% across toy/medium/scaled). The guess about
*why* was wrong. Region count is not the driver:

| instance | meetings | cells | regions | cells/region | collateral (neighbour) |
|---|---|---|---|---|---|
| toy | 4 | 8 | 4 | 2 | 28.8% |
| medium | 10 | 24 | 6 | 4 | 22.4% |
| tall | 20 | 60 | 10 | 6 | 23.4% |
| scaled | 20 | 60 | 10 | 6 | 19.4% |
| wide | 20 | 60 | 4 | 15 | 7.3% |
| huge | 20 | 60 | 2 | 30 | 1.8% |

`wide` and `tall` are the controlled pair: same 20 meetings, same 60 cells, same
30-person pool, differing *only* in how the board is partitioned. Cutting 10 regions
down to 4 **lowered** collateral (23.4% -> 7.3%), the opposite direction from the
scale series. So collateral does not track region count — it tracks **region size**,
monotonically, across every instance measured (2 -> 28.8%, 4 -> 22.4%, 6 -> ~19-23%,
15 -> 7.3%, 30 -> 1.8%). `huge` was run as a prediction rather than an observation:
region size 30 was expected to land below `wide`'s 7.3% before it was run, and did.

The mechanism is simple in hindsight. The only cross-region coupling coverage
introduces is the duplicate term, so a move causes collateral exactly when the other
copy of that meeting lives in a *different* region. Fatten the regions and more of
those pairs fall inside one region, where they are the region's own business.

**3. This contradicts non-negotiable #4's advice, read literally.** CLAUDE.md says
"If fixing one thing can break another, decompose further." At fixed board area,
decomposing *further* means smaller regions, which the table says makes cross-region
breakage strictly worse. The actionable version is the opposite: **re-cut so the
interaction falls inside a region**, which here means fewer, larger regions. Worth
correcting in CLAUDE.md rather than leaving as folklore.

**4. The worry that coverage would need explore/exploit to stay converged did not
materialise.** It solves 100% at every scale the proposer can actually search, and
still converges while a fifth of accepted moves are globally harmful. The wall it
eventually hits is not the signal, it is the **proposer**: on `dense` (20 meetings into
24 cells, so 83% of the board must be filled) only 0.5% of random single-cell proposals
are improving, because escaping needs a coordinated swap a single-cell edit cannot
express. Solve rate there is ~2-4%. That is the first instance worth pointing the LLM
arm at, and a much better test than the toy.

### Caveats on the above

- `wide` (87% solve), `huge` (10%), and `dense` (2%) do not fully converge, so their
  collateral figures are weighted toward the descent phase rather than the endgame.
  The monotonicity is clear but the exact percentages for those three are soft.
- Region count and region size are necessarily anti-correlated once cells and meetings
  are pinned (count x size = cells), so no experiment at fixed area can separate them.
  The claim is about how the board is *partitioned*, not about size in isolation.
- Two earlier attempts at this control failed and were discarded: cutting `scaled` to
  4 slots while holding the 12-person pool forces each slot to be a near-perfect
  matching, the instance becomes nearly unsolvable, and the measurement drowns in
  stalled runs. The 30-person pool in `wide`/`tall` exists to remove that interference.

## First live LLM arm (2026-08-18)

`dense` (20 meetings into 24 cells), coverage signal, 200-tick budget, matched
control. Haiku 4.5 because it was asked for; the request shape is probed per model,
so haiku runs without adaptive thinking or effort (the API reports both unsupported).

| proposer | seeds | solve | acceptance | stalled at | API calls |
|---|---|---|---|---|---|
| random | 200 | 3/200 (**1.5%**) | 7415/617496 (**1.2%**) | P=7.00, 3 unplaced | — |
| claude-haiku-4-5 | 3 | 1/3 (**33%**) | 224/6600 (**3.4%**) | P=6.50, 2 unplaced | 595 (64% from pool) |

**What this does and does not show.** The acceptance rate is the trustworthy number:
~2.8x better than random, measured over 6,600 proposals, and it is what the instance
was chosen to stress -- `dense` needs coordinated placements that random single-cell
sampling almost never hits. The solve rate is **not** trustworthy at n=3. Under the
control's 1.5% rate, seeing at least one solve in three runs happens ~4% of the time
by chance. That is suggestive and nothing more; it is one success, and quoting "33%
vs 1.5%" as a headline would be dishonest. The stall points barely separate either
(2 unplaced vs 3, overlapping ranges).

**Two harness bugs surfaced first, and both would have read as model failures.**
Worth recording because the first live run *looked* like a clean negative result:

1. A prompt->response cache made the proposer deterministic per region state. Once
   the gate rejected a region's candidates, the same rejected moves came back forever
   while random kept sampling. It measured as a 96% hit rate and a worse schedule
   than random (pressure 52 vs 9). Non-negotiable #7 broken by the cache, not the
   model. Fixed by pooling candidates and drawing them down across visits.
2. The capability probe walked the SDK's typed `ModelCapabilities` with `.get()`,
   raised on every lookup, and reported "supports nothing" -- accidentally right for
   haiku, a silent downgrade for opus.

The lesson generalises past this repo: when a swapped-in component underperforms, the
harness is a suspect before the component is. Both bugs were only visible because the
proposer reports its own call/hit/failure counts; with those hidden, the run produces
a confident, wrong conclusion about the model.

**Cost:** 595 calls / ~22 minutes for 3 seeds. Pooling served 64% of visits without a
call. That runtime is why the LLM arm cannot casually be run at 200 seeds, and why
the acceptance rate -- which converges far faster than solve rate -- is the metric
worth optimising the experiment around.

**Not yet run, and it is the interesting one.** This was the *fixed* signal. The
roadmap's actual bet is the occupancy arm: does a stronger proposer game a broken
signal harder than random search does? Nothing here answers that.

## Learning References

each reference slotted into the step it supports:

- [ ] (dOnly if the math feels shaky) 3Blue1Brown — exponentials and basic probability intuition.
      Run alongside Step 0, not as a blocker.
- [ ] Sutton & Barto, ch. 1–2 → Step 1 (build a bandit). The keystone: explore/exploit and Thompson sampling.
      It's also where the one college-level idea (the Beta distribution) lives,
      so this is your Tier-1 math learned in context instead of as a whole course.
- [ ] Your own ant-path build, then read the ACOpy source → Step 2. Write it first,
      read the clean reference after — that order matters;
      reading first robs you of the struggle that makes it stick.
- [ ] Dorigo & Stützle, Ant Colony Optimization → optional deepening around Steps 2–3,
      only if you want the canon. Not required to move forward.

## Open experiments (run these next)

- [ ] `--no-decay` — predicted: no effect, because fitness is written but never read
      (vestigial in the seed; becomes load-bearing only with probabilistic selection).
      Confirm, then it's evidence for the roadmap's "Next" step.
- [ ] `--inhibition 0` vs `--inhibition 10` — is inhibition pure overhead when
      proposals are cheap and validated?
- [ ] `--proposals 1` vs `--proposals 16` — exploration budget vs ticks-to-solve curve.
- [ ] `--threshold 0` — does removing the activation floor fix the ovlW=0.4 freeze?
      (And does it re-break NO-VALIDATE, per the ratchet theory above?)
- [x] ~~Fix the Goodhart bug~~ — DONE, see rows 4-5. Took option (b): kept slots as
      regions, accepted bounded coupling, measured the cost (28.8% of accepted moves
      raise a neighbour). Option (a) (meetings-as-regions) is still untested and would
      move the coupling rather than remove it — attendee conflict is cross-meeting.
- [ ] Scale to ~20 meetings / 6 rooms / 10 slots and re-run the separability probe.
      Prediction: the 26% globally-harmful tolerance shrinks as regions multiply,
      and coverage starts to need a real explore/exploit rule to stay converged.
- [ ] LLM proposer behind `--proposer llm|random`, run against BOTH signals.
      Prediction worth betting on: a stronger proposer makes the *occupancy* arm
      worse, not better — it finds the duplicate exploit faster and more reliably
      than random search does. If that holds it's the sharpest result in the repo:
      generator strength is only safe to the extent the verifier is correct.
