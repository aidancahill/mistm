"""
pressure_field.py
A minimal, runnable Python port of the core mechanics from
Govcraft/pressure-field-experiment (the Rust repo + paper).

Derived from that project, Copyright (c) 2025 roland@govcraft.ai, which is
offered under MIT OR Apache-2.0; this port is distributed under the MIT option.
See NOTICE at the repository root for the full upstream license text.

The original uses LLM "actors" proposing schedule edits. Here the actor is a
dumb random proposer so you can run it with zero dependencies and watch the
coordination machinery work on its own.

The whole system is 4 ideas:
  1. SIGNALS  -> measure raw features of a region        (sensors)
  2. PRESSURE -> turn signals into one "badness" number   (weighted sum)
  3. DECAY    -> old confidence/fitness fades over time    (exp half-life)
  4. TICK     -> propose -> validate -> keep only edits that lower pressure
"""

import math
import random
from dataclasses import dataclass, field

# ─────────────────────────────────────────────────────────────────────────────
# THE ARTIFACT: a shared scratchpad everyone edits. Here it's a schedule grid:
#   schedule[(room, slot)] = meeting_id   (or None if empty)
# A "region" is one time block. Agents only ever look at / edit one region.
# ─────────────────────────────────────────────────────────────────────────────

MEETINGS = {            # meeting_id -> set of attendees
    1: {"alice", "bob"},
    2: {"bob", "carol"},
    3: {"alice", "dave"},
    4: {"carol", "dave"},
}
ROOMS = ["R1", "R2"]
SLOTS = [0, 1, 2, 3]    # 4 regions / time blocks


def load_problem(problem):
    """Swap the problem instance the whole loop reads (see problems.py).

    Every function below looks these up on the module at call time, so rebinding
    them here re-points the entire loop -- harness, proposers, audit -- at a new
    instance without threading a config object through every signature. Blunt, but
    the alternative is plumbing that obscures the ~250 lines this file exists to
    keep readable.
    """
    global MEETINGS, ROOMS, SLOTS
    MEETINGS = dict(problem.meetings)
    ROOMS = list(problem.rooms)
    SLOTS = list(problem.slots)


# ─────────────────────────────────────────────────────────────────────────────
# 1 + 2.  SIGNALS  ->  PRESSURE
#
# Paper eq:   P_i(s) = Σ_j  w_j · φ_j( σ(c_i) )
#
#   σ(c_i)  = "measure raw features of region i"   <- sensors below
#   φ_j     = "how bad is that feature"            <- here φ is just the raw
#                                                     number, so φ(x) = x
#   w_j     = "how much do we care about axis j"   <- WEIGHTS below
#
# Plain English: look at one time block, count how empty it is and how many
# people are double-booked, multiply each by a weight, add them up. Big number
# = this block needs work. That single number IS the "pressure" at region i.
# ─────────────────────────────────────────────────────────────────────────────

WEIGHTS = {"gap": 1.0, "overlap": 5.0}   # overlaps hurt 5x more than gaps


def measure_signals(schedule, slot):
    """σ(c_i): raw, local, deterministic features of ONE time block."""
    # --- gap signal: fraction of empty cells in this block ---
    total_cells = len(ROOMS)
    filled = sum(1 for room in ROOMS if schedule[(room, slot)] is not None)
    gap_ratio = (total_cells - filled) / total_cells

    # --- overlap signal: people booked into >1 meeting in this same block ---
    attendee_count = {}
    for room in ROOMS:
        mid = schedule[(room, slot)]
        if mid is not None:
            for person in MEETINGS[mid]:
                attendee_count[person] = attendee_count.get(person, 0) + 1
    overlaps = sum(c - 1 for c in attendee_count.values() if c > 1)

    return {"gap": gap_ratio, "overlap": float(overlaps)}


def region_pressure(schedule, slot):
    """P_i = Σ w_j · signal_j.  One scalar 'badness' for this block."""
    signals = measure_signals(schedule, slot)
    return sum(WEIGHTS[axis] * value for axis, value in signals.items())


def total_pressure(schedule):
    """P(s) = Σ_i P_i.  The whole-artifact badness (eq. for the full state).

    Key trick from the paper ('separability'): because each region's pressure
    only depends on its own block, lowering one block can never raise another.
    So every agent greedily reducing its local pressure provably lowers the
    global total. That's why no coordinator is needed."""
    return sum(region_pressure(schedule, slot) for slot in SLOTS)


# ─────────────────────────────────────────────────────────────────────────────
# 3.  DECAY  (the "temporal decay" that the paper says is essential)
#
# Paper eq:   f_i^{t+1} = f_i^t · e^{-λ}
# Repo code:  λ = ln(2) / half_life ;  value *= exp(-λ · dt)
#
# Plain English: every region carries a "fitness/confidence" that says "I'm
# settled, leave me alone." That number leaks away over time like a half-life.
# If nothing keeps re-confirming a block is good, it eventually becomes fair
# game to edit again. This stops the system from freezing into a bad layout
# that merely LOOKS finished. Turn this off and the paper's solve rate drops.
# ─────────────────────────────────────────────────────────────────────────────

def half_life_decay(value, dt, half_life):
    if half_life <= 0:
        return value
    lam = math.log(2) / half_life          # λ = ln2 / half-life
    return value * math.exp(-lam * dt)      # exponential decay


def ema(old, new, alpha=0.3):
    """Exponential moving average the repo uses to smooth noisy pressure
    readings: mostly trust history, nudge toward the new reading."""
    return alpha * new + (1 - alpha) * old


