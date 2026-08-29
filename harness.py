"""
harness.py — instrumented lab bench for pressure_field.py

pressure_field.py stays untouched (it's the clean seed). This file re-implements
the tick loop with the SAME logic but:

  * every knob is a CLI flag (no code edits between experiments)
  * every phase logs what it did and WHY (-v per-tick summary, -vv every proposal)
  * kill switches for the two load-bearing mechanisms (--no-validate, --no-decay)
    so you can falsify the CLAUDE.md non-negotiables directly
  * a Goodhart audit: pressure==0 is the PROXY; the audit checks the INTENT
    (every meeting placed exactly once) and reports the gap
  * --seeds N aggregate mode: median ticks-to-solve, solve rate, gaming rate —
    so a tweak produces a number, not a vibe

Usage:
  python3 harness.py --seed 7 -vv            # deep-trace one run
  python3 harness.py --seeds 200             # baseline statistics
  python3 harness.py --seeds 200 --no-validate   # test non-negotiable #5
  python3 harness.py --seeds 200 --overlap-weight 0.4 --threshold 0.5
"""

import argparse
import random
import statistics
import time
from dataclasses import dataclass

import pressure_field as pf
import castes as castes_mod
import problems
import proposers


# ─────────────────────────────────────────────────────────────────────────────
# Config: every constant from pressure_field.py, promoted to a knob.
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Config:
    gap_weight: float = 1.0
    overlap_weight: float = 5.0
    dup_weight: float = 3.0       # coverage mode only: cost of a duplicate placement
    signal: str = "occupancy"     # "occupancy" (seed) | "coverage" (intent-aligned)
    threshold: float = 0.5        # ACTIVATION_THRESHOLD
    inhibition: int = 2           # INHIBITION_TICKS
    bump: float = 0.4             # FITNESS_BUMP
    half_life: float = 5          # DECAY_HALF_LIFE
    proposals: int = 4            # PROPOSALS_PER_REGION
    problem: str = "toy"          # see problems.py: toy | medium | scaled
    proposer: str = "random"      # "random" (control arm) | "llm" (live Claude call)
    llm_model: str = None         # None = proposers.LLMProposer.DEFAULT_MODEL
    llm_max_calls: int = None     # hard ceiling on API round-trips per experiment
    validate: bool = True         # False = apply a random proposal, no gate
    decay: bool = True            # False = traces never erode
    max_ticks: int = 200
    progress: int = 0             # print a progress line every N seeds (0 = auto)
    castes: str = "mono"          # see castes.py: mono | split | sense-only | act-only
    caste_gate: str = "global"    # "global" = one shared target | "local" = own field only
    caste_inhibit: str = "caste"  # cooldown scope: per (region,caste) or whole region
    recheck: str = "fork"         # "fork" (seed behaviour) | "live" re-validate at commit
    gate_scope: str = "region"    # what the gate scores: "region" (local) | "board" (global)
    caste_budget: str = "fixed"   # how many tries each caste sends: fixed|share|response
    response_scale: float = None  # response curve midpoint; None = the activation threshold
    bandit_scope: str = "colony"  # durability trace kept per caste, or per (block,caste)
    bandit_alloc: str = "share"   # "share" redistributes a fixed pot; "absolute" shrinks it
    bandit_inhibit: str = "off"   # off | eligibility | cooldown | random (the blunt control)
    eligibility_p: float = 0.5    # the `random` control's fixed show-up probability
    bandit_half_life: float = 20  # ticks; win/loss counts erode like every other trace
    bandit_settle: int = 3        # ticks a write must survive before it is judged
    bandit_credit: str = "revert" # revert | progress | marginal | difference

    @property
    def weights(self):
        return {"gap": self.gap_weight, "overlap": self.overlap_weight,
                "dup": self.dup_weight}

    def knobs(self):
        """One-line knob summary for logs and the lab notebook."""
        parts = [
            f"prob={self.problem}",
            f"sig={self.signal}",
            f"gapW={self.gap_weight}", f"ovlW={self.overlap_weight}",
            f"thr={self.threshold}", f"inh={self.inhibition}",
            f"bump={self.bump}", f"hl={self.half_life}", f"prop={self.proposals}",
        ]
        if self.proposer != "random":
            parts.insert(1, f"proposer={self.proposer}"
                            f"({self.llm_model or proposers.LLMProposer.DEFAULT_MODEL})")
        if self.signal in ("coverage", "owned"):
            parts.insert(3, f"dupW={self.dup_weight}")
        if self.castes != "mono":
            parts.insert(1, f"castes={self.castes}")
            parts.append(f"gate={self.caste_gate}")
            if self.caste_inhibit != "caste":
                parts.append(f"inhScope={self.caste_inhibit}")
        if self.recheck != "fork":
            parts.append(f"recheck={self.recheck}")
        if self.gate_scope != "region":
            parts.append(f"gateScope={self.gate_scope}")
        if self.caste_budget != "fixed":
            parts.append(f"budget={self.caste_budget}")
            if self.caste_budget == "response" and self.response_scale is not None:
                parts.append(f"respScale={self.response_scale}")
            if self.caste_budget == "bandit":
                parts.append(f"banditScope={self.bandit_scope}")
                parts.append(f"banditAlloc={self.bandit_alloc}")
                parts.append(f"banditHl={self.bandit_half_life}")
                parts.append(f"settle={self.bandit_settle}")
        if self.bandit_credit != "revert":
            parts.append(f"credit={self.bandit_credit}")
        if self.bandit_inhibit != "off":
            parts.append(f"banditInhibit={self.bandit_inhibit}")
            if self.bandit_inhibit == "random":
                parts.append(f"p={self.eligibility_p}")
            else:
                parts.append(f"settle={self.bandit_settle}")
        if not self.validate:
            parts.append("NO-VALIDATE")
        if not self.decay:
            parts.append("NO-DECAY")
        return " ".join(parts)


