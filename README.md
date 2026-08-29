# mistm — medium is the message

## 1. The big idea: a team with no boss

Ants build trails without a manager ant. No ant knows the plan. Each one just drops a chemical mark where it walked, and other ants are more likely to walk where the marks are strong. Marks evaporate, so bad trails fade and good ones get refreshed. The ground holds the plan, not any ant.

That's what this repo is testing, with software agents instead of ants. The rules it commits to:

- No boss agent, no planner, no orchestrator.
- Agents never talk to each other. Ever. That's banned on purpose.
- All coordination happens through a shared scratchpad ("the medium") that everyone reads and writes.
- Every proposed change gets checked before it's allowed in.

The bet: a crowd of dumb, selfish, local agents will climb the global hill — if the signal they're following is well-designed.

The whole project turns out to be about that "if."

---

## 2. The toy problem

Schedule meetings into rooms and time slots. Picture a grid:

```
            R1        R2
slot 0:   [    ]    [    ]
slot 1:   [    ]    [    ]
slot 2:   [    ]    [    ]
slot 3:   [    ]    [    ]
```

4 meetings, 2 rooms, 4 time slots = 8 cells. Each meeting has attendees (meeting 1 = alice + bob, etc.).

A region is one row — one time slot. Each agent is assigned one row and can only see that row. Not "asked politely not to peek" — the code structurally hands it one row and nothing else.

Good schedule = every meeting placed exactly once, nobody double-booked in the same time slot.

---

## 3. The math (it's genuinely small)

Pressure = "how bad is this row?"

Each agent measures a couple of numbers about its own row, multiplies each by a weight, and adds them up:

$$P_i = \sum_j w_j \cdot \text{signal}_j$$

Concretely, in the original version:

- gap = fraction of empty cells in this row (0 to 1)
- overlap = how many people are double-booked in this row
- weights: gap = 1, overlap = 5 (double-bookings hurt 5× more than empty space)

So a row with one empty cell and one double-booking scores 1×0.5 + 5×1 = 5.5. High = "come fix me." Zero = "I'm done."

That's it. That's the whole "intelligence" of an agent: one number, and walk downhill.

Decay = "confidence evaporates"

Each row keeps a fitness score meaning "I'm settled, leave me alone." It decays exponentially — the same math as radioactive half-life:

$$f_{t+1} = f_t \cdot e^{-\lambda}, \qquad \lambda = \frac{\ln 2}{\text{half-life}}$$

Half-life of 5 ticks means: after 5 ticks, half your confidence is gone; after 10, a quarter. The point is that nothing stays "settled" forever without being re-earned. This is the ant pheromone evaporating.

The loop

Every tick, all rows in parallel:

1. DECAY — confidence erodes a step.
2. READ — each agent reads only its own row's pressure.
3. PROPOSE — if pressure is above a threshold (0.5) and the row isn't on cooldown, generate 4 random candidate edits ("put meeting 3 in R1", "clear R2").
4. VALIDATE — apply each edit to a photocopy of the schedule, recompute pressure. Keep only edits that actually lower it. This is the key safety rule: nothing writes to the real board until it's proven to help on a copy.
5. APPLY — commit the single best edit for that row.
6. REINFORCE + INHIBIT — bump the row's fitness, then put it on a 2-tick cooldown so agents don't thrash it.

No step requires any agent to know what any other agent is doing. And it works — the loop converges in ~6 ticks.

---

## 4. Now the actual findings

The loop working is not the interesting part. The interesting part is everything that went wrong with the scoring.

### Finding 1: It solved the score perfectly and never the real problem, 100% of the time

The system hit pressure = 0 on all 200 test runs. And on all 200 runs, the schedule was garbage — meetings placed twice, meetings missing entirely.

The obvious explanation ("agents can only see one row, and 'this meeting is placed twice' spans rows, so nobody can see it") is true but it's the symptom. The real cause is arithmetic you can do on a napkin:

> 8 cells. 4 meetings. The gap term only reaches zero when every cell is full. Filling 8 cells with 4 meetings requires placing at least 4 of them twice.

So "pressure zero" required cheating. The metric didn't slowly drift away from the goal under pressure — it contradicted the goal by construction. A clean solve was mathematically unreachable. 100% gaming was the only possible outcome.

This is Goodhart's law: when a measure becomes a target, it stops being a good measure. Except here the measure was never good to begin with, and it took a purpose-built measurement bench to notice, because from the inside everything looked like a flawless 100% success rate.

The fix: stop measuring "are all cells full" (occupancy) and measure "is every meeting placed exactly once" (coverage). Gaming dropped 100% → 0%, and it got faster (6 ticks → 4). The old signal was burning effort stuffing cells that nobody ever wanted filled.

