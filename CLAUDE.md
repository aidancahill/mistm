# CLAUDE.md

> Project guidance for building a **non-hierarchical multi-agent system**.
> Read this first, every session. It encodes the architecture's intent and its
> non-negotiables. When a change would violate a constraint below, stop and flag it.

---

## The arc (north star)

Build a multi-agent system where **coordination emerges from a shared medium, not from a
hierarchy**. There is no manager agent, no orchestrator handing out tasks, no message
protocol between agents. Agents act by reading and writing traces in a shared medium; the
medium plus a validation gate carry the coordination. The intelligence lives in the
**environment and the acceptance rules**, not in any individual agent — so agents stay
small, interchangeable, and replaceable, and the system keeps working when any one of them
fails.

This is *stigmergy*: coordinate by leaving marks in a shared place, the way ants coordinate
through pheromone trails or termites through the half-built mound — never by talking.

---

## The core principle

**Put coordination in the environment, not in the agents.**
A crowd of simple, self-interested local hill-climbers, acting on a well-designed shared
signal, will climb the global hill — *if and only if* the constraints below hold.

---

## Non-negotiables (architectural constraints)

1. **No hierarchy, no central controller.** No agent directs other agents. No orchestrator
   node decides who does what. If a "coordinator" appears, it's a design smell — the medium
   should be doing that job.
2. **Agents never message each other.** All coordination flows through the shared medium.
   Agent-to-agent natural-language negotiation is banned as a coordination mechanism — it
   re-introduces hierarchy and kills auditability.
3. **Decay is mandatory.** Every trace erodes over time unless refreshed (exponential
   half-life). No permanent traces. A monotonic medium (e.g. a CRDT/ledger) must add explicit
   expiry logic. Stale signal pointing the wrong way is the most dangerous failure mode.
4. **Separability.** A region's signal depends only on that region. A local improvement must
   never be able to worsen the whole. If fixing one thing can break another, **re-cut the
   regions so the interaction falls inside one of them.**
   *Amended 2026-08-18, measured.* This used to read "decompose further", which is backwards.
   At fixed board area, finer regions push more interactions across boundaries and make
   cross-region damage strictly worse: collateral rises monotonically as regions shrink
   (30 cells/region -> 1.8%, 15 -> 7.3%, 6 -> ~19-23%, 2 -> 28.8%). Coarser, better-aligned
   regions are the fix. Also note the constraint is softer than stated: the coverage signal
   violates it on ~19% of accepted moves and still converges 200/200 at every scale tested.
   See the scale series in `learnings.md`.
5. **Validate before write.** No move enters the shared state unless it has been checked on a
   *copy* (validate-on-fork) and measurably improves the target. Reject silently otherwise.
6. **Reinforce only on grounded, delayed truth.** Deposit reward only for outcomes that
   actually held up — never on an agent's self-report or the mere appearance of success.
   Assume any score under optimization pressure will be gamed (Goodhart); design against it.
7. **Bounded exploration + inhibition.** Keep a budgeted amount of exploration (so the system
   adapts) and a short cooldown after a region is touched (so agents don't thrash it).

---

## The seven primitives

Every component must map cleanly onto one of these. If something doesn't fit, it probably
doesn't belong.

| Primitive | Role |
|---|---|
| **Medium** | The single source of truth agents read/write (graph edges, a shared doc, a DB table). |
| **Trace** | What an agent leaves behind (a pheromone/pressure value, win/loss counts). |
| **Read / select** | How an agent reads the medium and picks an action (probabilistic, not pure greedy). |
| **Decay** | Continuous erosion of traces. |
| **Reinforce** | Grounded, quality-gated deposit. |
| **Validate** | Acceptance gate before a write lands. |
| **Inhibit** | Anti-thrashing cooldown. |

---

## The loop

The whole system is one tick, repeated:

```
1. DECAY     every trace erodes a step
2. READ      each agent reads its local region's signal
3. PROPOSE   high-signal, non-inhibited regions get candidate moves (random, heuristic, or LLM)
4. VALIDATE  apply each move to a fork; keep only moves that measurably improve
5. APPLY     commit the best move per region
6. REINFORCE bump the trace for what worked (grounded), inhibit the region briefly
```

No step requires any agent to know what another agent is doing.

---

## Conventions

**Do**

- Keep each agent **local and stateless**; all shared state lives in the medium.
- Make decay **explicit and tunable** (a half-life constant), not implicit.
- Route **every** write through the validation gate.
- Express the quality signal as a **narrow scalar** ("pressure" / "pheromone"), not prose.
- Keep the medium **human-readable** and add an override path (accountability).
- Prefer **probabilistic selection** (roulette / softmax / Thompson sampling) over argmax.

**Don't**

- Add a coordinator, planner-in-chief, or "lead" agent.
- Let agents talk to each other to divide work.
- Reinforce on self-reported success.
- Let any trace persist without decay.
- Couple regions so a local fix has global side effects.
- Optimize hard against a single proxy metric without a grounding/delayed check.

---

## Status & roadmap

Seed implementation: `pressure_field.py` — a zero-dependency Python version of the full loop
with a dumb random proposer. Build outward from it:

- **Now:** pressure-field toy (sematectonic — the work itself is the signal).
- **Next:** probabilistic selection; a pheromone graph (marker-based) with bandit-style edge choice.
- **Then:** swap the random proposer for a live LLM call, keeping validate-on-fork as the gate.
- **Goal:** point it at one real coordination problem; the proof of correctness is *choosing the
  signal and defending it against gaming.*

---

## Reference Doc

The mistm.md document in this repo is a much more verbose version of this idea,
it contains inspiration repos and other reference materials.

---

## Commands

<!-- Fill in for your stack. Examples: -->
- Run the sandbox: `python3 pressure_field.py`
- Run experiments: `python3 harness.py --seed 7 -vv` (deep trace) or
  `python3 harness.py --seeds 200 [--knobs…]` (statistics; prints a row for `learnings.md`)
- Test: `python3 -m unittest -v test_proposers` (offline; no API key needed)
- LLM arm: `python3 harness.py --seeds 50 --signal coverage --proposer llm --llm-max-calls 200`
- Lint/format: `<add command>`

---

## Glossary

- **Stigmergy** — coordination by traces in a shared medium, not by messages.
- **Sematectonic** — the work itself is the signal. **Marker-based** — a separate trail (pheromone) is the signal.
- **Pressure / pheromone** — the scalar trace that says "act here."
- **Validate-on-fork** — try a move on a copy; keep it only if it measurably helps.
- **Goodhart's law** — any score optimized hard eventually gets gamed; the permanent risk to design against.
