# mistm — medium is the message

1. The big idea: a team with no boss

Ants build trails without a manager ant. No ant knows the plan. Each one just drops a chemical mark where it walked, and other ants are more likely to walk where the marks are strong. Marks evaporate, so bad trails fade and good ones get refreshed. The ground holds the plan, not any ant.

That's what this repo is testing, with software agents instead of ants. The rules it commits to:

- No boss agent, no planner, no orchestrator.
- Agents never talk to each other. Ever. That's banned on purpose.
- All coordination happens through a shared scratchpad ("the medium") that everyone reads and writes.
- Every proposed change gets checked before it's allowed in.

The bet: a crowd of dumb, selfish, local agents will climb the global hill — if the signal they're following is well-designed.

The whole project turns out to be about that "if."

---

2. The toy problem

Schedule meetings into rooms and time slots. Picture a grid:

slot 0:   [  ]      [  ]
slot 1:   [  ]      [  ]
slot 2:   [  ]      [  ]
slot 3:   [  ]      [  ]

4 meetings, 2 rooms, 4 time slots = 8 cells. Each meeting has attendees (meeting 1 = alice + bob, etc.).

A region is one row — one time slot. Each agent is assigned one row and can only see that row. Not "asked politely not to peek" — the code structurally hands it one row and nothing else.

Good schedule = every meeting placed exactly once, nobody double-booked in the same time slot.

---