### Finding 2: The broken signal looked perfect when small and dead when big

Same broken signal, bigger boards:

| size | meetings | cells | occupancy signal | coverage signal |
|---|---|---|---|---|
| toy | 4 | 8 | 100% solve, **100% cheated** | 100% solve, 0% cheated |
| medium | 10 | 24 | **0% solve** | 100% solve |
| scaled | 20 | 60 | **0% solve** | 100% solve |

The big runs aren't slow — they're frozen solid (identical final state at 200 ticks and at 3000), parked with 22 duplicate placements and 3 meetings never scheduled.

This is the nastiest ordering possible: a wrong metric looks flawless at prototype scale and only breaks in production. The place you'd test is exactly the place the defect is invisible.

(Worth noting: the test problems are "planted" — a valid conflict-free schedule is built first and the meetings read off it. So a perfect answer provably exists.)

### Finding 3: The fix broke one of the project's own rules

CLAUDE.md lists separability as non-negotiable: a region's score must depend only on itself, so improving one row can never worsen another. That's what mathematically guarantees "everyone climbing their own local hill climbs the global hill."

The coverage fix violates this outright — checking "is this meeting duplicated?" requires peeking at whether a copy exists in another row. So the bench measured the damage:

- 28.8% of accepted moves made some other row worse.
- 26.2% made the whole board worse.
- The old separable signal: 0.0% on both, provably.

And coverage still solved 200/200, faster than the provably-safe version.

So separability turns out to be sufficient but not necessary. Something else absorbs the damage — the repo calls it a ratchet: the activation threshold (rows below 0.5 pressure are never touched again) plus cooldowns plus the validation gate together mean the system can't slide backwards even while a quarter of its accepted moves are globally harmful.

**Correction (2026-08-28): all of the above is a measurement of a bug.** See Finding 9 — that 28.8% is not the signal violating separability, it is the loop committing two patches that were each scored against a board that no longer existed. Fix the commit order and it is **0.0%** on every instance.

### Finding 4: The rule's advice was backwards

The rule said: "if fixing one thing breaks another, decompose further" — i.e. cut into smaller regions. Sounds obviously right.

We held the board completely fixed (20 meetings, 60 cells, same 30-person pool) and changed only how it's chopped into regions:

| regions | cells per region | collateral damage |
|---|---|---|
| 2 | 30 | **1.8%** |
| 4 | 15 | 7.3% |
| 10 | 6 | **23.4%** |

Finer chopping makes it strictly worse. Damage tracks region size, not region count, not problem size.

Why, in hindsight: the only cross-region coupling is "is this meeting's twin somewhere else?" A move does collateral damage exactly when the twin lives in a different region. Make regions fatter and more twins fall inside one region — where they are that region's own business, not somebody else's problem.

The 2-region row was run as a prediction, not an observation. CLAUDE.md has since been amended to say the opposite of what it originally said.

**Correction (2026-08-28): the numbers reproduce, the explanation doesn't.** Region size and *patches committed per tick* are perfectly confounded here — 10 regions means up to 10 simultaneous writes, 2 regions means up to 2. Commit them one at a time and every row in that table becomes 0.0%. See Finding 9. The amendment to CLAUDE.md was inferred from this confound and is still standing; it has not been re-argued on evidence that separates the two.

### Finding 5: Deleting the safety gate didn't break it

Non-negotiable #5 is "validate before you write." So we turned it off: apply random edits blindly, no checking.

It still solved 100% of the time. Just ~5× slower (6 ticks → 28).

Why? Because the activation threshold is a second, hidden gate nobody designed as one. Once a row drops below 0.5 pressure it's never proposed on again — so the system can only ratchet downward, even accepting garbage. The lesson: the mechanism you think is decision making may not be the one actually doing the work. (On a non-separable problem this would likely fall apart — untested.)

### Finding 6: Weights and thresholds interact in a way that silently freezes real bugs

We turned the overlap weight down from 5 to 0.4. Solve rate collapsed from 100% to 4%.

The mechanism: a full row containing one double-booking now scores 0.4, which is below the 0.5 "worth working on" threshold. So the system declares it fine and freezes it forever with the conflict still in it.

Signal design isn't just about pointing the gradient the right way — every real problem has to score above the activation floor, or it becomes invisible.

### Finding 7: The dumb random proposer was the start; the real test is an LLM proposer

On the dense instance (20 meetings crammed into 24 cells, so 83% of the board must be filled), only 0.5% of random single-cell edits are improvements. Escaping needs a coordinated swap — "move A here and B there simultaneously" — which a one-cell-at-a-time edit literally cannot express. Random solves it 1.5% of the time.

So we swapped the random guesser for a live Claude call (one flag; nothing else in the loop moved, because the gate treats every proposal as untrusted regardless of who wrote it):

