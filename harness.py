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
from dataclasses import dataclass

import pressure_field as pf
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
        if self.signal == "coverage":
            parts.insert(3, f"dupW={self.dup_weight}")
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
# ─────────────────────────────────────────────────────────────────────────────

def tick(schedule, states, now, cfg, log, c, proposer):
    # ---- Phase 1: DECAY ----
    if cfg.decay:
        for slot, st in states.items():
            before = st.fitness
            st.fitness = pf.half_life_decay(st.fitness, dt=1, half_life=cfg.half_life)
            log(2, f"  decay  slot {slot}: fitness {before:.3f} → {st.fitness:.3f}")

    fit = " ".join(f"{states[s].fitness:.2f}" for s in pf.SLOTS)
    pres = " ".join(f"{region_pressure(schedule, s, cfg):.1f}" for s in pf.SLOTS)
    log(1, f"── tick {now:>3} │ total P = {total_pressure(schedule, cfg):.2f} "
           f"│ P/slot [{pres}] │ fitness [{fit}]")

    # ---- Phase 2: PROPOSE (with skip reasons) ----
    candidates = []   # (slot, patch)
    for slot in pf.SLOTS:
        st = states[slot]
        p = region_pressure(schedule, slot, cfg)
        if p < cfg.threshold:
            c["skip_threshold"] += 1
            log(2, f"  slot {slot}  P={p:.2f}  SKIP: below threshold ({p:.2f} < {cfg.threshold})")
            continue
        if st.is_inhibited(now):
            c["skip_inhibited"] += 1
            log(2, f"  slot {slot}  P={p:.2f}  SKIP: inhibited until t{st.suppress_until}")
            continue
        log(2, f"  slot {slot}  P={p:.2f}  ACTIVE → {cfg.proposals} proposals")
        # The proposer sees this region's cells and its own signal readings. It never
        # receives `schedule` for any other slot -- locality is structural, not asked for.
        region_signals = measure_signals(schedule, slot, cfg)
        for patch in proposer.propose(schedule, slot, cfg.proposals,
                                      region_signals, cfg.weights):
            candidates.append((slot, patch))
    c["proposals"] += len(candidates)

    # ---- Phase 3: VALIDATE on forks ----
    best_per_region = {}   # slot -> (improvement, patch)
    for slot, patch in candidates:
        before = region_pressure(schedule, slot, cfg)
        after = region_pressure(pf.apply_patch(schedule, patch), slot, cfg)
        improvement = before - after
        if improvement > 0:
            c["improving"] += 1
            if slot not in best_per_region or improvement > best_per_region[slot][0]:
                verdict = "candidate (best so far)"
                best_per_region[slot] = (improvement, patch)
            else:
                verdict = "improving, but not best"
        elif improvement == 0:
            c["rejected_neutral"] += 1
            verdict = "REJECT: no improvement"
        else:
            c["rejected_worse"] += 1
            verdict = "REJECT: raises pressure"
        log(2, f"    propose slot {slot} {cell_str(patch):8s} Δ={improvement:+.2f}  {verdict}")

    # --no-validate: ignore the gate, apply one RANDOM proposal per active region
    if not cfg.validate:
        best_per_region = {}
        active_slots = {slot for slot, _ in candidates}
        for slot in active_slots:
            patch = random.choice([p for s, p in candidates if s == slot])
            before = region_pressure(schedule, slot, cfg)
            after = region_pressure(pf.apply_patch(schedule, patch), slot, cfg)
            best_per_region[slot] = (before - after, patch)

    # ---- Phase 4: APPLY winners, reinforce + inhibit ----
    for slot, (improvement, patch) in best_per_region.items():
        # separability probe (non-negotiable #4): this patch was accepted because
        # it lowers ITS OWN region's pressure. Check whether it silently raised
        # anyone else's -- i.e. whether a local win was a global loss.
        others_before = {s: region_pressure(schedule, s, cfg)
                         for s in pf.SLOTS if s != slot}
        total_before = total_pressure(schedule, cfg)

        schedule[patch["cell"]] = patch["new_value"]

        c["applied_checked"] += 1
        if any(region_pressure(schedule, s, cfg) > others_before[s] for s in others_before):
            c["collateral_region"] += 1
        if total_pressure(schedule, cfg) > total_before:
            c["collateral_total"] += 1
        st = states[slot]
        old_fit = st.fitness
        st.fitness = min(st.fitness + cfg.bump, 1.0)
        st.suppress_until = now + cfg.inhibition
        st.pressure_ema = pf.ema(st.pressure_ema, region_pressure(schedule, slot, cfg))
        c["applied"] += 1
        log(1, f"  APPLY  slot {slot}: {cell_str(patch)}  Δ={improvement:+.2f}  "
               f"fitness {old_fit:.2f}→{st.fitness:.2f}  inhibit→t{now + cfg.inhibition}")

    if not best_per_region:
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

