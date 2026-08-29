"""
arena.py — a level playing field for "no boss" vs "boss".

Why this file exists, and why it deliberately shares almost nothing with harness.py.

Everything in learnings.md was measured on a 60-cell board that fits in one head. That is
the regime where a coordinator wins automatically: it can see everything, score everything,
and serialise every write. We spent seven experiments tuning the *other* side of that
match, and several of the sharpest findings -- the commit race, the coin-flip result, the
correlated-proposer cost -- are descriptions of problems a coordinator simply does not
have. None of it is evidence about hierarchy, because no hierarchical arm was ever run.

So the question is not "which wins". It is **where do they cross, and is the crossing point
anywhere real.** The variable that should govern the crossing is the coordinator's whole
advantage: how much of the problem a single decision-maker can see. Cap that, and a boss
must sample or summarise and starts losing information -- while the stigmergic side does
not notice, because its agents never saw more than one region anyway.

FAIRNESS RULES, which are the entire point of this file:

  1. One substrate. Same board, same signal, same proposer, same validate-on-fork gate.
     The ONLY difference between the arms is who decides what gets written.
  2. Both arms stripped. No castes, no bandits, no credit assignment, no durability
     traces. Every mechanism tuned on the old board stays out of this comparison.
  3. The same observability budget applies to BOTH. Handing the boss the whole board while
     the workers get one column each assumes the answer.
  4. The same proposal budget per tick, split among whoever is acting. Experiment 1 in
     learnings.md was nearly ruined by one arm simply thinking more; not twice.
  5. Cost is counted in **cells inspected** and **proposals evaluated**, not ticks. Ticks
     favour the parallel arm by construction, so they are reported separately as the
     parallelism axis rather than as the headline.

FALSIFIABLE PREDICTION, recorded before running: the coordinator wins at every budget
large enough to hold the whole board, the stigmergic arm is flat in the budget because it
never used it, and the lines cross somewhere below full observability. If the coordinator
wins at EVERY budget, this project's premise is wrong on this problem and that is the
finding.
"""

import argparse
import random
import statistics
from dataclasses import dataclass, field

import pressure_field as pf
import problems


# ─────────────────────────────────────────────────────────────────────────────
# The shared substrate. Reimplemented here in ~30 lines rather than imported from
# harness.py, on purpose: a clean-room comparison should be auditable end to end
# without tracing through a module carrying twenty knobs from other experiments.
# ─────────────────────────────────────────────────────────────────────────────

WEIGHTS = {"gap": 1.0, "overlap": 5.0, "dup": 3.0}

# How strongly regions are coupled. This is the knob the first arena run pointed at.
#
# With it at 0 the problem is nearly separable -- a region's quality depends almost
# entirely on its own cells -- and the first sweep showed the two architectures are then
# *identical* at full visibility. That makes sense in hindsight: if a local score already
# approximates the global goal, a boss's global view has nothing left to add.
#
# The coupling here is a turnaround cost: the same room used in two ADJACENT slots is
# penalised, because it needs resetting between bookings. It is deliberately invisible to
# any single region's own cells, so it is exactly the kind of cost that local greedy
# optimisation is supposed to be bad at -- and that a coordinator is supposed to earn its
# keep on. Workers may peek at the one adjacent cell per room (a bounded neighbourhood,
# and they are charged cells_inspected for it); the boss sees the whole graph.
COUPLING = 0.0


def turnaround(schedule, slots):
    """Penalty for a room reused in adjacent slots, counted over the given slots."""
    if COUPLING <= 0:
        return 0.0
    n = 0
    for slot in slots:
        nxt = slot + 1
        if slot not in pf.SLOTS or nxt not in pf.SLOTS:
            continue
        for room in pf.ROOMS:
            if schedule[(room, slot)] is not None and schedule[(room, nxt)] is not None:
                n += 1
    return COUPLING * n