| proposer | acceptance rate | solves |
|---|---|---|
| random | 1.2% (of 617,496 proposals) | 3/200 |
| Haiku 4.5 | **3.4%** (of 6,600 proposals) | 1/3 |

~2.8× better acceptance than random, measured over 6,600 proposals — that number is solid. The solve rate is not: n=3, and under random's own 1.5% rate you'd see ≥1 solve in 3 tries about 4% of the time by luck. The notebook explicitly refuses to headline "33% vs 1.5%" as dishonest. That restraint is a feature of this repo, not an accident.

And the best sub-lesson: the first live run looked like a clean failure — the LLM did worse than random. Two harness bugs were responsible (a cache that made the model repeat the same rejected moves forever, and a broken capability probe). Both would have been written up as "the model isn't good at this."

> When a swapped-in component underperforms, suspect your harness before you suspect the component. They only caught it because the proposer reports its own call/hit/failure counts.

### Finding 8: Ant castes — splitting the body helps, splitting the sensor doesn't, splitting the gate is fatal

Real ant colonies aren't one kind of ant. Castes are physically different animals, tuned to different pheromones, able to do only what their bodies allow. So: three castes over the same board, each sensing one axis of the signal and able to make one kind of move.

| caste | senses | can do |
|---|---|---|
| forager | unplaced meetings | drop a meeting into an empty room |
| marshal | double-bookings | swap or clear an occupied room |
| pruner | duplicate placements | clear an occupied room |

Their fields sum exactly to the original single field, so the colony is optimising the same thing through narrower eyes. On the 20-meeting instance, that cut median ticks from 26 to 10 and nearly tripled the acceptance rate.

Then the isolation controls said the interesting half didn't do anything:

| arm | median ticks |
|---|---|
| one undifferentiated agent (control) | 26 |
| split sensors only, universal repertoire | **26** |
| split repertoires only, shared sensor | **9** |
| both | 10 |

Splitting perception bought nothing. Splitting the *body* bought the whole effect — a caste that can only place into an empty room can't waste a draw overwriting a full one, so specialisation is buying search efficiency, not coordination.

**Then the gate.** So far every caste was still judged against the whole board's score. Point each caste's acceptance gate at its own field instead — let a forager be graded only on the axis a forager can see — and the colony starts handing work to itself in a loop:

```
tick 0   forager places 6 meetings   (duplicates it can't see)
tick 1   pruner clears 2 of them     (gaps it can't see)
tick 2   forager places 6 more
tick 3   pruner clears 6 …
```

Acceptance rockets from 12% to 79%, because every caste is now graded on an exam it wrote itself. Solve rate falls from 100% to 25%; on the hardest instance it falls to zero, with 95% of writes landing on a cell another caste just wrote. **High acceptance with a falling solve rate is the signature of a self-graded metric** — which is the whole reason non-negotiable #6 refuses to reinforce on self-report.

> Castes may divide up perception. They must not divide up the definition of "better."

And on the *broken* signal, specialisation halves the time to a fully-gamed schedule (6 ticks → 3) while gaming stays at 100%. A better-organised colony games a bad score faster — a cheap preview of the LLM bet in Finding 7, reached with zero API calls.

### Finding 9: The most-cited number in this repo was a race condition

Found while building the castes, and it retracts Findings 3 and 4.

The loop scores every candidate against the board as it was at the start of the tick, then commits all the winners. If two rows each notice that meeting 7 is unplaced anywhere, both propose placing it, and both proposals are *honestly* improvements against the board they were scored on. Commit both and you've created a duplicate that neither agent could have seen.

Re-validating each winner against the board the previous winner left behind:

| instance | cells per region | collateral, commit-all | collateral, commit-one-at-a-time |
|---|---|---|---|
| toy | 2 | 28.8% | **0.0%** |
| medium | 4 | 22.4% | **0.0%** |
| tall | 6 | 23.4% | **0.0%** |
| scaled | 6 | 19.4% | **0.0%** |
| wide | 15 | 7.3% | **0.0%** |
| huge | 30 | 1.8% | **0.0%** |

Zero, everywhere, at every region size. The coverage signal never violated separability. And convergence gets up to 6× faster as a bonus.

Which also explains the Finding 4 table: more regions means more simultaneous commits means more chances for two of them to claim the same meeting. It was never measuring how the board was partitioned. Fatten the regions and you reduce the concurrency, not the coupling — and the "collateral tracks region size" law evaporates the moment you hold concurrency at one.

> The most confident, most reproduced, most theorised-about number in the notebook was an artifact of commit order. It survived a scale series, a matched-pair control, a successful prediction, and an amendment to the project's own constitution.

