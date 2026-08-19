# Medium is the Message - Stigmergic Multi-Agent Coordination — Constellation Notes

> A compressed map of one extended exploration: from the pressure-field paper, through the
> game theory, the code constellation, and a build-it-yourself learning path. Written as a
> durable reference you can return to. Date anchor: June 2026.

---

## 0. The one-paragraph compression

**Stigmergy** is coordination without conversation: agents act by reading and writing traces
in a shared medium, and the medium — not a manager, not a message protocol — carries the
coordination. Strip the jargon from every system in this space and you find the *same seven
primitives* (medium, trace, read/select, decay, reinforce, validate, inhibit) recombined over
different media (graph edges, shared documents, blackboards, ledgers). The whole field reduces
to a handful of simple operations dressed in heavy notation. The intelligence lives in the
**medium and the validation gate**, not in the agents — which is why weak agents can coordinate
well, and why the hard engineering is *defining a signal that can't be gamed*, not the coordination
loop itself.

---

## 1. The conversation arc (branches explored)

1. **Mechanics of the pressure-field paper** — translated the equations into plain English and a
   runnable Python toy (`pressure_field.py`). The "scary" equation `P_i = Σ wⱼ φⱼ(σ(cᵢ))` is just
   a weighted scorecard; decay is `value *= e^(−λ)`; validate-on-fork is "apply to a copy, keep
   only moves that measurably help."
2. **Comparison with the Hanke / marker-based stigmergy article** — same root principle, different
   machine. Sematectonic (the work itself is the signal) vs marker-based (a separate pheromone trail);
   spatial colony (many agents, one task, now) vs temporal colony (one agent, many tasks, over time);
   search vs learning.