def signals(schedule, slot):
    """The coverage signal: the intent-aligned one from learnings.md."""
    base = pf.measure_signals(schedule, slot)          # reuse the overlap sensor

    placements = {}
    for mid in schedule.values():
        if mid is not None:
            placements[mid] = placements.get(mid, 0) + 1

    unplaced = sum(1 for m in pf.MEETINGS if placements.get(m, 0) == 0)
    empty_here = sum(1 for room in pf.ROOMS if schedule[(room, slot)] is None)
    dup_here = sum(placements.get(schedule[(room, slot)], 0) - 1
                   for room in pf.ROOMS if schedule[(room, slot)] is not None)

    return {"gap": float(min(unplaced, empty_here)),
            "overlap": base["overlap"], "dup": float(dup_here)}


def region_pressure(schedule, slot):
    """A worker's view: its own cells, plus the turnaround cost on its own boundaries.

    The boundary term is what a bounded local neighbourhood buys -- the worker can see
    that the room next door is busy, but it cannot see two slots away and it cannot
    trade off against a region it is not in.
    """
    base = sum(WEIGHTS[a] * v for a, v in signals(schedule, slot).items())
    return base + turnaround(schedule, [slot - 1, slot])


def total_pressure(schedule):
    return sum(region_pressure(schedule, s) for s in pf.SLOTS)


def objective(schedule):
    """The TRUE goal, counted once: every meeting placed exactly once, no conflicts.

    This is not the sum of region pressures, and the difference is the whole reason this
    function exists. Summing per-region coverage pressure double-counts "meeting M is
    unplaced" once per region -- proved in learnings.md to be a broken global objective
    that vetoes the only repair for a double-booking. An earlier version of this file
    handed the boss that broken sum and it solved 10% of boards at full visibility. That
    was the boss being crippled by the workers' decomposition, not by hierarchy, and
    reporting it would have been a straightforward smear.

    A real coordinator optimises the intent directly. So this is the intent.
    """
    counts = {}
    for mid in schedule.values():
        if mid is not None:
            counts[mid] = counts.get(mid, 0) + 1
    missing = sum(1 for m in pf.MEETINGS if counts.get(m, 0) == 0)
    dup = sum(c - 1 for c in counts.values() if c > 1)
    overlap = 0
    for slot in pf.SLOTS:
        seen = {}
        for room in pf.ROOMS:
            mid = schedule[(room, slot)]
            if mid is not None:
                for person in pf.MEETINGS[mid]:
                    seen[person] = seen.get(person, 0) + 1
        overlap += sum(c - 1 for c in seen.values() if c > 1)
    return (WEIGHTS["gap"] * missing + WEIGHTS["dup"] * dup
            + WEIGHTS["overlap"] * overlap + turnaround(schedule, pf.SLOTS))


def propose(schedule, slot):
    """The same uniformly random single-cell edit both arms get. Neither side is
    allowed a smarter generator than the other."""
    return {"cell": (random.choice(pf.ROOMS), slot),
            "new_value": random.choice([None] + list(pf.MEETINGS))}


def apply_to(schedule, patch):
    forked = dict(schedule)
    forked[patch["cell"]] = patch["new_value"]
    return forked


def audit(schedule):
    counts = {mid: 0 for mid in pf.MEETINGS}
    for mid in schedule.values():
        if mid is not None:
            counts[mid] += 1
    return {"duplicates": sum(c - 1 for c in counts.values() if c > 1),
            "missing": [m for m, c in counts.items() if c == 0]}


@dataclass
class Rules:
    budget_cells: int = 0        # how much ONE decision-maker may inspect per tick
    proposals: int = 24          # total proposals per tick, split among whoever acts
    threshold: float = 0.5
    inhibition: int = 2
    max_ticks: int = 600
    problem: str = "scaled"
    # --- experiment A: unreliable agents -------------------------------------
    outage: float = 0.0          # per-agent, per-tick chance of being unavailable
    death: float = 0.0           # per-agent, per-tick chance of dying permanently
    boss_standby: bool = False   # a replacement boss takes over, with an empty belief
    worker_standby: bool = False # a dead worker's region gets a fresh (stateless) agent
    # --- experiment B: a constraint no local view can evaluate ----------------
    room_budget: int = 0         # at most this many DISTINCT rooms across the whole board