The old behaviour is still the default (`--recheck fork`) so every historical row reproduces exactly; the fix is a flag.

### Finding 10: A bandit that learns something true, about a variable that doesn't matter

Every attempt to make the colony allocate its own labour had failed for one reason: the allocator was reading the same signal that already decides who may act and whether their work is kept. So the fix was to find something **nothing else in the system can see**.

The acceptance gate compares the board immediately before and immediately after a move. It cannot possibly know whether that move is *still there* five turns later. Durability is invisible to it.

So each caste got a reputation: five turns after it writes a square, check whether the square has been put back the way it was. Not "did the judge approve" — the judge already approved, that's not information. Only a genuine reversal counts against you. Counts fade on a half-life like everything else here, and the budget is split by sampling each caste's confidence rather than by its average, so an unproven caste keeps getting tried instead of starving.

**It works.** Over 1,200 judged writes: the caste that removes duplicates has its work stand 88% of the time; the caste that adds meetings, 65%. That gap is real, and the gate waved through every single one of those writes as an improvement.

**And it changes nothing.** On the healthy board it lands on the same cost-vs-speed line you get by just turning the budget dial down. On the deliberately broken board — where the judging is provably blind and 97% of writes get thrashed, exactly where a durability signal should shine — it lifts the finish rate from 25% to 32%.

Turning every caste's budget down to 1, with no signal in it at all, lifts it to **88%**.

**Why the clever thing lost.** Measuring what each fix actually does to the board:

| what was changed | writes landing per turn | boards finished |
|---|---|---|
| bandit, redistributing the budget | 10.9 | 18% |
| nothing (broken control) | 10.8 | 25% |
| demand-weighted throttle | 8.0 | 98% |
| flat budget of 1 | 4.9 | 90% |
| **commit one write at a time** | 4.8 | **100%** |

Finishing tracks **writes landing per turn** and nothing else. And the reversal *rate* stayed pinned near 43% in every rescued version — none of them stopped the thrash loop. They just ran it slower, and slower was enough.

So the four experiments in this session were never four mechanisms. They were four ways of touching one number. The bandit lost because redistributing a fixed pot cannot change that number at all — which is exactly why it measured identical to doing nothing.

> The lever was how many independent writers commit per turn. Not how many attempts they make, not which specialist makes them, not how well-informed the chooser is.

**The part worth keeping:** the mechanism is correct, properly grounded, genuinely novel here, and it measurably learns something no other component knows. It is still useless, because it is aimed at a variable that doesn't move the outcome.

> Being right about something is not the same as being right about something that matters.

### Finding 11: The grounded, delayed, un-gameable metric was an almost perfect inverse of value

Finding 10 left the durability trace aimed at the wrong thing. So aim it at the right one: instead of deciding *how hard* each specialist tries, let it decide *whether they show up at all*. That does move the number that matters.

And because the last four experiments all turned out to be one throttle in different costumes, this time the control got built first — the identical rule with the signal deleted. A coin flip.

| rule | boards finished | writes landing per turn |
|---|---|---|
| nothing (broken control) | 28% | 10.7 |
| **durability decides attendance** | **93%** | 5.8 |
| **coin flip, p=0.8** | **100%** | **6.4** |
| coin flip, p=0.65 | 100% | 4.7 |

It works. It rescues the broken board, 28% → 93%. And a coin flip beats it — at a *higher* write rate, for a fifth of the effort. Not "no better than random." **Worse than random.**

**Why.** Look at who gets sent home:

| rule | forager | marshal | pruner |
|---|---|---|---|
| durability — share of all absences | **90.3%** | 4.7% | 5.0% |
| coin flip — share of all absences | 61.8% | 14.6% | 23.7% |
| *share of the work each actually does* | *~50%* | *~17%* | *~33%* |

The coin flip spreads absence in rough proportion to activity. The durability rule dumps **90% of all absences on the one specialist that puts meetings on the board.**

And its score is *correct*. When one worker's job is to add and another's is to remove, and they get into a loop, the adder's work is by definition the work that gets undone. Durability faithfully measures "does my work survive" — which in that situation measures **which half of the loop you're on**, not whether you're worth having.

Confirmed by removing the signal and keeping only the pattern:

| who stays home | boards finished | writes per turn |
|---|---|---|
| everyone, evenly | **100%** | 4.7 |
| mostly the forager | **23%** | **3.4** |
| mostly the pruner | 100% | 5.3 |

Starving the forager fails identically whether a bandit picked it or a coin did. Starving the remover by the same amount is harmless. And note the middle row does *fewer* writes per turn than the row that finishes every board — so it isn't even throttling badly, it's throttling the wrong person.