def measure_signals(schedule, slot, cfg):
    """sigma(c_i): the raw feature vector for ONE time block, under cfg.signal.

    occupancy (the seed's signal):  gap = fraction of EMPTY CELLS in this block.
    coverage  (intent-aligned):     gap = how many UNPLACED MEETINGS this block
                                          could still absorb, plus a duplicate cost.

    Why coverage exists. There are 8 cells and 4 meetings, so occupancy's gap
    term only reaches zero when all 8 cells are full -- which requires at least
    4 duplicate placements. The proxy does not drift from the intent under
    optimization pressure; it contradicts it by arithmetic. Every "solve" under
    occupancy is gamed because a clean solve is unreachable, not because the
    agents found a loophole.
    """
    if cfg.signal == "owned":
        return measure_owned(schedule, slot, cfg)

    if cfg.signal == "occupancy":
        return pf.measure_signals(schedule, slot)

    base = pf.measure_signals(schedule, slot)          # reuse the overlap sensor

    placements = {}
    for mid in schedule.values():
        if mid is not None:
            placements[mid] = placements.get(mid, 0) + 1

    # gap: pressure to place a meeting that exists NOWHERE yet, capped by the
    # room this block actually has. Once every meeting is placed, empty cells
    # are free -- no pressure to pad them.
    unplaced = sum(1 for m in pf.MEETINGS if placements.get(m, 0) == 0)
    empty_here = sum(1 for room in pf.ROOMS if schedule[(room, slot)] is None)

    # dup: excess copies of the meetings sitting in THIS block. Cross-region by
    # construction -- this is the bounded coupling coverage buys, and the cost
    # of it is exactly what the experiment measures.
    dup_here = sum(placements.get(schedule[(room, slot)], 0) - 1
                   for room in pf.ROOMS if schedule[(room, slot)] is not None)

    return {"gap": float(min(unplaced, empty_here)),
            "overlap": base["overlap"],
            "dup": float(dup_here)}


OWNERSHIP = {}          # meeting_id -> its home region; set by main()/build_colony


def measure_owned(schedule, slot, cfg):
    """The coverage signal with its last shared term removed.

    Every axis here reads ONLY the cells of this one block. Coverage's `gap` asked how
    many meetings were unplaced *anywhere*, which is a global fact counted once per
    region -- the confound behind the region-size table and the whole board-gate result.
    Here each meeting has a home, so `gap` asks only about this block's own meetings.

    `foreign` is the term that keeps this honest. Without it, parking somebody else's
    meeting here would fill a cell, lower `empty_here`, cap `gap` lower, and read as an
    improvement -- a free exploit. It is priced instead, and it is still strictly local.

    The consequence is the point: total pressure is now a genuine sum of independent
    parts, so a board-scoped gate and a region-scoped gate must agree exactly. That is a
    prediction, and it is what this signal exists to test.
    """
    base = pf.measure_signals(schedule, slot)          # reuse the overlap sensor
    here = [schedule[(room, slot)] for room in pf.ROOMS]
    counts = {}
    for mid in here:
        if mid is not None:
            counts[mid] = counts.get(mid, 0) + 1

    mine = [m for m, home in OWNERSHIP.items() if home == slot]
    empty_here = sum(1 for mid in here if mid is None)
    unplaced_mine = sum(1 for m in mine if counts.get(m, 0) == 0)
    dup_here = sum(n - 1 for n in counts.values() if n > 1)
    foreign = sum(1 for mid in here
                  if mid is not None and OWNERSHIP.get(mid) != slot)

    return {"gap": float(min(unplaced_mine, empty_here)),
            "overlap": base["overlap"],
            "dup": float(dup_here + foreign)}


def region_pressure(schedule, slot, cfg):
    """P_i = sum_j w_j * signal_j, under the configured signal design."""
    w = cfg.weights
    return sum(w[axis] * value for axis, value in measure_signals(schedule, slot, cfg).items())


def total_pressure(schedule, cfg):
    return sum(region_pressure(schedule, slot, cfg) for slot in pf.SLOTS)


def cell_str(patch):
    room, slot = patch["cell"]
    val = patch["new_value"]
    return f"{room}←{'·' if val is None else val}"


# ─────────────────────────────────────────────────────────────────────────────
# Instrumented tick — mirrors pf.tick() phase by phase, but narrates and counts.
#
# With one caste this is the original loop, drawing the same random numbers in the
# same order. With several, the only things that change are WHICH scalar each agent
# reads and WHICH moves it can emit; decay, the gate, inhibition and the audit are
# untouched. That is the claim the caste experiment is testing.
# ─────────────────────────────────────────────────────────────────────────────

def caste_states(colony):
    """One trace store per (region, caste).

    Inhibition is a property of the pair, not the region: a marshal cooling off a
    block it just fixed should not also silence the forager. `--caste-inhibit region`
    restores the shared cooldown so the difference can be measured rather than assumed.
    """
    return {(slot, c.name): pf.RegionState() for slot in pf.SLOTS for c in colony}


def is_inhibited(states, slot, caste, now, cfg, colony):
    if cfg.caste_inhibit == "region":
        return any(states[(slot, c.name)].is_inhibited(now) for c in colony)
    return states[(slot, caste.name)].is_inhibited(now)


def gate_before_after(schedule, forked, slot, caste, cfg):
    """The acceptance test, under the configured scope.

    The gate is a telescope and this sets how far back it stands. Three settings, and
    the experiment is which one is actually needed:

    caste-gate local      one caste's axes, in one block. The narrowest possible view.
    scope region          the whole block, every axis. The seed's gate.
    scope board           TOTAL pressure across every block. The widest view there is --
                          and a deliberate violation of the architecture's premise, since
                          the gate now reads global state to judge a local move. It is
                          here to be *measured*, not adopted: if it buys nothing over the
                          region gate, that is direct evidence that local judging suffices.

    Note this is the "whole thing" half of the acceptance rule only. The "as it stands
    right now" half is `--recheck`, and the two are independent -- which is the point of
    running them as a 2x2 rather than a line.
    """
    if cfg.caste_gate == "local":
        return (caste.field(measure_signals(schedule, slot, cfg), cfg.weights),
                caste.field(measure_signals(forked, slot, cfg), cfg.weights))
    if cfg.gate_scope == "board":
        return total_pressure(schedule, cfg), total_pressure(forked, cfg)
    return (region_pressure(schedule, slot, cfg),
            region_pressure(forked, slot, cfg))