def rooms_in_use(schedule):
    """A board-wide count. No region can compute this from its own cells at any radius."""
    return len({room for (room, _), mid in schedule.items() if mid is not None})


def room_penalty(schedule, rules):
    if not rules.room_budget:
        return 0.0
    return WEIGHTS["overlap"] * max(0, rooms_in_use(schedule) - rules.room_budget)


@dataclass
class Cost:
    ticks: int = 0
    cells_inspected: int = 0     # the coordinator's bottleneck, made countable
    proposals: int = 0
    writes: int = 0
    solved_at: int = None


# ─────────────────────────────────────────────────────────────────────────────
# ONE tick loop, two policies.
#
# Both arms run this same function. Fairness is therefore structural rather than
# asserted: there is no second implementation that could quietly drift. Everything --
# activation threshold, inhibition, one write per region per tick, sequential commit
# with re-validation -- is identical. Exactly two things differ, and they are precisely
# what "having a boss" means:
#
#   WHO LOOKS   workers each inspect their own region and nothing else, so their cost
#               scales with how many are active. The boss inspects one window per tick,
#               capped by its budget, and pays for it whether or not it acts.
#
#   WHAT COUNTS AS BETTER
#               a worker accepts a move that lowers ITS OWN region's pressure. The boss
#               accepts a move that lowers the total pressure of everything it can see.
#               At full visibility that is the true global objective, which is the
#               boss's entire structural advantage.
#
# An earlier version of this file gave the boss a greedy inner loop with no inhibition
# and it solved 10% of boards at full visibility -- it burned into a local minimum while
# the workers, throttled by their cooldowns, kept escaping. That was a bug in the
# comparison, not a finding about hierarchy, and it is exactly the kind of thing this
# rewrite is meant to make impossible.
# ─────────────────────────────────────────────────────────────────────────────

