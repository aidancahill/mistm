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


# ─────────────────────────────────────────────────────────────────────────────
# Config: every constant from pressure_field.py, promoted to a knob.
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Config:
    gap_weight: float = 1.0
    overlap_weight: float = 5.0
    threshold: float = 0.5        # ACTIVATION_THRESHOLD
    inhibition: int = 2           # INHIBITION_TICKS
    bump: float = 0.4             # FITNESS_BUMP
    half_life: float = 5          # DECAY_HALF_LIFE
    proposals: int = 4            # PROPOSALS_PER_REGION
    validate: bool = True         # False = apply a random proposal, no gate
    decay: bool = True            # False = traces never erode
    max_ticks: int = 200

    @property
    def weights(self):
        return {"gap": self.gap_weight, "overlap": self.overlap_weight}

    def knobs(self):
        """One-line knob summary for logs and the lab notebook."""
        parts = [
            f"gapW={self.gap_weight}", f"ovlW={self.overlap_weight}",
            f"thr={self.threshold}", f"inh={self.inhibition}",
            f"bump={self.bump}", f"hl={self.half_life}", f"prop={self.proposals}",
        ]
        if not self.validate:
            parts.append("NO-VALIDATE")
        if not self.decay:
            parts.append("NO-DECAY")
        return " ".join(parts)


def region_pressure(schedule, slot, weights):
    """Same as pf.region_pressure but with injectable weights."""
    signals = pf.measure_signals(schedule, slot)
    return sum(weights[axis] * value for axis, value in signals.items())


def total_pressure(schedule, weights):
    return sum(region_pressure(schedule, slot, weights) for slot in pf.SLOTS)


def cell_str(patch):
    room, slot = patch["cell"]
    val = patch["new_value"]
    return f"{room}←{'·' if val is None else val}"


# ─────────────────────────────────────────────────────────────────────────────
# Instrumented tick — mirrors pf.tick() phase by phase, but narrates and counts.
# ─────────────────────────────────────────────────────────────────────────────

def tick(schedule, states, now, cfg, log, c):
    w = cfg.weights

    # ---- Phase 1: DECAY ----
    if cfg.decay:
        for slot, st in states.items():
            before = st.fitness
            st.fitness = pf.half_life_decay(st.fitness, dt=1, half_life=cfg.half_life)
            log(2, f"  decay  slot {slot}: fitness {before:.3f} → {st.fitness:.3f}")

    fit = " ".join(f"{states[s].fitness:.2f}" for s in pf.SLOTS)
    pres = " ".join(f"{region_pressure(schedule, s, w):.1f}" for s in pf.SLOTS)
    log(1, f"── tick {now:>3} │ total P = {total_pressure(schedule, w):.2f} "
           f"│ P/slot [{pres}] │ fitness [{fit}]")

    # ---- Phase 2: PROPOSE (with skip reasons) ----
    candidates = []   # (slot, patch)
    for slot in pf.SLOTS:
        st = states[slot]
        p = region_pressure(schedule, slot, w)
        if p < cfg.threshold:
            c["skip_threshold"] += 1
            log(2, f"  slot {slot}  P={p:.2f}  SKIP: below threshold ({p:.2f} < {cfg.threshold})")
            continue
        if st.is_inhibited(now):
            c["skip_inhibited"] += 1
            log(2, f"  slot {slot}  P={p:.2f}  SKIP: inhibited until t{st.suppress_until}")
            continue
        log(2, f"  slot {slot}  P={p:.2f}  ACTIVE → {cfg.proposals} proposals")
        for _ in range(cfg.proposals):
            candidates.append((slot, pf.propose_patch(schedule, slot)))
    c["proposals"] += len(candidates)

    # ---- Phase 3: VALIDATE on forks ----
    best_per_region = {}   # slot -> (improvement, patch)
    for slot, patch in candidates:
        before = region_pressure(schedule, slot, w)
        after = region_pressure(pf.apply_patch(schedule, patch), slot, w)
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
            before = region_pressure(schedule, slot, w)
            after = region_pressure(pf.apply_patch(schedule, patch), slot, w)
            best_per_region[slot] = (before - after, patch)

    # ---- Phase 4: APPLY winners, reinforce + inhibit ----
    for slot, (improvement, patch) in best_per_region.items():
        schedule[patch["cell"]] = patch["new_value"]
        st = states[slot]
        old_fit = st.fitness
        st.fitness = min(st.fitness + cfg.bump, 1.0)
        st.suppress_until = now + cfg.inhibition
        st.pressure_ema = pf.ema(st.pressure_ema, region_pressure(schedule, slot, w))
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