# ─────────────────────────────────────────────────────────────────────────────
# Per-region memory ("pheromone store" — the stigmergy bit).
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class RegionState:
    fitness: float = 0.5          # "how settled is this block" (0..1)
    suppress_until: int = 0       # inhibition: don't touch until this tick
    pressure_ema: float = 0.0

    def is_inhibited(self, now):
        return now < self.suppress_until


# ─────────────────────────────────────────────────────────────────────────────
# THE ACTOR: proposes an edit to ONE region using only that region's info.
# In the real repo this is an LLM. Here it just tries a random legal move.
# It returns a "patch": what it wants to change + its guess at the improvement.
# ─────────────────────────────────────────────────────────────────────────────

def propose_patch(schedule, slot):
    """Look only at this block, suggest one change (place/move/clear a meeting)."""
    room = random.choice(ROOMS)
    options = [None] + list(MEETINGS.keys())   # clear it, or drop in a meeting
    new_meeting = random.choice(options)
    # a patch is just (what cell, new value)
    return {"cell": (room, slot), "new_value": new_meeting}


def apply_patch(schedule, patch):
    """Return a COPY of the schedule with the patch applied (a 'fork')."""
    forked = dict(schedule)
    forked[patch["cell"]] = patch["new_value"]
    return forked


# ─────────────────────────────────────────────────────────────────────────────
# 4.  THE TICK LOOP  (the whole coordination algorithm)
#
# Each tick:
#   Phase 1 DECAY        : every region's fitness leaks a bit
#   Phase 2 PROPOSE      : every high-pressure, non-inhibited region gets edits
#   Phase 3 VALIDATE     : apply each edit to a COPY, measure real pressure
#                          change, KEEP ONLY edits that actually lower pressure
#   Phase 4 APPLY        : commit the best edit per region, bump its fitness,
#                          and inhibit it briefly so we don't thrash it
#
# Notice: no manager, no messaging. Agents never talk. They only read and write
# the shared schedule and follow pressure downhill. Coordination "emerges."
# ─────────────────────────────────────────────────────────────────────────────

ACTIVATION_THRESHOLD = 0.5   # τ_act: ignore blocks already low-pressure
INHIBITION_TICKS = 2         # τ_inh: cooldown after editing a block
FITNESS_BUMP = 0.4           # Δf: reward for a successful edit
DECAY_HALF_LIFE = 5          # ticks
PROPOSALS_PER_REGION = 4     # how many random edits each block tries per tick


def tick(schedule, states, now):
    # ---- Phase 1: DECAY ----
    for st in states.values():
        st.fitness = half_life_decay(st.fitness, dt=1, half_life=DECAY_HALF_LIFE)

    # ---- Phase 2: PROPOSE (only where it's worth it) ----
    candidates = []  # (slot, patch, predicted_pressure_after)
    for slot in SLOTS:
        st = states[slot]
        if region_pressure(schedule, slot) < ACTIVATION_THRESHOLD:
            continue                      # block is fine, skip
        if st.is_inhibited(now):
            continue                      # on cooldown, skip
        for _ in range(PROPOSALS_PER_REGION):
            patch = propose_patch(schedule, slot)
            candidates.append((slot, patch))

    # ---- Phase 3: VALIDATE on forks, keep only pressure-REDUCING edits ----
    best_per_region = {}   # slot -> (improvement, patch)
    for slot, patch in candidates:
        before = region_pressure(schedule, slot)
        forked = apply_patch(schedule, patch)
        after = region_pressure(forked, slot)
        improvement = before - after          # positive = good
        if improvement > 0:
            if slot not in best_per_region or improvement > best_per_region[slot][0]:
                best_per_region[slot] = (improvement, patch)

    # ---- Phase 4: APPLY winners, reinforce + inhibit ----
    for slot, (improvement, patch) in best_per_region.items():
        schedule[patch["cell"]] = patch["new_value"]
        st = states[slot]
        st.fitness = min(st.fitness + FITNESS_BUMP, 1.0)   # reinforce
        st.suppress_until = now + INHIBITION_TICKS         # cooldown
        st.pressure_ema = ema(st.pressure_ema, region_pressure(schedule, slot))

    return schedule, states


# ─────────────────────────────────────────────────────────────────────────────
# Run it.
# ─────────────────────────────────────────────────────────────────────────────

def fresh_schedule():
    # start fully empty -> high "gap" pressure everywhere
    return {(room, slot): None for room in ROOMS for slot in SLOTS}


def pretty(schedule):
    rows = []
    for slot in SLOTS:
        cells = [f"{schedule[(room, slot)] or '·'}" for room in ROOMS]
        rows.append(f"  slot {slot}: " + " | ".join(cells))
    return "\n".join(rows)


if __name__ == "__main__":
    random.seed(7)
    schedule = fresh_schedule()
    states = {slot: RegionState() for slot in SLOTS}

    print(f"start   total pressure = {total_pressure(schedule):.2f}")
    for now in range(40):
        schedule, states = tick(schedule, states, now)
        tp = total_pressure(schedule)
        if now % 5 == 0 or tp == 0:
            print(f"tick {now:>2}  total pressure = {tp:.2f}")
        if tp == 0:
            print("\npressure hit 0 — but that is the PROXY, not the intent:")
            print(pretty(schedule))
            print("\nNote: with 8 cells and only 4 meetings, the 'gap' signal can\n"
                  "only reach zero if every cell is filled — which forces duplicate\n"
                  "placements. A clean solve is unreachable under this signal, so\n"
                  "every 'solve' here is gamed by construction. That is the point:\n"
                  "the coordination loop works, the SIGNAL DESIGN is the hard part.\n"
                  "Run  python3 harness.py --seeds 200 --signal coverage  for the fix.")
            break