def run(seed, rules, boss):
    random.seed(seed)
    schedule = pf.fresh_schedule()
    suppress = {slot: 0 for slot in pf.SLOTS}
    dead = set()                 # regions whose agent has died for good
    boss_alive, boss_reboot = True, 0
    last_seen = {slot: -1 for slot in pf.SLOTS}
    # What the boss thinks the board looks like. Starts correct (an empty board is
    # public knowledge) and goes stale wherever it has not looked recently.
    belief = pf.fresh_schedule()
    cost = Cost()
    region_size = len(pf.ROOMS)
    budget = rules.budget_cells or (region_size * len(pf.SLOTS))
    n_visible = max(1, min(len(pf.SLOTS), budget // region_size))

    for now in range(rules.max_ticks):
        cost.ticks = now + 1

        # ---- experiment A: agents are unreliable --------------------------------
        # Each agent is equally unreliable, which is the physically meaningful way to
        # compare: the same per-agent hazard, applied to one agent or to N of them.
        if rules.death:
            if boss:
                if boss_alive and random.random() < rules.death:
                    boss_alive = False
                    # A standby takes over after a beat, with NO memory of the board --
                    # the steelman, since a boss can obviously be made redundant.
                    boss_reboot = now + 3 if rules.boss_standby else rules.max_ticks
                if not boss_alive and now >= boss_reboot:
                    boss_alive, belief = True, pf.fresh_schedule()
                    last_seen = {slot: -1 for slot in pf.SLOTS}
                if not boss_alive:
                    continue                  # nobody is deciding anything
            else:
                for slot in pf.SLOTS:
                    if slot not in dead and random.random() < rules.death:
                        dead.add(slot)
                # The symmetric steelman. CLAUDE.md says agents are "small,
                # interchangeable, and replaceable" -- so letting the boss have a standby
                # while orphaning a dead worker's region forever is not a fair model of
                # the architecture's own claim. A worker carries no state, so replacing
                # it is strictly easier than replacing a boss.
                if rules.worker_standby and dead:
                    revived = {s for s in dead if random.random() < 1 / 3}
                    dead -= revived

        if boss:
            # The boss cannot act on what it has not paid to observe. It looks where it
            # has looked least recently -- memory and a sensible policy, so the
            # comparison is against a boss playing well rather than a strawman.
            visible = sorted(pf.SLOTS,
                             key=lambda s: (last_seen[s], random.random()))[:n_visible]
            for slot in visible:
                last_seen[slot] = now
                for room in pf.ROOMS:                 # inspecting refreshes belief
                    belief[(room, slot)] = schedule[(room, slot)]
            cost.cells_inspected += region_size * len(visible)
            eligible = [s for s in visible
                        if region_pressure(schedule, s) >= rules.threshold
                        and suppress[s] <= now]
        else:
            eligible = [s for s in pf.SLOTS
                        if region_pressure(schedule, s) >= rules.threshold
                        and suppress[s] <= now and s not in dead]
            # Each worker reads its own region only, and would not benefit from more.
            # This is the line the budget sweep is testing: it does not move.
            visible = eligible
            # own region, plus one adjacent cell per room in each direction when the
            # coupling term is live and actually has to be observed
            per_agent = region_size * (3 if COUPLING > 0 else 1)
            if rules.room_budget:
                per_agent += 1            # the one published scalar
            cost.cells_inspected += per_agent * len(eligible)

        # Transient outage: an agent that is simply not there this tick.
        if rules.outage:
            if boss:
                if random.random() < rules.outage:
                    continue
            else:
                eligible = [s for s in eligible if random.random() >= rules.outage]

        if not eligible:
            if objective(schedule) + room_penalty(schedule, rules) == 0:
                cost.solved_at = now
                break
            continue

        def gain(patch, slot):
            """A worker scores its own region's pressure. The boss scores the REAL
            objective, evaluated on its belief about the board.

            Belief is exact for regions it inspected this tick -- including the one it is
            writing to -- and stale elsewhere. That is the honest model of a coordinator
            under partial observability, and it is precisely where it should start losing:
            not by being given a worse objective, but by acting on older information.
            """
            if not boss:
                forked = apply_to(schedule, patch)
                # The room budget is a board-wide count. A worker cannot derive it from
                # its own cells at any radius -- so it reads it as a single published
                # scalar in the medium (a pheromone, not a coordinator), charged one
                # cell of observation. Whether one shared number can substitute for a
                # global view is exactly the stigmergic claim, made testable.
                return ((region_pressure(schedule, slot) + room_penalty(schedule, rules))
                        - (region_pressure(forked, slot) + room_penalty(forked, rules)))
            return ((objective(belief) + room_penalty(belief, rules))
                    - (objective(apply_to(belief, patch))
                       + room_penalty(apply_to(belief, patch), rules)))

        per = max(1, rules.proposals // len(eligible))
        winners = []
        for slot in eligible:
            best = None
            for _ in range(per):
                patch = propose(schedule, slot)
                cost.proposals += 1
                g = gain(patch, slot)
                if g > 0 and (best is None or g > best[0]):
                    best = (g, patch)
            if best:
                winners.append((slot, best[1]))

        random.shuffle(winners)
        for slot, patch in winners:
            if gain(patch, slot) <= 0:
                continue                      # somebody moved first; re-validated
            schedule[patch["cell"]] = patch["new_value"]
            belief[patch["cell"]] = patch["new_value"]
            cost.writes += 1
            suppress[slot] = now + rules.inhibition

        # An external referee calls it, on the real board, by the real goal -- so neither
        # arm is scored on its own proxy.
        if objective(schedule) + room_penalty(schedule, rules) == 0:
            cost.solved_at = now
            break
    return cost, schedule


def run_stigmergic(seed, rules):
    return run(seed, rules, boss=False)


def run_coordinator(seed, rules):
    return run(seed, rules, boss=True)


ARMS = {"stigmergic": run_stigmergic, "coordinator": run_coordinator}


def compare(arm, rules, seeds):
    fn = ARMS[arm]
    runs = [fn(s, rules) for s in range(seeds)]
    solved = [(c, sch) for c, sch in runs if c.solved_at is not None]
    clean = sum(1 for c, sch in solved
                if not audit(sch)["duplicates"] and not audit(sch)["missing"])
    if not solved:
        return {"arm": arm, "solve": 0.0, "ticks": None, "cells": None,
                "proposals": None, "writes": None, "clean": 0.0}
    return {
        "arm": arm,
        "solve": len(solved) / seeds,
        "ticks": statistics.median(c.ticks for c, _ in solved),
        "cells": statistics.median(c.cells_inspected for c, _ in solved),
        "proposals": statistics.median(c.proposals for c, _ in solved),
        "writes": statistics.median(c.writes for c, _ in solved),
        "clean": clean / len(solved),
    }


def main():
    ap = argparse.ArgumentParser(description="no-boss vs boss, same substrate")
    ap.add_argument("--problem", default="scaled", choices=sorted(problems.REGISTRY))
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--proposals", type=int, default=24)
    ap.add_argument("--max-ticks", type=int, default=600)
    ap.add_argument("--coupling", type=float, default=0.0,
                    help="penalty per room reused in adjacent slots; 0 = separable")
    ap.add_argument("--room-budget", type=int, default=0,
                    help="at most this many DISTINCT rooms across the whole board. No "
                         "region can compute this from its own cells at any range; the "
                         "agents read it as one published number, the coordinator "
                         "computes it from what it can see.")
    ap.add_argument("--outage", type=float, default=0.0,
                    help="per-agent, per-step chance of being absent (and returning)")
    ap.add_argument("--death", type=float, default=0.0,
                    help="per-agent, per-step chance of failing permanently")
    ap.add_argument("--boss-standby", action="store_true",
                    help="a replacement coordinator takes over, with no memory of the board")
    ap.add_argument("--worker-standby", action="store_true",
                    help="a failed agent's region gets a fresh, stateless agent")
    ap.add_argument("--budgets", type=int, nargs="*", default=None,
                    help="observability budgets in CELLS (default: a sweep from one "
                         "region up to the whole board)")
    args = ap.parse_args()

    globals()["COUPLING"] = args.coupling
    problem = problems.get(args.problem)
    pf.load_problem(problem)
    region_size, n_regions = len(problem.rooms), len(problem.slots)
    board = region_size * n_regions
    print(f"{problem.describe()}   region = {region_size} cells, board = {board} cells")
    print(f"{args.seeds} seeds │ {args.proposals} proposals/tick shared │ coverage signal "
          f"│ same random proposer both arms │ coupling={args.coupling}\n")

    budgets = args.budgets or sorted({region_size, board // 4 or region_size,
                                      board // 2, board * 3 // 4, board})
    budgets = [b for b in budgets if b >= region_size]

    common = dict(proposals=args.proposals, max_ticks=args.max_ticks,
                  problem=args.problem, room_budget=args.room_budget,
                  outage=args.outage, death=args.death,
                  boss_standby=args.boss_standby, worker_standby=args.worker_standby)
    rules = Rules(**common)
    s = compare("stigmergic", rules, args.seeds)
    print(f"{'arm':30s} {'solve':>6s} {'clean':>6s} {'ticks':>7s} "
          f"{'cells seen':>11s} {'proposals':>10s} {'writes':>7s}")
    print(f"{'no boss (sees 1 region)':30s} {s['solve']*100:5.0f}% {s['clean']*100:5.0f}% "
          f"{s['ticks']:7.0f} {s['cells']:11.0f} {s['proposals']:10.0f} {s['writes']:7.0f}")
    for b in budgets:
        rules_b = Rules(budget_cells=b, **common)
        c = compare("coordinator", rules_b, args.seeds)
        pct = b / board * 100
        label = f"boss, sees {b}/{board} cells ({pct:.0f}%)"
        if c["ticks"] is None:
            print(f"{label:30s} {c['solve']*100:5.0f}% {'—':>6s} {'—':>7s} "
                  f"{'—':>11s} {'—':>10s} {'—':>7s}")
        else:
            print(f"{label:30s} {c['solve']*100:5.0f}% {c['clean']*100:5.0f}% "
                  f"{c['ticks']:7.0f} {c['cells']:11.0f} {c['proposals']:10.0f} "
                  f"{c['writes']:7.0f}")


if __name__ == "__main__":
    main()