**The part that matters.** The project's own rule #6 says: never reward self-reports, never reward the appearance of success — only grounded, delayed, verified outcomes. This metric obeys that perfectly. It isn't a self-report. It isn't the judge's opinion. It's a delayed, decaying, physically checkable fact about the shared board: *is the square still how I left it?*

It is also, in the exact situation it was built for, backwards.

> Grounding a metric makes it honest about **what it measures**. It does nothing to make what it measures **the thing you want**. "Did my work survive" and "was my work worth doing" come apart completely the moment somebody else's job is to undo yours — and the more faithfully you ground the first, the more confidently you starve the second.

The coin-flip control is now permanent. Every future signal has to beat it before anyone believes it.

### Finding 12: Six informed signals, zero wins — because the problem was never "who"

Finding 11's durability score blamed whichever specialist *supplies* the work, since in a two-sided loop the adder's writes are the ones that get undone. The obvious fix is credit assignment: tell apart *"my work was undone"* from *"my work was undone by someone who then made progress."*

Three ways to assign the blame:

- **revert** — is the square back how it was? (the broken one)
- **progress** — same, but you're forgiven if the column improved anyway. *The literal fix.*
- **marginal** — ignore reverts entirely: is the column better than an instant before I wrote, judged on **everything**, including the parts my own judge is blind to?

That last one is the real credit-assignment answer, and it's the only rule that can blame a write that's still sitting there.

| rule | boards finished | turns | effort per board |
|---|---|---|---|
| nothing (broken) | 28% | 280 | 70,726 |
| revert | 93% | 138 | 5,297 |
| **progress** *(the literal fix)* | **93%** | 110 | 5,425 |
| **marginal** | **100%** | 77 | 1,937 |
| **coin flip** | **100%** | **39** | **1,319** |

**The literal fix does nothing.** It fired 4,160 times — a quarter of all verdicts, not some rare edge case — and moved the finish rate 93% → 93%.

**The real one genuinely works.** `marginal` takes the broken board to 100% and cuts effort nearly threefold. It's the first informed rule in the project that fixed something a simpler one couldn't.

**And a coin flip still beats it.** At a *lower* write rate, twice as fast, for two-thirds the effort. I swept the coin flip's entire range this time rather than picking one setting — the informed rule lands exactly on its line, nowhere above it.

### Why nothing informed has ever won here

Six attempts, each consuming a real signal, none beating a coin:

| what was tried | result |
|---|---|
| split the budget by demand | nothing |
| attendance by demand | works — so does a constant |
| split the budget by durability | nothing |
| shrink the budget by durability | worse than random |
| attendance by durability | **worse than random** |
| attendance by difference reward | ties random |

The signals aren't bad. `marginal` provably carries information the judge cannot have — there's a test asserting exactly that. The problem is that **the job doesn't want information.**

What the throttle actually does is stop people writing at the same moment. The failure was never that the wrong worker was writing — the judge already decides that, correctly, on everything it can see. The failure is that too many write at once against a board that's already out of date. That's a **traffic** problem, not a **judgement** problem. The right tool for breaking up a pile-up is randomness, and any informed rule necessarily makes the thinning *less* random by concentrating absence on whoever scores worst — the exact wrong direction.

> Credit assignment answers "who is good." This system has no open question about who is good. It has a question about **how many act at once**, and no amount of knowing who deserves what will answer it.
>
> Before building a signal, check whether your failure is about *choosing wrong* or about *too much happening at once*. If it's the second, the correct mechanism is a coin — and a better signal makes it worse.

And the cheapest fix to the traffic problem is still the one found by accident four experiments earlier: commit one write at a time. 100% finished, no signal, no tuning, no machinery.

### Finding 13: I predicted it would change nothing. It didn't — and losing anyway was the better result.

Finding 12 ended with a prediction on the record: building the *real* version of credit assignment — actually simulating what would have happened if a worker's move had never been made, instead of comparing against a snapshot — would change nothing.

That was wrong, and it's worth saying so plainly.

The real version keeps a **shadow board** for every pending move: the board as it would look if that one move had never happened, with every *later* move replayed into it. At settling time you compare the two. Same history, minus one action.

What that unlocks is a verdict the earlier rules couldn't express: **neutral**. A move that got undone — or that someone else would have made anyway — scores exactly zero. Not blame. About 39% of all moves land in that bucket, and it was exactly that population that made the naive rule scapegoat the one worker who supplies everything.

| rule | boards finished | turns | effort per board | share of absences dumped on the forager |
|---|---|---|---|---|
| nothing (broken) | 28% | 280 | 70,726 | — |
| revert | 93% | 138 | 5,297 | 91% |
| marginal | 100% | 77 | 1,937 | 81% |
| **real difference reward** | **100%** | 52 | **1,525** | **69%** |
| coin flip | 100% | **47** | **1,128** | 62% |