def tick(schedule, states, now, cfg, log, c, proposer, colony, bandit=None):
    # ---- Phase 1: DECAY, and settle the verdicts that have come due ----
    #
    # Settling happens here, before anything is proposed, because a delayed reward is
    # only worth having if it is in hand when the allocation is made. Note the ordering
    # against the gate: the gate judged these moves the instant they were made, and this
    # is the loop finding out, several ticks later, whether it was right.
    if bandit is not None:
        bandit.settle_due(now, schedule,
                          lambda s, slot: region_pressure(s, slot, cfg))
        if cfg.decay:
            bandit.decay()
    if cfg.decay:
        for key, st in states.items():
            before = st.fitness
            st.fitness = pf.half_life_decay(st.fitness, dt=1, half_life=cfg.half_life)
            log(3, f"  decay  {key}: fitness {before:.3f} → {st.fitness:.3f}")

    pres = " ".join(f"{region_pressure(schedule, s, cfg):.1f}" for s in pf.SLOTS)
    log(1, f"── tick {now:>3} │ total P = {total_pressure(schedule, cfg):.2f} "
           f"│ P/slot [{pres}]")

    # ---- Phase 2: PROPOSE (with skip reasons) ----
    # Castes are shuffled every tick. A fixed order would be a standing priority --
    # i.e. a hierarchy smuggled in through the iteration order.
    candidates = []   # (slot, caste, patch)
    for slot in pf.SLOTS:
        signals = measure_signals(schedule, slot, cfg)
        order = list(colony)
        random.shuffle(order)

        # Pass 1: who is eligible to act here at all. Threshold and cooldown decide
        # *whether*; the allocation below only decides *how many*.
        eligible = {}
        for caste in order:
            p = caste.field(signals, cfg.weights)
            cc = c["caste"][caste.name]
            if p < caste.threshold:
                cc["skip_threshold"] += 1
                c["skip_threshold"] += 1
                log(2, f"  slot {slot} {caste.name:8s} P^c={p:.2f}  SKIP: below threshold")
                continue
            if is_inhibited(states, slot, caste, now, cfg, colony):
                cc["skip_inhibited"] += 1
                c["skip_inhibited"] += 1
                log(2, f"  slot {slot} {caste.name:8s} P^c={p:.2f}  SKIP: inhibited")
                continue
            # The durability trace gets its say on ATTENDANCE, not on effort. This is the
            # only consumer of it that can change how many writers commit per tick.
            if cfg.bandit_inhibit in ("eligibility", "random") and not castes_mod.admits(
                    bandit, slot, caste.name, cfg.bandit_inhibit, cfg.eligibility_p):
                cc["skip_durability"] += 1
                c["skip_durability"] += 1
                log(2, f"  slot {slot} {caste.name:8s} P^c={p:.2f}  SKIP: stayed home")
                continue
            eligible[caste.name] = p

        # Pass 2: how loudly each eligible caste answers. Under `fixed` this is a
        # constant and the loop is exactly as it was.
        # The response curve's midpoint is NOT the activation threshold, though it
        # defaulted to it and that turned out to matter: the fields here are integers
        # times weights, so the smallest live stimulus (1.0) is already 2x a 0.5
        # threshold and the curve is saturated before it starts. Separate knob.
        if cfg.caste_budget == "bandit":
            budget = castes_mod.allocate_bandit(eligible, cfg.proposals, bandit, slot,
                                                cfg.bandit_alloc)
        else:
            budget = castes_mod.allocate(
                eligible, cfg.proposals, cfg.caste_budget,
                cfg.threshold if cfg.response_scale is None else cfg.response_scale)
        for caste in order:
            if caste.name not in eligible:
                continue
            p = eligible[caste.name]
            cc = c["caste"][caste.name]
            k = budget[caste.name]
            cc["tries"] += k
            # The proposer sees this region's cells and its own signal readings. It never
            # receives `schedule` for any other slot -- locality is structural, not asked for.
            patches = proposer.propose(schedule, slot, k,
                                       signals, cfg.weights, caste=caste)
            if not patches:
                # Not an error: a forager cannot act on a full block. Idleness is a
                # legitimate caste answer and is counted separately from rejection.
                cc["idle"] += 1
                log(2, f"  slot {slot} {caste.name:8s} P^c={p:.2f}  ACTIVE but no legal move")
                continue
            log(2, f"  slot {slot} {caste.name:8s} P^c={p:.2f}  ACTIVE → {k} tries "
                   f"→ {len(patches)} proposals")
            cc["proposals"] += len(patches)
            candidates.extend((slot, caste, patch) for patch in patches)
    c["proposals"] += len(candidates)

    # ---- Phase 3: VALIDATE on forks ----
    best = {}   # (slot, caste.name) -> (improvement, patch, caste)
    for slot, caste, patch in candidates:
        before, after = gate_before_after(schedule, pf.apply_patch(schedule, patch),
                                          slot, caste, cfg)
        improvement = before - after
        key = (slot, caste.name)
        if improvement > 0:
            c["improving"] += 1
            c["caste"][caste.name]["improving"] += 1
            if key not in best or improvement > best[key][0]:
                verdict = "candidate (best so far)"
                best[key] = (improvement, patch, caste)
            else:
                verdict = "improving, but not best"
        elif improvement == 0:
            c["rejected_neutral"] += 1
            verdict = "REJECT: no improvement"
        else:
            c["rejected_worse"] += 1
            verdict = "REJECT: raises pressure"
        log(2, f"    {caste.name:8s} slot {slot} {cell_str(patch):8s} "
               f"Δ={improvement:+.2f}  {verdict}")

    # --no-validate: ignore the gate, apply one RANDOM proposal per active (region, caste)
    if not cfg.validate:
        best = {}
        for slot, caste, _ in candidates:
            key = (slot, caste.name)
            if key in best:
                continue
            patch = random.choice([p for s, cs, p in candidates
                                   if s == slot and cs.name == caste.name])
            before, after = gate_before_after(schedule, pf.apply_patch(schedule, patch),
                                              slot, caste, cfg)
            best[key] = (before - after, patch, caste)

    # ---- Phase 4: APPLY winners, reinforce + inhibit ----
    # Randomised again: two castes can win the same cell in the same tick, and whoever
    # commits second is re-checked against the board the first one left behind.
    winners = list(best.items())
    if len(colony) > 1:
        # Only meaningful with more than one caste -- and skipping it for the control
        # arm keeps that arm on the exact random stream learnings.md was measured on.
        random.shuffle(winners)
    for (slot, caste_name), (improvement, patch, caste) in winners:
        if cfg.validate and cfg.recheck == "live":
            # Re-validate against the LIVE board, not the fork this was scored on.
            #
            # The seed commits every winner as scored against the pre-tick board, which
            # is what `--recheck fork` (the default) preserves. That is fine while
            # regions are separable and fatal to measure once they are not: under the
            # coverage signal two regions can each place the same unplaced meeting in
            # the same tick, both scored honestly, and produce a duplicate neither
            # proposal could see. Re-checking here closes that race. It is off by
            # default so every row already in learnings.md still reproduces.
            before, after = gate_before_after(schedule, pf.apply_patch(schedule, patch),
                                              slot, caste, cfg)
            if before - after <= 0:
                c["stale"] += 1
                c["caste"][caste_name]["stale"] += 1
                log(2, f"    {caste_name:8s} slot {slot} {cell_str(patch):8s} "
                       f"DROP: a sibling moved first, no longer improving")
                continue
            improvement = before - after

        # separability probe (non-negotiable #4), now in two dimensions.
        # ACROSS REGIONS: did this lower its own block by raising someone else's?
        # ACROSS CASTES:  did it lower its own FIELD by raising a sibling's, in the
        #                 very same block? That second axis only exists once agents
        #                 stop sharing a scalar, and it is the cost of division of labour.
        others_before = {s: region_pressure(schedule, s, cfg)
                         for s in pf.SLOTS if s != slot}
        total_before = total_pressure(schedule, cfg)
        sig_before = measure_signals(schedule, slot, cfg)
        sib_before = {o.name: o.field(sig_before, cfg.weights)
                      for o in colony if o.name != caste_name}
        # The FULL region field an instant before this write, every axis included. Under
        # a caste-local gate this is exactly the number the proposing caste could not
        # see, which is why a credit signal built on it can carry new information.
        pressure_before = sum(cfg.weights[axis] * v for axis, v in sig_before.items())

        cell, old_value = patch["cell"], schedule[patch["cell"]]
        schedule[cell] = patch["new_value"]
        if bandit is not None:
            # Filed, not credited. Whether this counts as a win is not knowable yet --
            # that is the entire point of grounding on delayed truth rather than on the
            # gate's verdict, which is already in and already says "improvement".
            # Every counterfactual world still open must see this write BEFORE this
            # write opens its own -- otherwise a write lands in the world that is
            # supposed to be missing it.
            bandit.propagate(cell, patch["new_value"])
            shadow = None
            if cfg.bandit_credit == "difference":
                shadow = dict(schedule)
                shadow[cell] = old_value
            bandit.record_write(now, slot, caste_name, cell, old_value,
                                pressure_before, shadow)

        c["applied_checked"] += 1
        if any(region_pressure(schedule, s, cfg) > others_before[s] for s in others_before):
            c["collateral_region"] += 1
        if total_pressure(schedule, cfg) > total_before:
            c["collateral_total"] += 1
        sig_after = measure_signals(schedule, slot, cfg)
        if any(o.field(sig_after, cfg.weights) > sib_before[o.name]
               for o in colony if o.name != caste_name):
            c["collateral_caste"] += 1
            c["caste"][caste_name]["billed_sibling"] += 1

        # Thrash accounting: did this write undo the previous write to the same cell,
        # and was that previous write someone else's? Handing work back and forth is
        # the predicted failure mode of a local gate, so it gets its own counter
        # rather than hiding inside the tick count.
        prev = c["last_write"].get(cell)
        if prev is not None:
            prev_caste, prev_old = prev
            if patch["new_value"] == prev_old:
                c["undo"] += 1
                if prev_caste != caste_name:
                    c["undo_cross_caste"] += 1
            if prev_caste != caste_name:
                c["rewrite_cross_caste"] += 1
        c["last_write"][cell] = (caste_name, old_value)

        st = states[(slot, caste_name)]
        old_fit = st.fitness
        st.fitness = min(st.fitness + cfg.bump, 1.0)
        st.suppress_until = now + castes_mod.cooldown_for(
            bandit, slot, caste_name, cfg.inhibition, cfg.bandit_inhibit)
        st.pressure_ema = pf.ema(st.pressure_ema, region_pressure(schedule, slot, cfg))
        c["applied"] += 1
        c["caste"][caste_name]["applied"] += 1
        log(1, f"  APPLY  slot {slot} {caste_name:8s}: {cell_str(patch)}  "
               f"Δ={improvement:+.2f}  fitness {old_fit:.2f}→{st.fitness:.2f}  "
               f"inhibit→t{now + cfg.inhibition}")

    if not best:
        log(1, "  (no edits this tick)")