def run_once(seed, cfg, verbosity):
    def log(level, msg):
        if verbosity >= level:
            print(msg)

    random.seed(seed)
    schedule = pf.fresh_schedule()
    states = {slot: pf.RegionState() for slot in pf.SLOTS}
    counters = {k: 0 for k in ("proposals", "improving", "applied",
                               "rejected_neutral", "rejected_worse",
                               "skip_threshold", "skip_inhibited")}

    solved_at = None
    for now in range(cfg.max_ticks):
        tick(schedule, states, now, cfg, log, counters)
        if total_pressure(schedule, cfg.weights) == 0:
            solved_at = now
            break

    result = {"seed": seed, "solved_at": solved_at,
              "final_pressure": total_pressure(schedule, cfg.weights),
              "audit": audit(schedule), "counters": counters,
              "schedule": schedule}
    return result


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


# ─────────────────────────────────────────────────────────────────────────────
# Aggregate mode: many seeds → statistics you can put in learnings.md.
# ─────────────────────────────────────────────────────────────────────────────

def run_many(n_seeds, cfg):
    results = [run_once(seed, cfg, verbosity=0) for seed in range(n_seeds)]
    solved = [r for r in results if r["solved_at"] is not None]
    ticks = [r["solved_at"] for r in solved]
    gamed = [r for r in solved if r["audit"]["gamed"]]
    props = sum(r["counters"]["proposals"] for r in results)
    impr = sum(r["counters"]["improving"] for r in results)

    print(f"EXPERIMENT  {n_seeds} seeds, max {cfg.max_ticks} ticks")
    print(f"knobs       {cfg.knobs()}")
    print(f"solve rate  {len(solved)}/{n_seeds} ({len(solved)/n_seeds*100:.0f}%)")
    if ticks:
        print(f"ticks       median {statistics.median(ticks):.0f} │ "
              f"mean {statistics.mean(ticks):.1f} │ "
              f"p90 {sorted(ticks)[int(0.9 * (len(ticks)-1))]} │ max {max(ticks)}")
        print(f"goodhart    {len(gamed)}/{len(solved)} solves gamed "
              f"({len(gamed)/len(solved)*100:.0f}%) — duplicate/missing meetings at pressure 0")
    print(f"economy     {impr}/{props} proposals improving ({impr/props*100:.0f}%)"
          if props else "economy     no proposals made")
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
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--inhibition", type=int, default=2)
    ap.add_argument("--bump", type=float, default=0.4)
    ap.add_argument("--half-life", type=float, default=5)
    ap.add_argument("--proposals", type=int, default=4)
    ap.add_argument("--max-ticks", type=int, default=200)
    ap.add_argument("--no-validate", action="store_true",
                    help="kill the gate: apply a random proposal unconditionally")
    ap.add_argument("--no-decay", action="store_true",
                    help="kill decay: traces never erode")
    args = ap.parse_args()

    cfg = Config(gap_weight=args.gap_weight, overlap_weight=args.overlap_weight,
                 threshold=args.threshold, inhibition=args.inhibition,
                 bump=args.bump, half_life=args.half_life,
                 proposals=args.proposals, max_ticks=args.max_ticks,
                 validate=not args.no_validate, decay=not args.no_decay)

    if args.seeds:
        run_many(args.seeds, cfg)
    else:
        verbosity = 0 if args.quiet else args.verbose
        print(f"knobs: {cfg.knobs()}\n")
        r = run_once(args.seed, cfg, verbosity)
        report_single(r, cfg)


if __name__ == "__main__":
    main()