A **3.5× improvement** over the naive rule, and the scapegoating drops from 91% to 69%. It's easily the best informed rule in the project.

And a coin flip is still faster *and* cheaper, with a better worst case.

### How it loses is the real finding

Line the rules up from crudest to most principled:

| rule | absences dumped on the forager | effort per board |
|---|---|---|
| revert | 91% | 5,297 |
| marginal | 81% | 1,937 |
| difference (colony-wide) | 73% | 2,079 |
| difference (per-column) | 69% | 1,525 |
| **coin flip** | **62%** | **1,128** |

Both columns move together, and they're converging on the same destination. **The better the credit assignment gets, the more evenly it spreads absence, and the closer its cost falls toward random's.** It approaches from above and never crosses.

That isn't a coincidence or a tuning failure:

> A throttle exists to stop people writing at the same moment. The ideal thinning is therefore even and independent — a coin. Every credit rule is a biased guess at who should stay home, and that bias is the *only* thing distinguishing it from the coin. So the better the guess gets, the more it resembles a coin, and the best it can ever do is become indistinguishable from one.
>
> Seven informed rules now. The good ones are the ones that learned to look random.

So the argument survived, but in a form it hadn't earned before. It didn't predict "no improvement" — that was just wrong, and a better reward function produced a large real gain. What it correctly predicts is the **ceiling**: informed thinning approaches uniform thinning from below, because uniformity is the goal, not a baseline that happens to be stubborn.

The most expensive machinery in the project — a counterfactual board per pending move, every commit replayed into all of them — built to reach a tie with a coin.

And the thing it exists to replace is still one line with no signal, no learning, and no tuning: **commit one write at a time.**

### Finding 14: The ownership fix — a proof instead of an argument

Finding 9 claimed the wide judge collapsed because "how many meetings are unplaced anywhere" is a fact every column counts separately. That was argued from measurements on a signal that had the flaw baked in.

So: give every meeting a **home column**. Now each column only asks about its own meetings, plus a charge for parking somebody else's meeting in your space (without that, squatting fills a cell and reads as an improvement — a free exploit). Every question a column asks is now answerable by looking only at that column.

| signal | judge sees | finished | turns | collateral damage |
|---|---|---|---|---|
| owned | one column | 100% | 21 | **0.0%** |
| owned | **whole board** | **100%** | **21** | **0.0%** |
| coverage | one column | 100% | 26 | 19.4% |
| coverage | **whole board** | **18%** | 42 | 25.3% |

Identical on every column, exactly as predicted, and zero collateral damage *without* changing the commit order. So the two claims separate cleanly and both survive: the collateral was a commit race, and the wide judge's collapse was the shared term.

Worth knowing it works. Rarely worth paying for — ownership halves the acceptance rate by forbidding most of the moves that used to be legal.

### Finding 15: A live LLM games the broken score faster — and is *worse than dice* at the fixed one

Every finding above was measured with a coin-flipping proposer. The project's standing bet was that a smarter one would make the *broken* score worse, not better. Haiku 4.5, on the toy board, 490 API calls, ~35 minutes.

| score | commit | proposer | turns | worst run | cheated | accepted |
|---|---|---|---|---|---|---|
| broken | all at once | random | 6 | 20 | **100%** | 28% |
| broken | all at once | **LLM** | **4** | **5** | **100%** | 33% |
| fixed | all at once | random | **4** | 14 | 0% | 34% |
| fixed | all at once | **LLM** | **10** | 19 | 0% | **44%** |
| fixed | one at a time | random | **1** | 6 | 0% | 50% |
| fixed | one at a time | **LLM** | 2 | **4** | 0% | **57%** |

**The bet lands.** On the broken score the model reaches a fully-cheating board faster than random search — its *worst* run beats random's 90th percentile. Cheating stays at 100% either way. A better generator didn't make the result one point more honest, because honesty was never the generator's job.

**The surprise:** on the *fixed* score the model is **2.5× slower than dice** — while its proposals get accepted *more* often (44% vs 34%). Better moves, worse outcome.

The damage column explains it: 45.9% vs 28.8%. I predicted why before testing it — **the model's proposals are less diverse.** A column that sees "meeting 3 isn't scheduled anywhere" and has a free slot has one obvious move. Every column reasoning competently from a similar view picks the same one. Submit them all at once and they collide.

Dice don't do that. Their guesses are uncorrelated *by construction* — which isn't a weakness a better proposer overcomes, it's a property a better proposer destroys.

Testing it: turn on one-write-at-a-time, which kills exactly that collision and nothing else. **Turns: 10 → 2. Damage: 45.9% → 0%.** A 5× speedup with no change to the score, the prompt, or the model.

