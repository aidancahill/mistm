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
- [ ] Fix the Goodhart bug: add a "duplicate meeting" signal. The catch: it's
      cross-slot, so it violates separability as stated. Options to explore:
      (a) make *meetings* the regions instead of slots, (b) keep slots but accept
      a bounded coupling and measure what it costs. This is the roadmap's endgame:
      "choosing the signal and defending it against gaming."
