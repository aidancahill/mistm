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