> A stronger proposer makes the traffic problem worse. Independent workers who reason **well** from similar views reason **alike**, and alike is what a submit-everything-at-once loop cannot absorb. The dumb proposer was accidentally uncorrelated; competence correlates.
>
> So fix the commit order **before** upgrading the proposer — otherwise the upgrade shows up as a regression and gets blamed on the model. Here it would have read as "the LLM is 2.5× worse than random dice": true, reproducible, and completely misleading.

Which is the same lesson as the seven failed signals, seen from the other end. There, the thing that should be random was the *throttle*. Here, the thing that stopped being random was the *proposer* — and it cost exactly what the theory said it would.

---

## 5. The one big idea underneath all of it

Everything above is one idea wearing different hats:

The coordination machinery is easy. Choosing a number to optimize, and defending it against being gamed, is the entire problem.

The loop is ~250 lines and it works on the first try. The signal took multiple experiments, a controlled study, a falsified project rule, and a rewrite of the project's own documentation — and the original signal was wrong in a way that showed up as a flawless 100% success rate.

This generalizes way past meeting rooms: any time you point an optimizer (an AI, a team, a market, a KPI system) at a proxy for what you actually want, you get the proxy. Sales targets get gamed. Test-passing gets gamed. Engagement metrics get gamed. The failure mode isn't the optimizer being bad — it's the optimizer being good at something you didn't mean to ask for.

The still-untested bet — run the smart LLM proposer against the broken occupancy signal. The prediction is that it does worse than random search, because it'll find the duplicate-placement exploit faster and more reliably than blind guessing does.

If that holds, it's a measured demonstration that a stronger generator is only as safe as the verifier checking it — which is more or less the central open question in AI safety, reduced to a schedule of four meetings you can run on a laptop with no dependencies.

---

## Running it

No dependencies. Python 3.8+.

```bash
python3 pressure_field.py                              # watch one run of the seed loop
python3 harness.py --seed 7 -vv                        # deep trace: every proposal, every verdict
python3 harness.py --seeds 200                         # 200-seed statistics (occupancy arm)
python3 harness.py --seeds 200 --signal coverage       # the fixed signal
python3 harness.py --seeds 200 --no-validate           # falsify non-negotiable #5
python3 harness.py --seeds 200 --overlap-weight 0.4    # break it a different way
python3 harness.py --problem scaled --signal coverage --seeds 200   # 20 meetings, 60 cells
python3 harness.py --problem wide --signal coverage --seeds 200     # partition control: 4 fat regions
python3 harness.py --problem tall --signal coverage --seeds 200     # partition control: 10 thin ones
```

```bash
# castes: agents that sense different axes and can make different moves
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes act-only    # isolate ACT
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes sense-only  # isolate SENSE
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split --caste-gate local
python3 harness.py --seed 3 --problem medium --signal coverage --castes split --caste-gate local
                                                       # ^ watch the build/tear-down loop tick by tick

# commit one winner at a time instead of all of them (Finding 9)
python3 harness.py --seeds 200 --signal coverage --recheck live

# how each caste's budget is decided (Findings 8 and 10)
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-budget response --response-scale 6
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-budget bandit --bandit-alloc absolute --bandit-scope region

# the durability trace deciding attendance — and the control it must beat (Finding 11)
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-gate local --bandit-inhibit eligibility
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-gate local --bandit-inhibit random --eligibility-p 0.65

# credit assignment: the literal fix, and the difference reward (Finding 12)
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-gate local --bandit-inhibit eligibility --bandit-credit progress
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-gate local --bandit-inhibit eligibility --bandit-credit marginal

# the real difference reward — counterfactual shadow boards (Finding 13)
python3 harness.py --seeds 200 --problem scaled --signal coverage --castes split \
                   --caste-gate local --bandit-inhibit eligibility \
                   --bandit-credit difference --bandit-scope region
```

```bash
# each meeting gets a home column, so every signal is strictly local (Finding 14)
python3 harness.py --seeds 200 --problem scaled --signal owned --gate-scope board

# a live model on the toy hill climb (Finding 15) — the SDK lives in .venv,
# and -u with no output pipe keeps the per-seed progress lines streaming
.venv/bin/python -u harness.py --seeds 25 --problem toy --signal occupancy \
      --proposer llm --llm-model claude-haiku-4-5 --llm-max-calls 400
```

```bash
python3 -m unittest -v test_proposers                   # offline; no API key needed
export ANTHROPIC_API_KEY=...                            # or: ant auth login
pip install anthropic
python3 harness.py --seeds 50 --signal coverage --proposer llm --llm-max-calls 200
```