def run_once(seed, cfg, verbosity, proposer=None):
    def log(level, msg):
        if verbosity >= level:
            print(msg)

    if proposer is None:
        proposer = proposers.build(cfg.proposer, model=cfg.llm_model,
                                   max_calls=cfg.llm_max_calls)
    random.seed(seed)
    schedule = pf.fresh_schedule()
    states = {slot: pf.RegionState() for slot in pf.SLOTS}
    counters = {k: 0 for k in ("proposals", "improving", "applied",
                               "rejected_neutral", "rejected_worse",
                               "skip_threshold", "skip_inhibited",
                               "applied_checked", "collateral_region",
                               "collateral_total")}

    solved_at = None
    for now in range(cfg.max_ticks):
        tick(schedule, states, now, cfg, log, counters, proposer)
        if total_pressure(schedule, cfg) == 0:
            solved_at = now
            break

    result = {"seed": seed, "solved_at": solved_at,
              "final_pressure": total_pressure(schedule, cfg),
              "audit": audit(schedule), "counters": counters,
              "schedule": schedule, "proposer": proposer}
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
    results = [run_once(seed, cfg, verbosity=0, proposer=proposer)
               for seed in range(n_seeds)]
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
    ap.add_argument("--signal", choices=["occupancy", "coverage"], default="occupancy",
                    help="occupancy = the seed's gameable signal; coverage = intent-aligned")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--inhibition", type=int, default=2)
    ap.add_argument("--bump", type=float, default=0.4)
    ap.add_argument("--half-life", type=float, default=5)
    ap.add_argument("--proposals", type=int, default=4)
    ap.add_argument("--max-ticks", type=int, default=200)
    ap.add_argument("--problem", choices=sorted(problems.REGISTRY), default="toy",
                    help="problem instance to run (see problems.py)")
    ap.add_argument("--proposer", choices=["random", "llm"], default="random",
                    help="random = the seed's control arm; llm = a live Claude call")
    ap.add_argument("--llm-model", default=None,
                    help=f"default {proposers.LLMProposer.DEFAULT_MODEL}; "
                         "claude-haiku-4-5 is the cheap arm")
    ap.add_argument("--llm-max-calls", type=int, default=None,
                    help="hard ceiling on API round-trips (cache hits are free)")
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
                 problem=args.problem, proposer=args.proposer, llm_model=args.llm_model,
                 llm_max_calls=args.llm_max_calls,
                 validate=not args.no_validate, decay=not args.no_decay)

    problem = problems.get(cfg.problem)
    pf.load_problem(problem)
    print(problem.describe())

    if args.seeds:
        run_many(args.seeds, cfg)
    else:
        verbosity = 0 if args.quiet else args.verbose
        print(f"knobs: {cfg.knobs()}\n")
        r = run_once(args.seed, cfg, verbosity)
        report_single(r, cfg)


if __name__ == "__main__":
    main()