# ─────────────────────────────────────────────────────────────────────────────
# Goodhart audit — pressure==0 is the proxy; THIS is the intent.
# ─────────────────────────────────────────────────────────────────────────────

def audit(schedule):
    counts = {mid: 0 for mid in pf.MEETINGS}
    for _, mid in schedule.items():
        if mid is not None:
            counts[mid] += 1
    duplicates = sum(c - 1 for c in counts.values() if c > 1)
    missing = sorted(m for m, c in counts.items() if c == 0)
    return {"counts": counts, "duplicates": duplicates, "missing": missing,
            "gamed": duplicates > 0 or bool(missing)}


# ─────────────────────────────────────────────────────────────────────────────
# Run one experiment with one seed.
# ─────────────────────────────────────────────────────────────────────────────

CASTE_COUNTERS = ("proposals", "improving", "applied", "stale", "idle", "tries",
                  "skip_threshold", "skip_inhibited", "skip_durability",
                  "billed_sibling")


def build_colony(cfg):
    """Instantiate the colony against the axes the LIVE signal actually produces."""
    axes = set(measure_signals(pf.fresh_schedule(), pf.SLOTS[0], cfg))
    return castes_mod.build(cfg.castes, axes, cfg.threshold)


def run_once(seed, cfg, verbosity, proposer=None, colony=None):
    # The `owned` signal needs the meeting->home map; set it here as well as in main()
    # so direct callers (tests, analysis scripts) get the same board.
    if cfg.signal == "owned":
        globals()["OWNERSHIP"] = problems.get(cfg.problem).ownership()

    def log(level, msg):
        if verbosity >= level:
            print(msg)

    if proposer is None:
        proposer = proposers.build(cfg.proposer, model=cfg.llm_model,
                                   max_calls=cfg.llm_max_calls)
    if colony is None:
        colony, _ = build_colony(cfg)
    random.seed(seed)
    schedule = pf.fresh_schedule()
    states = caste_states(colony)
    counters = {k: 0 for k in ("proposals", "improving", "applied",
                               "rejected_neutral", "rejected_worse",
                               "skip_threshold", "skip_inhibited",
                               "applied_checked", "collateral_region",
                               "collateral_total", "collateral_caste",
                               "stale", "undo", "undo_cross_caste",
                               "rewrite_cross_caste", "skip_durability")}
    counters["caste"] = {c.name: {k: 0 for k in CASTE_COUNTERS} for c in colony}
    counters["last_write"] = {}
    bandit = (castes_mod.Bandit(cfg.bandit_scope, cfg.bandit_half_life, cfg.bandit_settle,
                                cfg.bandit_credit)
              if (cfg.caste_budget == "bandit" or cfg.bandit_inhibit != "off") else None)

    solved_at = None
    for now in range(cfg.max_ticks):
        tick(schedule, states, now, cfg, log, counters, proposer, colony, bandit)
        if total_pressure(schedule, cfg) == 0:
            solved_at = now
            break

    result = {"seed": seed, "solved_at": solved_at,
              "final_pressure": total_pressure(schedule, cfg),
              "audit": audit(schedule), "counters": counters,
              "schedule": schedule, "proposer": proposer, "colony": colony,
              "bandit": bandit}
    return result


