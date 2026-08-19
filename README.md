# mistm — coordination without a coordinator

A small, zero-dependency testbed for **stigmergic multi-agent coordination**: many simple
agents that never talk to each other, coordinating only by reading and writing traces in a
shared medium, with a validation gate deciding what lands.

The interesting part isn't the coordination loop — that's ~250 lines and it works. The
interesting part is that **the loop happily optimised a signal that could never express what
I actually wanted**, and finding that required building a bench that could measure it.

---

## The headline result

The toy schedules meetings into rooms and time slots. Agents read one time block, propose a
change, and the change is kept only if it measurably lowers that block's "pressure". Pressure
zero means solved.

| signal | solve rate | median ticks | **gamed** | collateral moves |
|---|---|---|---|---|
| `occupancy` (the original) | 100% | 6 | **100%** | 0/1600 (0.0%) |
| `coverage` (intent-aligned) | 100% | 4 | **0%** | 479/1666 (28.8%) |

*200 seeds per arm. "Gamed" = pressure hit zero while the schedule still duplicated or
dropped meetings. "Collateral" = accepted moves that raised some **other** region's pressure.*

**Every single run of the original solved the proxy and violated the intent.** Not
occasionally — every time.

### Why it was 100%, not 30%

The obvious diagnosis is that the sensors are per-slot while "this meeting is placed twice"
is a cross-slot property, so no agent can see the violation. That's true but it's the
symptom. The cause is arithmetic:

> There are **8 cells** (2 rooms × 4 slots) and **4 meetings**. The `gap` term only reaches
> zero when every cell is full. So pressure 0 *requires* at least 4 duplicate placements.

The proxy didn't drift from the objective under optimisation pressure. It **contradicted** it
by construction — a clean solve was unreachable, so 100% gaming was the only possible
outcome. Measuring **coverage** (is every meeting placed exactly once) instead of
**occupancy** (is every cell full) takes gaming to zero *and converges faster*, because the
old signal was spending ticks filling cells the objective never wanted filled.

### It gets worse at scale — and the toy was the dangerous case

Scaling to 20 meetings / 6 rooms / 10 slots doesn't make `occupancy` game *more*. It makes
it stop working at all:

| instance | meetings | cells | `occupancy` | `coverage` |
|---|---|---|---|---|
| toy | 4 | 8 | 100% solve, **100% gamed** | 100% solve, 0% gamed |
| medium | 10 | 24 | **0% solve** | 100% solve, 0% gamed |
| scaled | 20 | 60 | **0% solve** | 100% solve, 0% gamed |

The stalled runs are genuinely stuck, not slow — identical final state at 200 ticks and at
3000 — parked at median pressure 3.33 with 22 duplicate placements and 3 meetings never
placed. Same arithmetic as before, past a tipping point: zero gap pressure needs all 60 cells
filled from 20 meetings, and the overlap term outweighs the gap term long before that.

Which means **a signal that is merely wrong looks perfect at small scale and broken at large
scale.** That's the worst possible ordering — the regime where you'd prototype is exactly the
regime where the defect is invisible.

*(Instances are **planted**: a conflict-free schedule is laid down first and the meetings read
off it, so a perfect solution provably exists and a 0% solve rate is the search failing, not
an unsatisfiable instance.)*

### The fix falsifies one of the project's own rules

`CLAUDE.md` lists separability as a non-negotiable: a region's signal must depend only on that
region, so a local improvement can never worsen the whole. The `coverage` fix breaks it — the
duplicate term reads cross-region state. So the bench measures the cost:

- **28.8%** of accepted moves raise a neighbouring region's pressure
- **26.2%** raise *total* pressure
- occupancy: **0.0%** on both, provably

And coverage still solves 200/200, faster than the provably-separable arm. So separability is
**sufficient** for convergence here, not **necessary** — the threshold + inhibition + validate
ratchet absorbs roughly a quarter of globally-harmful accepted moves without diverging, at
every scale tested.