3. **First principles** — distilled the master principle ("put coordination in the environment, not
   the agents") and its consequences.
4. **Game-theory axioms for long-horizon EV, applied to service businesses** — Axiom Set A below.
5. **Code constellation survey** — real repos and papers, the seven-primitive comparison table,
   Axiom Set B below, a programming-tactics cookbook.
6. **Learning path** — the six-step build ladder (Section 7).

---

## 2. Core vocabulary (plain terms)

| Term | Plain meaning |
|---|---|
| Stigmergy | Coordinate by leaving marks in a shared place, not by talking. |
| Sematectonic | The half-finished work itself is the signal (a built wall invites the next brick). |
| Marker-based | A separate trail laid only to signal (an ant's pheromone path to food). |
| Pheromone / pressure | A number stored in the medium that says "act here / go this way." |
| Decay / evaporation | That number shrinks every step unless refreshed (`x *= 0.9`). |
| Separability | Each region's score depends only on itself, so fixing one can't break another. |
| Validate-on-fork | Try a move on a *copy*, keep it only if it measurably helps. |
| Goodhart's law | Any score you optimize hard eventually gets gamed. |
| Explore/exploit | Trade off trying new options vs using the best-known one. |
| Multi-armed bandit | The clean toy problem for explore/exploit; the keystone concept to learn. |

---

## 3. The seven primitives (the universal skeleton)

Every stigmergic system is some assembly of these:

1. **Medium** — where traces live (graph edges, a shared doc/CRDT, a blackboard, a DB table, a ledger).
2. **Trace / write** — what gets left behind (a pheromone float, a pressure score, win/loss counts).
3. **Read / select** — how an agent reads the medium and picks an action (greedy, roulette/proportional,
   softmax+temperature, Thompson sampling, q0 exploit/explore split, UCB).
4. **Decay** — continuous erosion of traces (exponential half-life; eager per-tick or lazy via timestamps;
   often bounded MAX–MIN).
5. **Reinforce** — deposit gated on *grounded* quality (best-only, advantage-relative, verified-success-only).
6. **Validate** — acceptance gate before a move enters shared state (validate-on-fork, optimistic write-verify,
   delayed outcome signal).
7. **Inhibit** — anti-thrashing cooldown / refractory period / lock after a region is touched.

---

## 4. Axiom Set A — Game-theory axioms for positive long-horizon EV

*(derived from theory; mapped onto service-business operations)*

1. **Local improvement must never worsen the whole.** (Potential games / separability.) *Fails:* local
   optimization destroys global value when scores are coupled.
2. **The reward must track the real outcome, not a proxy you can cheat.** (Goodhart defense.) *Fails:*
   the metric improves while reality rots.
3. **Ground truth must arrive eventually and be cheap to observe.** (Delayed grounded signal.) *Fails:*
   rewarding the *appearance* of success at action-time teaches agents to fake it.
4. **Forgetting must be built in, or the system freezes on stale wins.** (Decay = adaptability.) *Fails:*
   positive-feedback lock-in to obsolete choices.
5. **The signal in the medium must be narrow, not full natural-language negotiation.** (Bandwidth
   discipline.) *Fails:* re-incur coordination overhead, lose auditability.
6. **Exploration must be paid for and bounded when it has real cost.** *Fails:* too little → mediocrity;
   too much → wasted resource and instability.
7. **No single actor's failure should stall the work.** (Anonymity / redundancy of traces.) *Fails:*
   a key person/agent's absence halts the colony.
8. **Reinforce what works; briefly inhibit what was just touched.** *Fails:* pile-on overshoot, or good
   solutions never stabilize.
9. **Interactions must feel open-ended and repeated, with fading punishment for defection.** (Folk theorem.)
   *Fails:* "last-quarter" framing triggers defection (sandbagging, quality-cutting).
10. **Let good strategies reproduce and bad ones die — but keep a trickle of mutation.** (Replicator
    dynamics / ESS.) *Fails:* zero mutation → frozen monoculture.
11. **When a job has many dimensions, don't put high-powered incentives on only the measurable ones.**
    (Holmstrom–Milgrom multitask, 1991.) *Fails:* effort migrates to whatever is counted (billable hours up,
    client value down).
12. **Keep a human able to read the medium and override.** *Fails:* unaccountable emergence amplifies a
    confident error.

**Service-business one-liner:** designs that compound over years reward *grounded outcomes* (LTV, retention,
margin, reputation) with built-in decay of stale playbooks; designs that erode reward *gameable proxies*
(billable hours, utilization, ticket-closure counts, pipeline-stage optics) and produce churn, gaming, burnout.
Useful thresholds noted in the research: ticket reopen rate >~5% means quality (not speed) is the problem;
professional-services utilization belongs in the ~70–85% band before burnout costs exceed revenue.

---

## 5. Axiom Set B — First-principle axioms derived from the *code*

*(what working implementations actually do)*

1. **Coordinate through a shared medium, not messages.** (All repos.) Beats conversation-based MAS ~4×.
2. **Decay is mandatory; traces erode without reinforcement.** Omitted by monotonic media (CRDT/ledger),
   which then *must* add explicit expiry/conflict logic. Pressure-field ablation: ~49× worse final
   pressure with decay off.
3. **Selection is probabilistic and balances exploit vs explore.** Roulette (`τ^α·η^β`), q0 split,
   Thompson sampling, softmax/temperature.
4. **Reinforce only on grounded quality, never on self-report.** (Anti-Goodhart.)
5. **Validate moves before they enter shared state.** (Validate-on-fork; optimistic write-verify.)
6. **Inhibit to prevent thrashing.** (Refractory periods.)
7. **Keep traces local / separable.** (Enables parallel independent action.)
8. **Bound the trace (MAX–MIN).** Unbounded reinforcement → one path dominates → exploration collapses.

**Convergence worth noting:** Sets A and B were derived independently (one from game theory, one from code)
and land on the *same* load-bearing ideas — decay, separability, anti-Goodhart grounding, validation, and
bounded exploration. That overlap is itself the strongest signal these are real first principles.

---

## 6. The code constellation (repos & papers)

### Verified, inspectable code

- **`rhgrant10/acopy`** — Python ACO meta-heuristic. *Cleanest readable reference* for the desirability rule
  (`pheromone**alpha * (1/weight)**beta`) and cumulative-sum + `bisect` roulette selection. Apache-2.0.
- **`guofei9987/scikit-opt`** — large swarm-intelligence library (GA, PSO, SA, ACO/ACA, etc.), MIT, on PyPI.
- **`Akavall/AntColonyOptimization`** — compact NumPy ACO reference.
- **`Govcraft/pressure-field-experiment`** — Rust; the most complete documented mapping of all seven
  primitives onto an LLM-agent system. Paper: *Emergent Coordination in Multi-Agent Systems via Pressure
  Fields and Temporal Decay*, arXiv:2601.08129 (Rodriguez). Runs agents against Ollama Qwen2.5 (0.5b/1.5b/3b).
  Reported 48.5% solve rate vs 12.6% conversation-based on meeting-room scheduling. **Clone to read the
  `paper/` dir and `survival-kernel/src/{pressure,region,kernel}.rs`; don't try to run it as a first step
  (Rust + async actors + Ollama is incidental complexity).**
- **`metauto-ai/GPTSwarm`** — graph-based agent optimization with stigmergic feedback (ICML 2024 Oral).
  arXiv:2402.16823. Canonical decentralized-coordination baseline.
- **`rescrv/stigmergy`** — entity-component-system agent framework; marker-based stigmergy over a shared
  component store; README flags future time-decaying "pheromone-like" components.

### Papers with mechanisms (standalone code not all verified)

- **ACO-ToT** (arXiv:2501.19278) — LLM "ants" deposit pheromone on tree-of-thought reasoning edges.
- **PhGPO** (arXiv:2602.13691) — pheromone over a tool-transition (MCP) graph; reinforced only by
  *verified successful* trajectories. Directly relevant to tool/capability selection.
- **SwarmSys** (arXiv:2510.10047) — Explorer/Worker/Validator roles + pheromone-inspired reinforcement;
  validated traces strengthen, ineffective ones decay.
- **CodeCRDT** (arXiv:2510.18893) — agents coordinate by *observing* a shared CRDT (Yjs/Monaco); no decay
  (monotonic medium) so it relies on optimistic write-verify + at-most-one-winner. 21.1% speedup to 39.4%
  slowdown depending on task (Claude Sonnet 4.5).
- **bMAS** (arXiv:2507.01701) — blackboard architecture for LLM committees; agents selected by blackboard
  content; iterate to consensus.
- **Ledger-State Stigmergy** (arXiv:2604.03997) — ledger state as a (mostly sematectonic) medium; notes
  ledgers lack built-in evaporation, so stale traces persist without explicit expiry logic.
- **From Pheromones to Policies** (arXiv:2509.20095) — empirical: persistent trails cause maladaptive
  lock-in; a minority of pheromone-insensitive explorers restores plasticity. (Evidence for Axioms 2/3/6.)

### NOT verified / treat as non-existent

- **`pssah4/stigmergy` repo and a "Sebastian Hanke" capability-selection whitepaper** could not be located.
  User `pssah4` exists but hosts only `vault-operator` and `obsilo`. The techniques attributed to it
  (Thompson sampling, q0, MAX–MIN, lazy decay, delayed acceptance) are all real — but sourced from the
  ACO/bandit literature, not from that repo. *Do not cite it as existing.*

### Condensed primitive comparison

| System | Medium | Decay | Read/select | Reinforce gate | Validate |
|---|---|---|---|---|---|
| ACOpy | graph edges | exp evaporation | roulette `τ^α·η^β` | ∝ 1/tour length | — |
| pressure-field | shared artifact regions | `e^{−λ}`/tick | greedy on high `Pᵢ` | Δ_actual>0 only | validate-on-fork |
| CodeCRDT | Yjs CRDT doc | none (monotonic) | observe + claim TODO | — | optimistic write-verify |
| PhGPO | tool-transition graph | decay over time | transition prior | verified-success only | trajectory verification |
| SwarmSys | agent/event profiles | ineffective decay | embedding match | validated traces | Validator role |
| bMAS | blackboard | — (consensus halts) | content-based | — | consensus |

---

## 7. Programming-tactics cookbook (condensed)

```text
# T1 — ACO desirability + roulette (Axiom B3) [ACOpy]
score(edge) = edge.pheromone**alpha * (1/edge.weight)**beta
pick: cumulative-sum scores; r = random()*total; bisect to choose

# T2 — exponential half-life decay (Axiom B2)
eager:  tau *= exp(-lambda)                                  # per tick
lazy:   tau_now = tau_stored * exp(-lambda*(now-last_seen))  # decay on read
        lambda = ln(2)/half_life

# T3 — Thompson sampling over decayed Beta evidence (Axioms B3/B4)
for arm: theta ~ Beta(1+successes, 1+failures); pick argmax theta
decay:   successes *= d; failures *= d   # recency weighting

# T4 — q0 exploit/explore split (Axiom B3)
if random() < q0: pick argmax(pheromone^alpha * heuristic^beta)  # exploit
else:             roulette as T1                                 # explore

# T5 — MAX-MIN bounds (Axiom B8)
tau = clamp(tau, tau_min, tau_max); deposit best-only

# T6 — grounded deposit (Axiom B4)
deposit only if Δ_actual = P_before - P_after > 0   # pressure-field
deposit only on verified-success edges              # PhGPO

# T7 — validate-on-fork (Axiom B5) [pressure-field]
for patch δ: fork=clone(); fork.apply(δ); run_tests(fork)
             keep δ iff valid and (P(state)-P(fork)) > 0
apply top-κ by improvement

# T8 — optimistic write-verify TODO claim on a CRDT (Axioms B1/B5) [CodeCRDT]
write {todo_id: me}; after merge: if map[todo_id]==me proceed else yield

# T10 — inhibition (Axiom B6)
if now - region.last_modified < cooldown: skip(region)

# T11 — pheromone-insensitive minority (Axioms B2/B3) [Pheromones->Policies]
reserve a fraction of agents that ignore the trace -> restores plasticity
```

---

## 8. The learning path (build, don't read)

- **Step 0 — Live inside the toy (a few evenings).** Run `pressure_field.py`; break it on purpose
  (huge decay → freeze; tiny decay → thrash; gut the overlap weight → "fine"-scoring garbage). Done
  when you can predict a knob change before running.
- **Step 1 — Bandit from scratch (a weekend).** 5 hidden-payout machines; implement epsilon-greedy →
  softmax → Thompson sampling. *The keystone.* Read Sutton & Barto ch. 2.
- **Step 2 — Ant shortest-path (a weekend).** ~80 lines: deposit + evaporation + roulette on a graph.
  Then read the ACOpy source. The purest stigmergy exercise.
- **Step 3 — Fuse the two (a few evenings).** Pheromone graph whose edge choice uses Thompson sampling.
  The constellation collapses into one thing here.
- **Step 4 — Real agents (a weekend).** Replace the random proposer in `pressure_field.py` with a live
  LLM call; keep validate-on-fork so bad proposals are rejected. Where Goodhart, cost, latency first bite.
- **Step 5 — Point it at something real.** Instrument one small coordination problem's shared medium.
  The proof of understanding is *choosing the pressure/pheromone signal and defending it against gaming.*

**Pacing:** Steps 0–2 are ~80% of the real understanding; the rest is recombination.

**Resources:** Sutton & Barto *RL: An Introduction* (free; ch. 2 = bandits); Dorigo & Stützle *Ant Colony
Optimization* (canon); 3Blue1Brown (math intuition); ACOpy / scikit-opt source (clean real code).

---

## 9. Artifacts created in this exploration

- **`pressure_field.py`** — zero-dependency Python port of the full pressure-field loop (signals → pressure →
  decay → propose → validate-on-fork → reinforce → inhibit). The Step-0 sandbox; everything else builds from it.
- **Research report — game-theory axioms for service businesses** (Axiom Set A, 12 axioms + 9 operational domains).
- **Research report — the stigmergy code constellation** (Axiom Set B, repo survey, comparison table, tactics cookbook).

---

## 10. Open threads & caveats

- `pssah4/stigmergy` and the Hanke whitepaper remain **unverified**; if they become public with readable code,
  re-evaluate as the capability-selection reference.
- `pressure-field-experiment` is research-grade (single author, ~3 stars, n=30 ablations, LLM-judged quality,
  one main task family). Treat its numbers as promising, not settled.
- The exact default decay half-life in the Rust `survival-kernel` was not pinned down; the paper specifies
  decay as rate constants λ, not a numeric half-life.
- Stigmergy is **not** universally superior: high agent density can make it worse than random (Kilobot study),
  and monotonic media (CRDT/ledger) need explicit conflict/expiry logic. Decay + bounded exploration + congestion
  limits are what keep it positive-EV.
- The deepest recurring lesson: **the coordination loop is the easy half; defining a signal that can't be gamed
  is the hard half.** Goodhart is a permanent risk to manage continuously, never a problem solved once.