def report_proposer(proposer):
    """Only interesting for the llm arm: what did the proposals actually cost, and
    how often did the proposer fail? Failures are reported, never silently absorbed."""
    s = proposer.stats
    if proposer.name == "random":
        return
    total = s["calls"] + s.get("pool_hits", 0)
    hit_rate = s.get("pool_hits", 0) / total * 100 if total else 0
    print(f"proposer    {proposer.name} │ {s['calls']} API calls, "
          f"{s.get('pool_hits', 0)} served from pool ({hit_rate:.0f}%) │ "
          f"{s['patches']} patches proposed")
    bad = (s.get("rejected", 0) + s.get("refusals", 0)
           + s.get("errors", 0) + s.get("budget_skips", 0))
    if bad:
        print(f"            FAILURES: {s.get('rejected', 0)} malformed, "
              f"{s.get('refusals', 0)} refused, {s.get('errors', 0)} errored, "
              f"{s.get('budget_skips', 0)} skipped (call budget)")


def report_bandit(colony, bandit, cfg, per_caste=None):
    """What the durability trace learned, and whether it had anything to learn from.

    `resolved` is the honest denominator: a bandit that judged 40 writes across a run is
    not a bandit, it is noise with a Beta distribution attached. Printed first for that
    reason.
    """
    if bandit is None:
        return
    s = bandit.stats
    n = s["resolved"]
    if not n:
        print("bandit      nothing settled — no write survived to its verdict")
        return
    print(f"bandit      {cfg.bandit_scope}-scoped, {cfg.bandit_credit} credit │ "
          f"{n} writes judged │ {s['wins']} credited, {s['losses']} blamed "
          f"({s['losses'] / n * 100:.1f}% blamed)"
          + (f" │ {s['excused']} reverts excused" if s.get("excused") else "")
          + (f" │ {s['neutral']} made no difference "
             f"({s['neutral'] / n * 100:.0f}%)" if s.get("neutral") else ""))
    for caste in colony:
        if per_caste is not None:
            w, l = per_caste[caste.name]
        elif cfg.bandit_scope == "colony":
            w, l = bandit.counts.get(caste.name, [0.0, 0.0])
        else:
            w = sum(v[0] for k, v in bandit.counts.items() if k[1] == caste.name)
            l = sum(v[1] for k, v in bandit.counts.items() if k[1] == caste.name)
        rate = (w + 1.0) / (w + l + 2.0)
        print(f"  {caste.name:8s} durability {rate * 100:5.1f}%  "
              f"(decayed counts {w:.1f} stood / {l:.1f} reverted)")