**And the rule's stated remedy is backwards.** `CLAUDE.md` said "if fixing one thing can break
another, decompose further." Holding the board fixed at 20 meetings / 60 cells / one people
pool and varying *only* the partition:

| regions | cells per region | collateral |
|---|---|---|
| 2 | 30 | **1.8%** |
| 4 | 15 | 7.3% |
| 10 | 6 | 23.4% |

Finer decomposition makes cross-region damage strictly *worse*. Collateral tracks region
**size**, monotonically across every instance measured — not region count, and not problem
size. The mechanism is obvious in hindsight: the only coupling `coverage` introduces is the
duplicate term, so a move does collateral damage exactly when the other copy of that meeting
lives in a different region. Fatten the regions and more of those pairs fall inside one, where
they're that region's own business.

The 2-region row was run as a **prediction**, not an observation — region size 30 was expected
to land below the 4-region 7.3% before the run, and did. Caveats, including two earlier
controls that failed and why, are in `learnings.md`.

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

Swapping the random proposer for a live Claude call is one flag — nothing else in the loop
moves, because the validation gate treats every proposal as untrusted regardless of origin:

```bash
python3 -m unittest -v test_proposers                   # offline; no API key needed
export ANTHROPIC_API_KEY=...                            # or: ant auth login
pip install anthropic
python3 harness.py --seeds 50 --signal coverage --proposer llm --llm-max-calls 200
```

`--llm-max-calls` is a hard ceiling on API round-trips; identical local situations are served
from a prompt cache and cost nothing, which matters because regions repeat constantly here.
The proposer reports its own failures (refusals, transport errors, malformed patches) rather
than falling back to random proposals — a broken LLM arm has to *look* broken, or the
comparison against the control arm is meaningless.

`harness.py` prints a paste-ready row for `learnings.md` in aggregate mode, so every knob
change produces a number rather than an impression.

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

No step requires any agent to know what another agent is doing. There is no orchestrator, no
message protocol, and no agent that directs another. Constraints and rationale in `CLAUDE.md`.

---

## What this is and isn't

**Is:** a testbed for the one genuinely hard problem in this design — *choosing a quality
signal and defending it against being gamed* — with enough instrumentation to catch when the
signal is wrong.

**Isn't:** a framework, a benchmark, or a claim about scale. The problem is deliberately tiny
so that "did it actually work" has an unambiguous answer.

## Roadmap

- [x] Zero-dependency pressure-field loop with validate-on-fork
- [x] Instrumented bench: kill switches, 200-seed stats, Goodhart audit
- [x] Find and fix the gaming mode; measure what the fix cost
- [x] Scale to 20 meetings / 6 rooms / 10 slots and re-run the separability probe
- [x] Isolate what actually drives cross-region damage (region size, not region count)
- [x] Swap the random proposer for a live LLM (works; ~2.8x acceptance vs random on `dense`)
- [ ] Run the LLM arm against the **broken** signal — the actual bet, still untested
- [ ] Probabilistic (softmax / Thompson) selection instead of best-per-region

The scale-up also found the *proposer's* wall, which is where the LLM arm should be pointed
first: on the `dense` instance (20 meetings into 24 cells, so 83% of the board must be filled)
only **0.5%** of random single-cell proposals are improving, because escaping needs a
coordinated swap that a single-cell edit cannot express. Solve rate there is 2-4%. That is a
far better test of a smarter proposer than the toy, where random search already wins.

The LLM step is the one worth waiting for. The bet: a stronger proposer makes the *occupancy*
arm **worse**, because it finds the duplicate exploit faster and more reliably than random
search does. If that holds, it's a measured demonstration that generator strength is only safe
to the extent the verifier is correct.

---

## Credit

`pressure_field.py` is a Python port of the core mechanics from
[Govcraft/pressure-field-experiment](https://github.com/Govcraft/pressure-field-experiment)
(Rust, plus an accompanying paper). The instrumentation, the Goodhart audit, the separability
probe, the failure analysis, and everything in `learnings.md` are mine.