3. The math (it's genuinely small)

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

4. Now the actual findings

The loop working is not the interesting part. The interesting part is everything that went wrong with the scoring.

Finding 1: It solved the score perfectly and never the real problem, 100% of the time

The system hit pressure = 0 on all 200 test runs. And on all 200 runs, the schedule was garbage — meetings placed twice, meetings missing entirely.

The obvious explanation ("agents can only see one row, and 'this meeting is placed twice' spans rows, so nobody can see it") is true but it's the symptom. The real cause is arithmetic you can do on a napkin:

▎ 8 cells. 4 meetings. The gap term only reaches zero when every cell is full. Filling 8 cells with 4 meetings requires placing at least 4 of them twice.

So "pressure zero" required cheating. The metric didn't slowly drift away from the goal under pressure — it contradicted the goal by construction. A clean solve was mathematically unreachable. 100% gaming was the only possible outcome.

This is Goodhart's law: when a measure becomes a target, it stops being a good measure. Except here the measure was never good to begin with, and it took a purpose-built measurement bench to notice, because from the inside everything looked like a flawless 100% success rate.

The fix: stop measuring "are all cells full" (occupancy) and measure "is every meeting placed exactly once" (coverage). Gaming dropped 100% → 0%, and it got faster (6 ticks → 4). The old signal was burning effort stuffing cells that nobody ever wanted filled.

Finding 2: The broken signal looked perfect when small and dead when big

Same broken signal, bigger boards:

┌────────┬──────────┬───────┬──────────────────────────┬────────────────────────┐
│  size  │ meetings │ cells │     occupancy signal     │    coverage signal     │
├────────┼──────────┼───────┼──────────────────────────┼────────────────────────┤
│ toy    │ 4        │ 8     │ 100% solve, 100% cheated │ 100% solve, 0% cheated │
├────────┼──────────┼───────┼──────────────────────────┼────────────────────────┤
│ medium │ 10       │ 24    │ 0% solve                 │ 100% solve             │
├────────┼──────────┼───────┼──────────────────────────┼────────────────────────┤
│ scaled │ 20       │ 60    │ 0% solve                 │ 100% solve             │
└────────┴──────────┴───────┴──────────────────────────┴────────────────────────┘

The big runs aren't slow — they're frozen solid (identical final state at 200 ticks and at 3000), parked with 22 duplicate placements and 3 meetings never scheduled.

This is the nastiest ordering possible: a wrong metric looks flawless at prototype scale and only breaks in production. The place you'd test is exactly the place the defect is invisible.

(Worth noting: the test problems are "planted" — a valid conflict-free schedule is built first and the meetings read off it. So a perfect answer provably exists.

Finding 3: The fix broke one of the project's own rules

CLAUDE.md lists separability as non-negotiable: a region's score must depend only on itself, so improving one row can never worsen another. That's what mathematically guarantees "everyone climbing their own local hill climbs the global hill."

The coverage fix violates this outright — checking "is this meeting duplicated?" requires peeking at whether a copy exists in another row. So the bench measured the damage:

- 28.8% of accepted moves made some other row worse.
- 26.2% made the whole board worse.
- The old separable signal: 0.0% on both, provably.

And coverage still solved 200/200, faster than the provably-safe version.

So separability turns out to be sufficient but not necessary. Something else absorbs the damage — the repo calls it a ratchet: the activation threshold (rows below 0.5 pressure are never touched again) plus cooldowns plus the validation gate together mean the system can't slide backwards even while a quarter of its accepted moves are globally harmful.

Finding 4: The rule's advice was backwards

The rule said: "if fixing one thing breaks another, decompose further" — i.e. cut into smaller regions. Sounds obviously right.

We held the board completely fixed (20 meetings, 60 cells, same 30-person pool) and changed only how it's chopped into regions:

┌─────────┬──────────────────┬───────────────────┐
│ regions │ cells per region │ collateral damage │
├─────────┼──────────────────┼───────────────────┤
│ 2       │ 30               │ 1.8%              │
├─────────┼──────────────────┼───────────────────┤
│ 4       │ 15               │ 7.3%              │
├─────────┼──────────────────┼───────────────────┤
│ 10      │ 6                │ 23.4%             │
└─────────┴──────────────────┴───────────────────┘

Finer chopping makes it strictly worse. Damage tracks region size, not region count, not problem size.

Why, in hindsight: the only cross-region coupling is "is this meeting's twin somewhere else?" A move does collateral damage exactly when the twin lives in a different region. Make regions fatter and more twins fall inside one region — where they are that region's own business, not somebody else's problem.

The 2-region row was run as a prediction CLAUDE.md has since been amended to say the opposite of what it originally said.

Finding 5: Deleting the safety gate didn't break it

Non-negotiable #5 is "validate before you write." So we turned it off: apply random edits blindly, no checking.

It still solved 100% of the time. Just ~5× slower (6 ticks → 28).

Why? Because the activation threshold is a second, hidden gate nobody designed as one. Once a row drops below 0.5 pressure it's never proposed on again — so the system can only ratchet downward, even accepting garbage. The lesson: the mechanism you think is decision making may not be the one actually doing the work. (On a non-separable problem this would likely fall apart — untested.)

Finding 6: Weights and thresholds interact in a way that silently freezes real bugs

We turned the overlap weight down from 5 to 0.4. Solve rate collapsed from 100% to 4%.

The mechanism: a full row containing one double-booking now scores 0.4, which is below the 0.5 "worth working on" threshold. So the system declares it fine and freezes it forever with the conflict still in it.

Signal design isn't just about pointing the gradient the right way — every real problem has to score above the activation floor, or it becomes invisible.

Finding 7: The dumb random number proposer was the start the real test is an LLM proposer

On the dense instance (20 meetings crammed into 24 cells, so 83% of the board must be filled), only 0.5% of random single-cell edits are improvements. Escaping needs a coordinated swap — "move A here and B there simultaneously" — which a one-cell-at-a-time edit literally cannot express. Random solves it 1.5% of the time.

So we swapped the random guesser for a live Claude call (one flag; nothing else in the loop moved, because the gate treats every proposal as untrusted regardless of who wrote it):

┌───────────┬─────────────────────────────┬────────┐
│ proposer  │       acceptance rate       │ solves │
├───────────┼─────────────────────────────┼────────┤
│ random    │ 1.2% (of 617,496 proposals) │ 3/200  │
├───────────┼─────────────────────────────┼────────┤
│ Haiku 4.5 │ 3.4% (of 6,600 proposals)   │ 1/3    │
└───────────┴─────────────────────────────┴────────┘

~2.8× better acceptance than random, measured over 6,600 proposals — that number is solid. The solve rate is not: n=3, and under random's own 1.5% rate you'd see ≥1 solve in 3 tries about 4% of the time by luck. The notebook explicitly refuses to headline "33% vs 1.5%" as dishonest. That restraint is a feature of this repo, not an accident.

And the best sub-lesson: the first live run looked like a clean failure — the LLM did worse than random. Two harness bugs were responsible (a cache that made the model repeat the same rejected moves forever, and a broken capability probe). Both would have been written up as "the model isn't good at this."

▎ When a swapped-in component underperforms, suspect your harness before you suspect the component. They only caught it because the proposer reports its own call/hit/failure counts.

---

5. The one big idea underneath all of it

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