def report_castes(colony, c, cfg):
    """Division of labour, and what it cost.

    The two numbers that matter are not in the solve rate. `billed` is the caste
    analogue of the separability probe: moves this caste accepted that raised a
    SIBLING's field in the same block -- work handed sideways to an agent that never
    agreed to it. `undo` is whether that hand-off turned into a loop.
    """
    if len(colony) == 1:
        return
    print(f"\ncastes ({cfg.caste_gate} gate, {cfg.caste_inhibit}-scoped inhibition):")
    for caste in colony:
        s = c["caste"][caste.name]
        acc = s["improving"] / s["proposals"] * 100 if s["proposals"] else 0
        print(f"  {caste.describe():44s} {s['proposals']:6d} proposed │ "
              f"{acc:4.1f}% improving │ {s['applied']:4d} applied │ "
              f"{s['idle']:4d} idle │ {s['stale']:3d} stale │ "
              f"{s['billed_sibling']:4d} billed a sibling")
    n = c["applied_checked"]
    if n:
        print(f"  cross-caste collateral: {c['collateral_caste']}/{n} applied moves "
              f"({c['collateral_caste'] / n * 100:.1f}%) raised a sibling caste's field "
              f"in the same block")
        print(f"  thrash: {c['rewrite_cross_caste']}/{n} writes landed on a cell a "
              f"DIFFERENT caste wrote last │ {c['undo']} straight reverts "
              f"({c['undo_cross_caste']} of them cross-caste)")


def report_single(r, cfg):
    c, a = r["counters"], r["audit"]
    print()
    if r["solved_at"] is not None:
        print(f"RESULT seed={r['seed']}: pressure hit 0 at tick {r['solved_at']}")
    else:
        print(f"RESULT seed={r['seed']}: NOT solved in {cfg.max_ticks} ticks "
              f"(final pressure {r['final_pressure']:.2f})")
    print(pf.pretty(r["schedule"]))

    print(f"\ngoodhart audit (intent = every meeting exactly once):")
    for mid, n in a["counts"].items():
        flag = "" if n == 1 else "   ← !"
        print(f"  meeting {mid}: placed {n}×{flag}")
    if a["gamed"]:
        print(f"  VERDICT: GAMED — proxy satisfied, intent violated "
              f"({a['duplicates']} duplicate placements, missing: {a['missing'] or 'none'})")
    else:
        print("  VERDICT: clean — proxy and intent agree")

    eff = c["improving"] / c["proposals"] * 100 if c["proposals"] else 0
    print(f"\nproposal economy: {c['proposals']} proposed │ "
          f"{c['improving']} improving ({eff:.0f}%) │ {c['applied']} applied │ "
          f"{c['rejected_neutral']} neutral, {c['rejected_worse']} harmful rejected")
    print(f"skips: {c['skip_threshold']} below-threshold, {c['skip_inhibited']} inhibited")
    report_castes(r["colony"], c, cfg)
    report_bandit(r["colony"], r["bandit"], cfg)
    report_proposer(r["proposer"])
    n = c["applied_checked"]
    if n:
        print(f"separability: {c['collateral_region']}/{n} applied moves raised another "
              f"region's pressure │ {c['collateral_total']}/{n} raised TOTAL pressure")


# ─────────────────────────────────────────────────────────────────────────────
# Aggregate mode: many seeds → statistics you can put in learnings.md.
# ─────────────────────────────────────────────────────────────────────────────