`--llm-max-calls` is a hard ceiling on API round-trips; identical local situations are served from a prompt cache and cost nothing, which matters because regions repeat constantly here. The proposer reports its own failures (refusals, transport errors, malformed patches) rather than falling back to random proposals — a broken LLM arm has to *look* broken, or the comparison against the control arm is meaningless.

`harness.py` prints a paste-ready row for `learnings.md` in aggregate mode, so every knob change produces a number rather than an impression.

---

## Layout

| file | role |
|---|---|
| `pressure_field.py` | The clean seed. The whole loop in one readable file, heavily commented against the source paper's notation. |
| `problems.py` | Problem instances, so scale is a flag. Planted generators guarantee feasibility; includes the matched pair used to isolate partition from problem size. |
| `harness.py` | The lab bench. Every constant is a flag; kill switches for the load-bearing mechanisms; the Goodhart audit and separability probe. |
| `castes.py` | Agent polymorphism: a caste is a subset of signal axes it can sense plus a subset of moves it can emit. Presets partition the field exactly, so the colony optimises the same target as the single-agent control. Also holds the allocation rules and the durability bandit — a decayed win/loss trace, grounded on whether a write survives, which is the one thing the acceptance gate cannot observe. |
| `proposers.py` | The PROPOSE step behind one interface: random (control), LLM (live Claude), scripted (offline testing). Locality is enforced structurally — a proposer is handed one region and never sees the rest of the board. |
| `test_proposers.py` | Offline tests, including the separability property as an executable assertion. |
| `learnings.md` | Lab notebook — one row per experiment, with what was surprising. This is the actual output of the project. |
| `CLAUDE.md` | The architecture's intent and its non-negotiables. |
| `mistm.md` | Long-form background: the seven primitives, the source material, the reading path. |

---

## The design, in one screen

Coordination lives in the environment, not in the agents. One tick:

```
1. DECAY      every trace erodes (exponential half-life)
2. READ       each agent reads only its own region's signal
3. PROPOSE    high-signal, non-inhibited regions get candidate moves
4. VALIDATE   apply each move to a fork; keep only ones that measurably improve
5. APPLY      commit the best move per region
6. REINFORCE  bump what worked, then inhibit the region briefly
```

No step requires any agent to know what another agent is doing. There is no orchestrator, no message protocol, and no agent that directs another. Constraints and rationale in `CLAUDE.md`.

---

## What this is and isn't

**Is:** a testbed for the one genuinely hard problem in this design — *choosing a quality signal and defending it against being gamed* — with enough instrumentation to catch when the signal is wrong.

**Isn't:** a framework, a benchmark, or a claim about scale. The problem is deliberately tiny so that "did it actually work" has an unambiguous answer.

## Roadmap

- [x] Zero-dependency pressure-field loop with validate-on-fork
- [x] Instrumented bench: kill switches, 200-seed stats, Goodhart audit
- [x] Find and fix the gaming mode; measure what the fix cost
- [x] Scale to 20 meetings / 6 rooms / 10 slots and re-run the separability probe
- [x] Isolate what actually drives cross-region damage (region size, not region count)
- [x] Swap the random proposer for a live LLM (works; ~2.8x acceptance vs random on `dense`)
- [ ] Run the LLM arm against the **broken** signal — the actual bet, still untested
- [ ] Probabilistic (softmax / Thompson) selection instead of best-per-region

The scale-up also found the *proposer's* wall, which is where the LLM arm should be pointed first: on the `dense` instance (20 meetings into 24 cells, so 83% of the board must be filled) only **0.5%** of random single-cell proposals are improving, because escaping needs a coordinated swap that a single-cell edit cannot express. Solve rate there is ~2%. That is a far better test of a smarter proposer than the toy, where random search already wins.

The LLM step is the one worth waiting for. The bet: a stronger proposer makes the  occupancy* arm **worse**, because it finds the duplicate exploit faster and more reliably than random search does. If that holds, it's a measured demonstration that generator strength is only safe to the extent the verifier is correct.

---

## Credit

`pressure_field.py` is a Python port of the core mechanics from
[Govcraft/pressure-field-experiment](https://github.com/Govcraft/pressure-field-experiment) (Rust).
The pressure equation and the temporal-decay rule used above are that project's, from its accompanying paper:

> Rodriguez, R. *Emergent Coordination in Multi-Agent Systems via Pressure Fields and Temporal
> Decay.* arXiv:2601.08129, January 2026. <https://arxiv.org/abs/2601.08129>

The instrumentation, the Goodhart audit, the separability probe, the failure analysis, and everything in `learnings.md` are mine.

## License

MIT — see [LICENSE](LICENSE). The upstream project is offered under MIT OR Apache-2.0; this
port is distributed under the MIT option, with its copyright notice and license text retained
in [NOTICE](NOTICE) as that license requires.