def run_many(n_seeds, cfg):
    # One proposer across every seed: for the llm arm that shares the prompt cache,
    # which is the difference between hundreds of API calls and thousands.
    proposer = proposers.build(cfg.proposer, model=cfg.llm_model,
                               max_calls=cfg.llm_max_calls)
    colony, dropped = build_colony(cfg)
    if dropped:
        print(f"note        dropped blind caste(s) {', '.join(dropped)} — "
              f"the {cfg.signal} signal has no axis they can sense")

    # Progress reporting. The LLM arm runs minutes per seed and previously produced no
    # output at all until the whole experiment finished, which makes a stalled run and a
    # slow run look identical -- and the cost is real money either way. Default to every
    # seed when a live model is in the loop, every 10% otherwise.
    every = cfg.progress if cfg.progress else (1 if cfg.proposer != "random"
                                               else max(1, n_seeds // 10))
    started = time.time()
    results = []
    for seed in range(n_seeds):
        results.append(run_once(seed, cfg, verbosity=0, proposer=proposer, colony=colony))
        done = len(results)
        if done % every and done != n_seeds:
            continue
        elapsed = time.time() - started
        solved = [r for r in results if r["solved_at"] is not None]
        rate = f"{len(solved) / done * 100:.0f}%"
        med = (f"{statistics.median([r['solved_at'] for r in solved]):.0f}"
               if solved else "—")
        gamed = sum(1 for r in solved if r["audit"]["gamed"])
        line = (f"[{elapsed / 60:5.1f}m] seed {done}/{n_seeds} │ solved {rate} │ "
                f"median {med} ticks │ gamed {gamed}/{len(solved)}")
        s = proposer.stats
        if proposer.name != "random":
            pool = s.get("pool_hits", 0)
            visits = s["calls"] + pool
            eta = elapsed / done * (n_seeds - done) / 60
            line += (f" │ {s['calls']} API calls "
                     f"({pool / visits * 100:.0f}% pooled) │ ETA {eta:4.1f}m")
            bad = (s.get("rejected", 0) + s.get("refusals", 0)
                   + s.get("errors", 0) + s.get("budget_skips", 0))
            if bad:
                line += f" │ {bad} failures"
        print(line, flush=True)
    solved = [r for r in results if r["solved_at"] is not None]
    ticks = [r["solved_at"] for r in solved]
    gamed = [r for r in solved if r["audit"]["gamed"]]
    props = sum(r["counters"]["proposals"] for r in results)
    impr = sum(r["counters"]["improving"] for r in results)

    print(f"EXPERIMENT  {n_seeds} seeds, max {cfg.max_ticks} ticks")
    print(f"knobs       {cfg.knobs()}")
    print(f"solve rate  {len(solved)}/{n_seeds} ({len(solved)/n_seeds*100:.0f}%)")

    # A 0% solve rate on its own says nothing about the failure mode: stuck at a
    # plateau, still descending when the budget ran out, and oscillating all look
    # identical from the solve rate alone. Report where the unsolved runs stopped.
    stuck = [r for r in results if r["solved_at"] is None]
    if stuck:
        finals = sorted(r["final_pressure"] for r in stuck)
        dups = [r["audit"]["duplicates"] for r in stuck]
        missing = [len(r["audit"]["missing"]) for r in stuck]
        print(f"unsolved    {len(stuck)} runs stalled │ final pressure "
              f"median {statistics.median(finals):.2f} "
              f"(min {finals[0]:.2f}, max {finals[-1]:.2f}) │ "
              f"median {statistics.median(dups):.0f} duplicate placements, "
              f"{statistics.median(missing):.0f} meetings never placed")
    if ticks:
        print(f"ticks       median {statistics.median(ticks):.0f} │ "
              f"mean {statistics.mean(ticks):.1f} │ "
              f"p90 {sorted(ticks)[int(0.9 * (len(ticks)-1))]} │ max {max(ticks)}")
        print(f"goodhart    {len(gamed)}/{len(solved)} solves gamed "
              f"({len(gamed)/len(solved)*100:.0f}%) — duplicate/missing meetings at pressure 0")
    print(f"economy     {impr}/{props} proposals improving ({impr/props*100:.0f}%)"
          if props else "economy     no proposals made")
    appl = sum(r["counters"]["applied_checked"] for r in results)
    coll_r = sum(r["counters"]["collateral_region"] for r in results)
    coll_t = sum(r["counters"]["collateral_total"] for r in results)
    if appl:
        print(f"separability {coll_r}/{appl} applied moves raised another region "
              f"({coll_r/appl*100:.1f}%) │ {coll_t}/{appl} raised TOTAL pressure "
              f"({coll_t/appl*100:.1f}%)")

    if len(colony) > 1:
        print(f"castes      {cfg.caste_gate} gate, {cfg.caste_inhibit}-scoped inhibition")
        for caste in colony:
            s = {k: sum(r["counters"]["caste"][caste.name][k] for r in results)
                 for k in CASTE_COUNTERS}
            acc = s["improving"] / s["proposals"] * 100 if s["proposals"] else 0
            share = s["applied"] / max(appl, 1) * 100
            print(f"  {caste.describe():44s} {acc:4.1f}% improving │ "
                  f"{share:4.1f}% of applied moves │ "
                  f"{s['idle']:6d} idle │ {s['stale']:5d} stale")
        if appl:
            cc = sum(r["counters"]["collateral_caste"] for r in results)
            xw = sum(r["counters"]["rewrite_cross_caste"] for r in results)
            ud = sum(r["counters"]["undo"] for r in results)
            udx = sum(r["counters"]["undo_cross_caste"] for r in results)
            print(f"  cross-caste {cc}/{appl} applied moves raised a sibling's field "
                  f"({cc / appl * 100:.1f}%)")
            print(f"  thrash      {xw}/{appl} writes landed on another caste's cell "
                  f"({xw / appl * 100:.1f}%) │ {ud} reverts ({udx} cross-caste)")

    bandits = [r["bandit"] for r in results if r["bandit"] is not None]
    if bandits:
        agg = castes_mod.Bandit(cfg.bandit_scope, cfg.bandit_half_life, cfg.bandit_settle)
        for key in ("wins", "losses", "resolved"):
            agg.stats[key] = sum(b.stats[key] for b in bandits)
        # Sum the FINAL decayed counts across seeds: what each caste's reputation looked
        # like at the end of a run, averaged over runs.
        per_caste = {}
        for caste in colony:
            w = l = 0.0
            for b in bandits:
                if cfg.bandit_scope == "colony":
                    bw, bl = b.counts.get(caste.name, [0.0, 0.0])
                else:
                    bw = sum(v[0] for k, v in b.counts.items() if k[1] == caste.name)
                    bl = sum(v[1] for k, v in b.counts.items() if k[1] == caste.name)
                w += bw / len(bandits)
                l += bl / len(bandits)
            per_caste[caste.name] = (w, l)
        report_bandit(colony, agg, cfg, per_caste)

    report_proposer(proposer)

    # paste-ready row for learnings.md
    med = f"{statistics.median(ticks):.0f}" if ticks else "—"
    gam = f"{len(gamed)/len(solved)*100:.0f}%" if solved else "—"
    print(f"\nlearnings.md row:\n"
          f"| {cfg.knobs()} | {len(solved)/n_seeds*100:.0f}% | {med} | {gam} |  |")


# ─────────────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Lab bench for pressure_field.py")
    ap.add_argument("--seed", type=int, default=7, help="single-run seed (default 7)")
    ap.add_argument("--seeds", type=int, help="aggregate mode: run seeds 0..N-1")
    ap.add_argument("-v", "--verbose", action="count", default=1,
                    help="-v per-tick summary (default), -vv every proposal")
    ap.add_argument("-q", "--quiet", action="store_true", help="suppress tick logs")
    ap.add_argument("--gap-weight", type=float, default=1.0)
    ap.add_argument("--overlap-weight", type=float, default=5.0)
    ap.add_argument("--dup-weight", type=float, default=3.0,
                    help="coverage mode: cost per duplicate placement")
    ap.add_argument("--signal", choices=["occupancy", "coverage", "owned"],
                    default="occupancy",
                    help="occupancy = the seed's gameable signal; coverage = "
                         "intent-aligned but shares a term across regions; owned = "
                         "coverage with each meeting given a home, so every axis is "
                         "strictly local and total pressure is a true sum of parts")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--inhibition", type=int, default=2)
    ap.add_argument("--bump", type=float, default=0.4)
    ap.add_argument("--half-life", type=float, default=5)
    ap.add_argument("--proposals", type=int, default=4)
    ap.add_argument("--max-ticks", type=int, default=200)
    ap.add_argument("--progress", type=int, default=0,
                    help="print a progress line every N seeds in aggregate mode "
                         "(default: every seed on the llm arm, every 10%% otherwise)")
    ap.add_argument("--problem", choices=sorted(problems.REGISTRY), default="toy",
                    help="problem instance to run (see problems.py)")
    ap.add_argument("--proposer", choices=["random", "llm"], default="random",
                    help="random = the seed's control arm; llm = a live Claude call")
    ap.add_argument("--llm-model", default=None,
                    help=f"default {proposers.LLMProposer.DEFAULT_MODEL}; "
                         "claude-haiku-4-5 is the cheap arm")
    ap.add_argument("--llm-max-calls", type=int, default=None,
                    help="hard ceiling on API round-trips (cache hits are free)")
    ap.add_argument("--castes", choices=sorted(castes_mod.PRESETS), default="mono",
                    help="mono = the single-caste control; split = sensor+repertoire "
                         "specialisation; sense-only/act-only isolate one half each")
    ap.add_argument("--caste-gate", choices=["global", "local"], default="global",
                    help="global = every caste is judged on the whole region field; "
                         "local = each caste is judged only on the axes it senses")
    ap.add_argument("--caste-inhibit", choices=["caste", "region"], default="caste",
                    help="caste = cooldown binds only the caste that acted (default); "
                         "region = one caste's edit silences every caste there")
    ap.add_argument("--caste-budget", choices=["fixed", "share", "response", "bandit"],
                    default="fixed",
                    help="how many tries each active caste sends: fixed = the flat "
                         "--proposals each (control); share = one pot per block split by "
                         "demand; response = each caste decides alone from its own field "
                         "(Bonabeau), never exceeding the flat allocation; bandit = "
                         "Thompson sampling on how well each caste's writes SURVIVE, "
                         "which is the one signal the acceptance gate cannot see")
    ap.add_argument("--bandit-scope", choices=["colony", "region"], default="colony",
                    help="colony = one durability reputation per caste board-wide (a "
                         "global trace); region = one per (block, caste), strictly local "
                         "but far fewer samples")
    ap.add_argument("--bandit-inhibit",
                    choices=["off", "eligibility", "cooldown", "random"], default="off",
                    help="point the durability trace at ATTENDANCE instead of effort: "
                         "eligibility = show up with probability = sampled durability; "
                         "cooldown = stretch the post-write cooldown by 1/durability; "
                         "random = the same throttle with the SIGNAL REMOVED (the control "
                         "any of the above must beat at matched writes per tick)")
    ap.add_argument("--eligibility-p", type=float, default=0.5,
                    help="the `random` control's fixed show-up probability")
    ap.add_argument("--bandit-alloc", choices=["share", "absolute"], default="share",
                    help="share = divide a fixed pot by durability (redistributes only); "
                         "absolute = each caste sends base x its own sampled rate, so a "
                         "colony whose work is being undone spends less overall")
    ap.add_argument("--bandit-half-life", type=float, default=20,
                    help="ticks; win/loss counts erode like every other trace")
    ap.add_argument("--bandit-credit",
                    choices=["revert", "progress", "marginal", "difference"],
                    default="revert",
                    help="how blame is assigned: revert = was my write undone (measured "
                         "to be an inverse of value); progress = a revert is excused if "
                         "the block improved anyway; marginal = is the block better than "
                         "an instant before I wrote, on the FULL field (the difference-"
                         "reward question, and the axes a local gate cannot see); "
                         "difference = the real thing, scored against a shadow board in "
                         "which this write never happened and every later write did")
    ap.add_argument("--bandit-settle", type=int, default=3,
                    help="ticks a write must survive before it is judged a win")
    ap.add_argument("--response-scale", type=float, default=None,
                    help="midpoint of the response curve (default: the activation "
                         "threshold). Must sit INSIDE the live stimulus range or the "
                         "curve saturates and graded allocation degenerates to flat.")
    ap.add_argument("--gate-scope", choices=["region", "board"], default="region",
                    help="what the acceptance gate scores: region = this block only "
                         "(the seed's local gate); board = total pressure everywhere, "
                         "which breaks locality on purpose so the cost can be measured")
    ap.add_argument("--recheck", choices=["fork", "live"], default="fork",
                    help="fork = commit winners as scored on the pre-tick board (the "
                         "seed's behaviour); live = re-validate each winner against the "
                         "board the previous winner left behind")
    ap.add_argument("--no-validate", action="store_true",
                    help="kill the gate: apply a random proposal unconditionally")
    ap.add_argument("--no-decay", action="store_true",
                    help="kill decay: traces never erode")
    args = ap.parse_args()

    cfg = Config(gap_weight=args.gap_weight, overlap_weight=args.overlap_weight,
                 dup_weight=args.dup_weight, signal=args.signal,
                 threshold=args.threshold, inhibition=args.inhibition,
                 bump=args.bump, half_life=args.half_life,
                 proposals=args.proposals, max_ticks=args.max_ticks,
                 problem=args.problem, progress=args.progress,
                 proposer=args.proposer, llm_model=args.llm_model,
                 llm_max_calls=args.llm_max_calls,
                 castes=args.castes, caste_gate=args.caste_gate,
                 caste_inhibit=args.caste_inhibit, recheck=args.recheck,
                 gate_scope=args.gate_scope, caste_budget=args.caste_budget,
                 response_scale=args.response_scale,
                 bandit_scope=args.bandit_scope, bandit_alloc=args.bandit_alloc,
                 bandit_inhibit=args.bandit_inhibit, eligibility_p=args.eligibility_p,
                 bandit_credit=args.bandit_credit,
                 bandit_half_life=args.bandit_half_life,
                 bandit_settle=args.bandit_settle,
                 validate=not args.no_validate, decay=not args.no_decay)

    problem = problems.get(cfg.problem)
    pf.load_problem(problem)
    globals()["OWNERSHIP"] = problem.ownership()
    print(problem.describe())

    if args.seeds:
        run_many(args.seeds, cfg)
    else:
        verbosity = 0 if args.quiet else args.verbose
        colony, dropped = build_colony(cfg)
        print(f"knobs: {cfg.knobs()}")
        print(f"colony: {' | '.join(c.describe() for c in colony)}"
              + (f"   (dropped blind: {', '.join(dropped)})" if dropped else "") + "\n")
        r = run_once(args.seed, cfg, verbosity, colony=colony)
        report_single(r, cfg)


if __name__ == "__main__":
    main()
