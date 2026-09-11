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
import copy
import math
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


# Chance that a proposal is a SWAP of two cells rather than a single-cell edit. At 0 the
# proposer is the one every row in learnings.md used. A swap is the smallest move that can
# make one thing worse while making another better -- the move a single-cell proposer
# cannot express, and the reason the count and contiguity rungs are valleys nobody
# crosses from a scrambled board. The two arms draw swaps differently, and that difference
# is the point: a worker swaps two cells of ITS OWN REGION, the boss swaps any two cells IT
# CAN SEE. This is the first place in the arena where the boss's wider view gives it a
# move the workers do not have, rather than only a wider check on the same moves.
SWAP = 0.0

# Rule 5 said a change is kept only if the score IMPROVES. Every valley found in the repair
# regime was a flat move that rule refuses: a duplicate inside a room's run can be walked to
# the end of the run at zero cost and cleared there, and nobody may take the first step.
# FLAT is the chance a zero-change move is accepted. It is now 0.3 by default -- measured
# to cost nothing on boards that were already solving and to take the contiguity rung from
# 15% to 95% for both arms -- and the rule reads "keep only if the score does not get
# worse". `--flat 0` is the old strict rule, and reproduces every row measured before
# 2026-09-10.
FLAT = 0.3

# How far a WORKER's swap may reach: the partner cell is drawn from a slot within REACH of
# its own. 0 is the region-only swap. This is the control for the coordinator's one win:
# if a worker that can see one slot either side closes the gaps the region-only worker
# cannot, the loss was about reach, not about having a coordinator. A worker is charged
# for the extra regions it can now see and score.
REACH = 0


def accept(g):
    """Rule 5, with the one relaxation under test. No random draw unless FLAT > 0, so
    every earlier row consumes the random numbers it always did."""
    return g > 0 or (g == 0 and FLAT > 0 and random.random() < FLAT)


def propose(schedule, slot, partner_slots=None):
    """The same uniformly random proposer both arms get. With SWAP > 0, some proposals
    exchange two cells: the second cell is drawn from `partner_slots` (the worker's own
    slot, or everything the boss can see this tick)."""
    if SWAP > 0 and random.random() < SWAP:
        a = (random.choice(pf.ROOMS), slot)
        b = (random.choice(pf.ROOMS), random.choice(partner_slots or [slot]))
        if a == b:
            b = (random.choice([r for r in pf.ROOMS if r != a[0]]), b[1])
        return {"writes": [(a, schedule[b]), (b, schedule[a])]}
    return {"cell": (random.choice(pf.ROOMS), slot),
            "new_value": random.choice([None] + list(pf.MEETINGS))}


def writes_of(patch):
    """A patch as a list of (cell, new value), whichever form it came in."""
    return patch["writes"] if "writes" in patch else [(patch["cell"], patch["new_value"])]


def apply_to(schedule, patch):
    forked = dict(schedule)
    for cell, new in writes_of(patch):
        forked[cell] = new
    return forked


def audit(schedule):
    counts = {mid: 0 for mid in pf.MEETINGS}
    for mid in schedule.values():
        if mid is not None:
            counts[mid] += 1
    return {"duplicates": sum(c - 1 for c in counts.values() if c > 1),
            "missing": [m for m, c in counts.items() if c == 0]}



# ─────────────────────────────────────────────────────────────────────────────
# THE CONSTRAINT LADDER
#
# The one thing this project has shown is that a whole-board constraint can be carried
# by something published in the medium rather than by an agent that can see everything.
# This section asks how far that goes, by building constraints of increasing structure
# and, for each, sweeping the SIZE of the published trace until the agents stop matching
# the coordinator.
#
# Three rules make the measurement mean something.
#
#   1. A worker may use the constraint ONLY through `delta()`, which sees the published
#      trace and the worker's own region and nothing else. The previous version of this
#      experiment did not have this rule: workers called room_penalty() on the whole
#      forked board, which is a counterfactual oracle over all 60 cells, not a published
#      number. That level is kept below, named `oracle`, and sized honestly at the whole
#      board, so the old result stays reproducible and its cost is visible.
#
#   2. Trace size is counted in BITS, not in "numbers". Counting numbers is gameable --
#      a set of R rooms packs into one integer -- and "one published number" was exactly
#      that error.
#
#   3. A trace must be MAINTAINABLE BY THE WRITERS. Every write updates the trace through
#      `update()`, using only the cell that changed. Nothing ever rescans the board
#      mid-tick. `--verify-trace` checks the maintained trace against a recomputation at
#      the end of every tick, so "locally maintainable" is a checked property rather than
#      a claim. A trace that only a global scan can produce is a coordinator wearing a
#      different hat, and is reported as such.
# ─────────────────────────────────────────────────────────────────────────────

PEN_W = 5.0          # what one unit of constraint violation costs, = the overlap weight

# How hard a worker prices what its trace cannot tell it. Every level below the sufficient
# statistic has to guess -- "is this room already open?", "is this person already in here?"
# -- and the strength of that guess is a free parameter. Judging a small trace at one
# arbitrary setting is how this repository has manufactured wins before, so it is a flag
# and it gets swept from 0 (ignore what you cannot see) to 1 (price it at the prior).
PRIOR = 1.0

# The other guess a presence note forces. A worker removing a booking behind a note --
# "room R is in use", "person P is in room R", "meeting M is in room R" -- cannot tell
# whether it is removing the LAST booking behind that note, so it cannot tell whether the
# note will still be true afterwards. From an empty board this never comes up, because
# nothing is ever removed. From a scrambled board it decides everything: a worker that
# assumes the note stays true can never credit a repair and never makes one; a worker that
# assumes it is the last one credits every removal, some of them wrongly. Each rung's
# delta used to make this guess silently and each made a different one. Now it is one
# number, swept from 0 (the note stays) to 1 (I was the last).
LAST = 1.0


def board_bits():
    """The board itself, as bits: every cell holds a meeting id or nothing."""
    return len(pf.ROOMS) * len(pf.SLOTS) * math.log2(len(pf.MEETINGS) + 1)


@dataclass
class Trace:
    """What the medium holds. `bits` is the quantity this whole experiment measures."""
    values: dict = field(default_factory=dict)
    scalars: int = 0
    bits: float = 0.0
    presence: bool = False       # True once materialised from fading notes: entries are
                                 # 0/1 whatever the level's usual shape, so a counter
                                 # level's delta must not read them as counts


def canonical(v):
    """Compare published against maintained by VALUE. An earlier version compared repr(),
    which made a set that had been added to and discarded from look different from an
    identical set built fresh, and reported a drift that was not there."""
    if isinstance(v, dict):
        return tuple(sorted((k, canonical(x)) for k, x in v.items()))
    if isinstance(v, (set, frozenset)):
        return tuple(sorted(v))
    if isinstance(v, (list, tuple)):
        return tuple(canonical(x) for x in v)
    return v


def _cap2(n):
    """Counts capped at 2 -- enough to answer "is this the last one?", which is all any
    delta below ever asks. Cheap to publish and USELESS TO MAINTAIN, which is the point:
    a writer that sees a capped 2 cannot decrement out of the cap, because "two or more"
    does not say which. So capped counts are a trace a global observer can publish and a
    swarm of writers cannot keep. The exact levels therefore carry uncapped counts, at
    log2(slots+1) bits an entry instead of log2(3), and that difference is a large part
    of the gap between the smallest trace that WORKS and the smallest trace that works
    WITHOUT anybody looking at the whole board."""
    return 2 if n > 2 else n


def _count_bits():
    """Bits for one uncapped occupancy count: a room can hold at most one booking per
    slot, so every counter in this file is bounded by the number of slots."""
    return math.log2(len(pf.SLOTS) + 1)


class Constraint:
    """A whole-board requirement plus a ladder of traces that might carry it.

    DECAY. The cheap traces above all fail the same way: a worker that removes a booking
    cannot tell whether it removed the last one, so it can never clear a note it once set.
    Design rule 3 says stored values fade unless refreshed, and that rule has never been
    tested in isolation. It is exactly the missing mechanism: if a note fades, nobody has
    to know when to erase it. A worker re-asserts what it can see in its own region every
    step, and anything nobody re-asserts disappears on its own.

    `notes()` is what one region re-asserts, `note_space()` is the whole noticeboard, and
    `materialise()` turns note strengths back into the same readable shape the non-decaying
    levels publish -- so every delta above works unchanged.

    What this is NOT: the union of all regions covers the board, so the refreshed
    noticeboard holds the same information a global recomputation would. The difference is
    that nobody performs that recomputation and no agent ever sees more than its own
    region, which it was already reading and already paying for.

    `penalty` is the truth: the referee scores with it, and so does the coordinator, on
    its belief. The coordinator is never handed a degraded version of the goal -- that
    mistake was made twice in this repository and both times looked like a finding.
    """
    key = ""
    LEVELS = ()                  # smallest trace first
    UNMAINTAINABLE = ()          # levels no writer can keep up to date on its own
    DECAYABLE = ()               # levels that can be carried as fading presence notes

    def notes(self, slot, region):
        """The notes an agent sitting on `slot` re-asserts, from its own cells only."""
        return ()

    def note_space(self):
        """Every note that could exist. One bit each: the size of the noticeboard."""
        return ()

    def materialise(self, trace, level, strength, floor=0.5):
        """Rebuild the readable trace from note strengths."""
        raise NotImplementedError

    def present(self, trace, level):
        """The notes a published trace currently asserts -- the inverse of materialise,
        so a trace can be corrupted note by note without knowing its shape."""
        raise NotImplementedError

    def __init__(self, param):
        self.param = param

    # --- the truth ----------------------------------------------------------
    def penalty(self, schedule):
        raise NotImplementedError

    # --- what gets published ------------------------------------------------
    def publish(self, schedule, level):
        raise NotImplementedError

    def update(self, trace, level, cell, old, new):
        """Fold a single committed write into the trace. Local by construction."""
        raise NotImplementedError

    # --- what a worker can work out from it ---------------------------------
    def delta(self, trace, level, region, patch, schedule):
        """Estimated penalty(after) - penalty(before) for this one move.

        `region` is the worker's own slot: {room: meeting or None}. `schedule` is passed
        for the `oracle` level only, which exists to reproduce the old, wrong behaviour.
        """
        raise NotImplementedError

    def violated(self, trace, level, schedule):
        """Does the published trace say the constraint is broken right now?

        This is what wakes a region up. A region whose own cells are fine has no reason
        to act unless something it can read says the board as a whole is not, and the
        only such thing a worker may read is the trace. `schedule` is consulted by the
        `oracle` level alone, which reads the board by definition.
        """
        if level == "none":
            return False
        if level == "oracle":
            return self.penalty(schedule) > 0
        return self._violated(trace, level)

    def _violated(self, trace, level):
        raise NotImplementedError

    def describe_levels(self):
        return [(lv, *self._size(lv)) for lv in self.LEVELS]

    def _size(self, level):
        t = self.publish(pf.fresh_schedule(), level)
        return t.scalars, t.bits


# ── rung 1: a COUNT ──────────────────────────────────────────────────────────
# "At most K distinct rooms may be used across the whole board."  No region can compute
# this from its own cells at any radius. Sufficient statistic: one capped occupancy count
# per room -- Theta(rooms), and notably independent of the number of slots.

class DistinctRooms(Constraint):
    key = "count"
    LEVELS = ("none", "total", "used-set", "per-room", "oracle")
    # Only the exact statistic can be kept current by the writers. A bare count cannot be
    # updated at all without knowing whether the room was already open, and a bitmap
    # cannot be cleared, because the writer cannot tell whether it held the last booking.
    UNMAINTAINABLE = ("total", "used-set")
    DECAYABLE = ("used-set",)
    # `part:J` publishes the in-use bit for J rooms and a bare count of the rest, which
    # interpolates continuously from `total` (J=0) to `used-set` (J=R). It exists so the
    # minimum can be measured to the bit instead of bracketed between two levels.

    def notes(self, slot, region):
        return [("bit", r) for r in pf.ROOMS if region[r] is not None]

    def note_space(self):
        return [("bit", r) for r in pf.ROOMS]

    def materialise(self, trace, level, strength, floor=0.5):
        trace.presence = True
        trace.values["bit"] = {r: int(strength[("bit", r)] >= floor) for r in pf.ROOMS}

    def present(self, trace, level):
        return {("bit", r) for r, v in trace.values["bit"].items() if v}

    @staticmethod
    def _part(level):
        return int(level.split(":")[1]) if level.startswith("part:") else None

    def penalty(self, schedule):
        used = len({r for (r, _), mid in schedule.items() if mid is not None})
        return PEN_W * max(0, used - self.param)

    def publish(self, schedule, level):
        R = len(pf.ROOMS)
        if level == "none":
            return Trace({}, 0, 0.0)
        cnt = {r: 0 for r in pf.ROOMS}
        for (r, _), mid in schedule.items():
            if mid is not None:
                cnt[r] += 1
        if level == "total":
            used = sum(1 for v in cnt.values() if v)
            return Trace({"used": used}, 1, math.log2(R + 1))
        if level == "used-set":
            return Trace({"bit": {r: 1 if cnt[r] else 0 for r in pf.ROOMS}}, R, float(R))
        J = self._part(level)
        if J is not None:
            named, rest = pf.ROOMS[:J], pf.ROOMS[J:]
            return Trace({"bit": {r: 1 if cnt[r] else 0 for r in named},
                          "rest": sum(1 for r in rest if cnt[r])},
                         J + (1 if rest else 0),
                         J + (math.log2(len(rest) + 1) if rest else 0.0))
        if level == "per-room":
            return Trace({"cnt": dict(cnt)}, R, R * _count_bits())
        if level == "oracle":                       # the old behaviour, sized honestly
            return Trace({}, len(pf.ROOMS) * len(pf.SLOTS), board_bits())
        raise ValueError(level)

    def update(self, trace, level, cell, old, new):
        r = cell[0]
        if level in ("none", "oracle") or (old is None) == (new is None):
            return
        step = 1 if old is None else -1
        if level == "per-room":
            trace.values["cnt"][r] += step
        elif level == "used-set" or level.startswith("part:"):
            if r in trace.values["bit"]:
                if step > 0:
                    trace.values["bit"][r] = 1    # a removal cannot be resolved locally
        elif level == "total":
            if step > 0:
                trace.values["used"] += 0         # likewise: unknowable from a bare count

    def _violated(self, trace, level):
        v, K = trace.values, self.param
        if level == "total":
            return v["used"] > K
        if level == "per-room":
            return sum(1 for c in v["cnt"].values() if c) > K
        used = sum(v["bit"].values())
        return used + (v["rest"] if level.startswith("part:") else 0) > K

    def delta(self, trace, level, region, patch, schedule):
        if level == "none":
            return 0.0
        (r, _), new = patch["cell"], patch["new_value"]
        old = region[r]
        if level == "oracle":
            return (self.penalty(apply_to(schedule, patch)) - self.penalty(schedule))
        if (old is None) == (new is None):
            return 0.0                            # a swap changes no room's occupancy
        R, K = len(pf.ROOMS), self.param
        if level == "per-room":
            cnt = trace.values["cnt"]
            before = sum(1 for v in cnt.values() if v)
            if old is None:
                after = before + (1 if cnt[r] == 0 else 0)
            else:
                after = before - (1 if cnt[r] == 1 else 0)
        elif level.startswith("part:"):
            bit, rest = trace.values["bit"], trace.values["rest"]
            n_rest = len(pf.ROOMS) - len(bit)
            before = sum(bit.values()) + rest
            if r in bit:                          # named: same power as `used-set`
                after = (before + (0 if bit[r] else 1) if old is None
                         else before - LAST * bit[r])
            else:                                 # unnamed: only the count of its cohort
                p_used = rest / n_rest if n_rest else 0.0
                after = (before + PRIOR * (1 - p_used) if old is None
                         else before - PRIOR / len(pf.SLOTS))
        elif level == "used-set":
            bit = trace.values["bit"]
            before = sum(bit.values())
            # exact for an addition; a removal cannot be resolved -- the worker cannot
            # tell whether it holds the room's last booking, so it guesses with LAST
            after = (before + (0 if bit[r] else 1) if old is None
                     else before - LAST * bit[r])
        else:                                     # "total": one number, steelmanned
            before = trace.values["used"]
            # All the worker has is how many rooms are in use. It uses that as a prior:
            # a room it adds to is already in use with probability used/R, and a booking
            # it removes is the room's last with probability ~1/slots.
            after = (before + PRIOR * (1 - before / R) if old is None
                     else before - PRIOR / len(pf.SLOTS))
        return PEN_W * (max(0.0, after - K) - max(0.0, before - K))


# ── rung 2: SET MEMBERSHIP ───────────────────────────────────────────────────
# "Every person's meetings must sit in at most Q distinct rooms across the whole board."
# Not a count of one thing but a set per entity, so the sufficient statistic is a
# person-by-room table: Theta(P*R), which on these instances is already larger than the
# board. The question is whether the empirical minimum is anywhere near that bound.

class PersonRooms(Constraint):
    key = "member"
    LEVELS = ("none", "total", "per-person", "person-room-bits", "person-room", "oracle")
    UNMAINTAINABLE = ("total", "per-person", "person-room-bits")
    DECAYABLE = ("person-room-bits",)

    def notes(self, slot, region):
        return [("cnt", p, r) for r, mid in region.items() if mid is not None
                for p in pf.MEETINGS[mid]]

    def note_space(self):
        return [("cnt", p, r) for p in self._people() for r in pf.ROOMS]

    def materialise(self, trace, level, strength, floor=0.5):
        trace.presence = True
        trace.values["cnt"] = {p: {r: int(strength[("cnt", p, r)] >= floor)
                                   for r in pf.ROOMS} for p in self._people()}

    def present(self, trace, level):
        return {("cnt", p, r) for p, row in trace.values["cnt"].items()
                for r, v in row.items() if v}

    def _table(self, schedule):
        tab = {}
        for (r, _), mid in schedule.items():
            if mid is not None:
                for p in pf.MEETINGS[mid]:
                    tab.setdefault(p, {})[r] = tab.setdefault(p, {}).get(r, 0) + 1
        return tab

    def penalty(self, schedule):
        tab = self._table(schedule)
        return PEN_W * sum(max(0, len(rs) - self.param) for rs in tab.values())

    def _people(self):
        return sorted({p for att in pf.MEETINGS.values() for p in att})

    def publish(self, schedule, level):
        people, R = self._people(), len(pf.ROOMS)
        P = len(people)
        if level == "none":
            return Trace({}, 0, 0.0)
        if level == "oracle":
            return Trace({}, len(pf.ROOMS) * len(pf.SLOTS), board_bits())
        tab = self._table(schedule)
        deg = {p: sum(1 for v in tab.get(p, {}).values() if v) for p in people}
        if level == "total":
            viol = sum(max(0, d - self.param) for d in deg.values())
            return Trace({"viol": viol, "avg_deg": sum(deg.values()) / max(1, P)}, 1,
                         math.log2(P * R + 1))
        if level == "per-person":
            return Trace({"deg": deg}, P, P * math.log2(R + 1))
        if level.startswith("part:"):
            J = int(level.split(":")[1])
            named = people[:J]
            return Trace({"cnt": {p: {r: 1 if tab.get(p, {}).get(r, 0) else 0
                                      for r in pf.ROOMS} for p in named}},
                         J * R, float(J * R))
        cnt = {p: {r: tab.get(p, {}).get(r, 0) for r in pf.ROOMS} for p in people}
        if level == "person-room-bits":
            return Trace({"cnt": {p: {r: 1 if cnt[p][r] else 0 for r in pf.ROOMS}
                                  for p in people}}, P * R, float(P * R))
        if level == "person-room":
            return Trace({"cnt": cnt}, P * R, P * R * _count_bits())
        raise ValueError(level)

    def update(self, trace, level, cell, old, new):
        if level in ("none", "oracle", "total"):
            return
        r = cell[0]
        att_old = pf.MEETINGS[old] if old is not None else set()
        att_new = pf.MEETINGS[new] if new is not None else set()
        if level == "per-person":
            return                     # a degree cannot be maintained without the table
        cnt = trace.values["cnt"]
        bits = level != "person-room"
        for p in att_old | att_new:
            if p not in cnt:              # nobody published anything about this person
                continue
            c = cnt[p][r]
            if p in att_old and p not in att_new:
                if not bits:
                    cnt[p][r] = c - 1
            elif p in att_new and p not in att_old:
                cnt[p][r] = 1 if bits else c + 1

    def _violated(self, trace, level):
        v, Q = trace.values, self.param
        if level == "total":
            return v["viol"] > 0
        if level == "per-person":
            return any(d > Q for d in v["deg"].values())
        return any(sum(1 for c in row.values() if c) > Q for row in v["cnt"].values())

    def delta(self, trace, level, region, patch, schedule):
        if level == "none":
            return 0.0
        (r, _), new = patch["cell"], patch["new_value"]
        old = region[r]
        if level == "oracle":
            return self.penalty(apply_to(schedule, patch)) - self.penalty(schedule)
        att_old = pf.MEETINGS[old] if old is not None else set()
        att_new = pf.MEETINGS[new] if new is not None else set()
        touched = att_old | att_new
        if not touched:
            return 0.0
        Q, R = self.param, len(pf.ROOMS)
        if level in ("person-room", "person-room-bits") or level.startswith("part:"):
            cnt = trace.values["cnt"]
            bits = level != "person-room"
            out = 0.0
            for p in touched:
                if p not in cnt:          # unnamed: the worker knows nothing, prices it 0
                    continue
                row = cnt[p]
                deg = sum(1 for v in row.values() if v)
                c = row[r]
                if p in att_old and p not in att_new:
                    # exact from counts; with bare bits the worker cannot tell whether
                    # it is removing the person's last booking in this room, so LAST
                    after_present = float(c > 1) if not bits else (1 - LAST) * (c > 0)
                elif p in att_new and p not in att_old:
                    after_present = 1.0
                else:
                    after_present = float(c > 0)
                deg2 = deg + (after_present - int(c > 0))
                out += max(0, deg2 - Q) - max(0, deg - Q)
            return PEN_W * out
        if level == "per-person":
            deg = trace.values["deg"]
            out = 0.0
            for p in touched:
                d = deg.get(p, 0)
                # the worker knows how many rooms this person is spread over, but not
                # which, so it prices the move by the chance that this room is new to them
                if p in att_new and p not in att_old:
                    d2 = d + PRIOR * (1 - d / R)
                elif p in att_old and p not in att_new:
                    d2 = d - PRIOR / len(pf.SLOTS)
                else:
                    d2 = d
                out += max(0.0, d2 - Q) - max(0.0, d - Q)
            return PEN_W * out
        # "total": one number for the whole board
        avg = trace.values["avg_deg"]
        pressure = 1.0 if trace.values["viol"] > 0 else 0.0
        pull = sum(PRIOR * (1 - avg / R) if (p in att_new and p not in att_old) else
                   (-PRIOR / len(pf.SLOTS)) if (p in att_old and p not in att_new) else 0.0
                   for p in touched)
        return PEN_W * pressure * pull


# ── rung 3: a PAIRWISE constraint ────────────────────────────────────────────
# "These listed pairs of meetings may not share a room, anywhere on the board." The
# penalty depends on the joint identity of two placements, so no summary indexed by a
# single entity is a sufficient statistic. Pairs are drawn from the planted schedule --
# only pairs that sit in different rooms there -- so a perfect answer still exists.

PAIRS = []
PARTNERS = {}


def build_pairs(problem, n_pairs, seed=7):
    """Conflicting meeting pairs, chosen so the planted schedule already satisfies them."""
    global PAIRS, PARTNERS
    rng = random.Random(seed)
    room_of = {mid: r for (r, _), mid in (problem.planted or {}).items() if mid is not None}
    mids = sorted(problem.meetings)
    ok = [(i, j) for k, i in enumerate(mids) for j in mids[k + 1:]
          if room_of.get(i) != room_of.get(j)]
    rng.shuffle(ok)
    PAIRS = sorted(ok[:n_pairs])
    PARTNERS = {}
    for i, j in PAIRS:
        PARTNERS.setdefault(i, set()).add(j)
        PARTNERS.setdefault(j, set()).add(i)


class PairConflict(Constraint):
    key = "pair"
    LEVELS = ("none", "total", "meeting-room-slot", "meeting-room", "oracle")
    UNMAINTAINABLE = ("total", "meeting-room-slot")
    # under decay this level stops being counts and becomes presence notes, which is the
    # whole point: counts are what made it cost more than the board
    DECAYABLE = ("meeting-room",)

    def notes(self, slot, region):
        return [("cnt", mid, r) for r, mid in region.items() if mid is not None]

    def note_space(self):
        return [("cnt", m, r) for m in pf.MEETINGS for r in pf.ROOMS]

    def materialise(self, trace, level, strength, floor=0.5):
        trace.presence = True
        trace.values["cnt"] = {m: {r: int(strength[("cnt", m, r)] >= floor)
                                   for r in pf.ROOMS} for m in pf.MEETINGS}

    def present(self, trace, level):
        return {("cnt", m, r) for m, row in trace.values["cnt"].items()
                for r, v in row.items() if v}

    def _rooms_of(self, schedule):
        out = {}
        for (r, _), mid in schedule.items():
            if mid is not None:
                out.setdefault(mid, {})[r] = out.setdefault(mid, {}).get(r, 0) + 1
        return out

    def penalty(self, schedule):
        rooms = self._rooms_of(schedule)
        return PEN_W * sum(1 for i, j in PAIRS
                           if set(rooms.get(i, {})) & set(rooms.get(j, {})))

    def publish(self, schedule, level):
        M, R = len(pf.MEETINGS), len(pf.ROOMS)
        if level == "none":
            return Trace({}, 0, 0.0)
        if level == "oracle":
            return Trace({}, len(pf.ROOMS) * len(pf.SLOTS), board_bits())
        rooms = self._rooms_of(schedule)
        if level == "total":
            return Trace({"viol": self.penalty(schedule) / PEN_W}, 1,
                         math.log2(len(PAIRS) + 1))
        if level == "meeting-room-slot":
            # one room index per meeting: where it is, if it is anywhere. Exact while
            # every meeting is placed at most once, lossy the moment one is duplicated.
            where = {m: (sorted(rooms[m])[0] if m in rooms else None) for m in pf.MEETINGS}
            return Trace({"where": where}, M, M * math.log2(R + 1))
        if level == "meeting-room":
            cnt = {m: {r: rooms.get(m, {}).get(r, 0) for r in pf.ROOMS}
                   for m in pf.MEETINGS}
            return Trace({"cnt": cnt}, M * R, M * R * _count_bits())
        if level.startswith("part:"):
            J = int(level.split(":")[1])
            named = sorted(pf.MEETINGS)[:J]
            return Trace({"cnt": {m: {r: 1 if rooms.get(m, {}).get(r, 0) else 0
                                      for r in pf.ROOMS} for m in named}},
                         J * R, float(J * R))
        raise ValueError(level)

    def update(self, trace, level, cell, old, new):
        if level in ("none", "oracle", "total"):
            return
        r = cell[0]
        if level == "meeting-room-slot":
            where = trace.values["where"]
            if old is not None and where.get(old) == r:
                where[old] = None          # may be wrong if it is placed twice
            if new is not None:
                where[new] = r
            return
        cnt = trace.values["cnt"]
        bits = level.startswith("part:")
        if old is not None and old in cnt:
            cnt[old][r] = 0 if bits else cnt[old][r] - 1
        if new is not None and new in cnt:
            cnt[new][r] = 1 if bits else cnt[new][r] + 1

    def _violated(self, trace, level):
        v = trace.values
        if level == "total":
            return v["viol"] > 0
        if level == "meeting-room-slot":
            w = v["where"]
            return any(w.get(i) is not None and w.get(i) == w.get(j) for i, j in PAIRS)
        cnt = v["cnt"]
        return any(i in cnt and j in cnt
                   and any(cnt[i][r] > 0 and cnt[j][r] > 0 for r in pf.ROOMS)
                   for i, j in PAIRS)

    def delta(self, trace, level, region, patch, schedule):
        if level == "none":
            return 0.0
        (r, _), new = patch["cell"], patch["new_value"]
        old = region[r]
        if level == "oracle":
            return self.penalty(apply_to(schedule, patch)) - self.penalty(schedule)
        if level == "total":
            # a bare count of violations says nothing about which move would fix one
            return 0.0

        if level == "meeting-room" or level.startswith("part:"):
            cnt = trace.values["cnt"]
            def here(m, room):
                return m in cnt and cnt[m][room] > 0
        else:
            where = trace.values["where"]
            def here(m, room):
                return where.get(m) == room

        # what changes in THIS room, and only in this room
        after_here = {}
        if old is not None:
            # counts answer "was that the last one?"; a bare room index or a presence
            # note cannot, so those guess with LAST (a switch here: the pair test is
            # a boolean over rooms)
            if level == "meeting-room" and not trace.presence:
                after_here[old] = trace.values["cnt"][old][r] > 1
            else:
                after_here[old] = LAST < 0.5
        if level.startswith("part:"):
            after_here = {m: v for m, v in after_here.items() if m in trace.values["cnt"]}
        if new is not None:
            after_here[new] = True

        def here_after(m, room):
            if room == r and m in after_here:
                return after_here[m]
            return here(m, room)

        # A pair counts once however many rooms it collides in, so the delta has to be
        # taken over the pair's whole row -- per-room bookkeeping double-counts a pair
        # that was already colliding somewhere else.
        touched = {m for m in (old, new) if m is not None}
        pairs = {tuple(sorted((m, j))) for m in touched for j in PARTNERS.get(m, ())}
        out = 0
        for i, j in pairs:
            before = any(here(i, rr) and here(j, rr) for rr in pf.ROOMS)
            aft = any(here_after(i, rr) and here_after(j, rr) for rr in pf.ROOMS)
            out += int(aft) - int(before)
        return PEN_W * out


# ── rung 4: a BOARD-SPANNING ASSIGNMENT ──────────────────────────────────────
# "Every room's occupied slots must be contiguous" -- once a room is closed it may not
# reopen. The penalty is a property of a room's whole pattern down the board, so the
# sufficient statistic is the occupancy layer itself: R*S bits. The planted schedule
# satisfies it, since planted rooms are either used in every slot or in none.

class RoomContiguity(Constraint):
    key = "assign"
    LEVELS = ("none", "total", "per-room-3", "room-bitmap", "oracle")
    UNMAINTAINABLE = ("total", "per-room-3")
    DECAYABLE = ("room-bitmap",)

    def notes(self, slot, region):
        return [("occ", r, slot) for r in pf.ROOMS if region[r] is not None]

    def note_space(self):
        return [("occ", r, s) for r in pf.ROOMS for s in pf.SLOTS]

    def materialise(self, trace, level, strength, floor=0.5):
        trace.presence = True
        trace.values["occ"] = {r: {s for s in pf.SLOTS
                                   if strength[("occ", r, s)] >= floor}
                               for r in pf.ROOMS}

    def present(self, trace, level):
        return {("occ", r, s) for r, occ in trace.values["occ"].items() for s in occ}

    @staticmethod
    def _gaps(occ):
        if not occ:
            return 0
        return (max(occ) - min(occ) + 1) - len(occ)

    def _occ(self, schedule):
        occ = {r: set() for r in pf.ROOMS}
        for (r, s), mid in schedule.items():
            if mid is not None:
                occ[r].add(s)
        return occ

    def penalty(self, schedule):
        return PEN_W * sum(self._gaps(o) for o in self._occ(schedule).values())

    def publish(self, schedule, level):
        R, S = len(pf.ROOMS), len(pf.SLOTS)
        if level == "none":
            return Trace({}, 0, 0.0)
        if level == "oracle":
            return Trace({}, R * S, board_bits())
        occ = self._occ(schedule)
        if level == "total":
            return Trace({"gaps": sum(self._gaps(o) for o in occ.values())}, 1,
                         math.log2(R * S + 1))
        if level == "per-room-3":
            v = {r: (min(o), max(o), len(o)) if o else (None, None, 0)
                 for r, o in occ.items()}
            return Trace({"fl": v}, 3 * R, 3 * R * math.log2(S + 1))
        if level == "room-bitmap":
            return Trace({"occ": {r: set(o) for r, o in occ.items()}}, R * S,
                         float(R * S))
        if level.startswith("part:"):
            J = int(level.split(":")[1])
            return Trace({"occ": {r: set(occ[r]) for r in pf.ROOMS[:J]}}, J * S,
                         float(J * S))
        raise ValueError(level)

    def update(self, trace, level, cell, old, new):
        if level in ("none", "oracle", "total"):
            return
        r, s = cell
        if (old is None) == (new is None):
            return
        if level == "room-bitmap" or level.startswith("part:"):
            occ = trace.values["occ"].get(r)
            if occ is not None:
                occ.add(s) if old is None else occ.discard(s)
            return
        # per-room-3: kept as well as a writer can, which is not well enough. Removing a
        # room's first booking needs the next one, which three numbers do not carry.
        first, last, n = trace.values["fl"][r]
        if old is None:
            trace.values["fl"][r] = ((s if first is None else min(first, s)),
                                     (s if last is None else max(last, s)), n + 1)
        elif n <= 1:
            trace.values["fl"][r] = (None, None, 0)
        else:
            trace.values["fl"][r] = ((first + 1 if s == first else first),
                                     (last - 1 if s == last else last), n - 1)

    def _violated(self, trace, level):
        v = trace.values
        if level == "total":
            return v["gaps"] > 0
        if level == "per-room-3":
            return any(f is not None and (l - f + 1) - n > 0 for f, l, n in v["fl"].values())
        return any(self._gaps(o) > 0 for o in v["occ"].values())

    def delta(self, trace, level, region, patch, schedule):
        if level == "none":
            return 0.0
        (r, s), new = patch["cell"], patch["new_value"]
        old = region[r]
        if level == "oracle":
            return self.penalty(apply_to(schedule, patch)) - self.penalty(schedule)
        if (old is None) == (new is None):
            return 0.0
        if level == "room-bitmap" or level.startswith("part:"):
            if r not in trace.values["occ"]:      # unnamed room: nothing can be said
                return 0.0
            occ = set(trace.values["occ"][r])
            before = self._gaps(occ)
            occ.add(s) if old is None else occ.discard(s)
            return PEN_W * (self._gaps(occ) - before)
        if level == "per-room-3":
            first, last, n = trace.values["fl"][r]
            if n == 0:
                return 0.0 if old is not None else 0.0
            before = (last - first + 1) - n
            if old is None:
                f2, l2, n2 = min(first, s), max(last, s), n + 1
            elif n == 1:
                return -PEN_W * before
            else:
                f2 = first + 1 if s == first else first
                l2 = last - 1 if s == last else last
                n2 = n - 1
            return PEN_W * (((l2 - f2 + 1) - n2) - before)
        # "total": how many gaps exist board-wide, and nothing about where
        return 0.0


LADDER = {c.key: c for c in (DistinctRooms, PersonRooms, PairConflict, RoomContiguity)}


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
    # --- experiment B: the whole-board constraint ladder ----------------------
    constraint: str = ""         # "" | count | member | pair | assign
    param: int = 0               # K, Q, or the number of conflicting pairs
    level: str = "per-room"      # which published trace the workers get
    refresh: bool = False        # let a global observer republish the trace each tick
    verify: bool = False         # check the maintained trace against a recomputation
    # --- experiment C: notes that fade unless somebody re-asserts them ---------
    decay: float = 0.0           # half-life in ticks for a published note; 0 = off
    forget: float = 0.0          # the control: clear each note with this chance per tick
    # --- experiment D: the repair regime ---------------------------------------
    start_fill: float = 0.0      # fraction of cells holding a random meeting at tick 0
    perturb: int = 0             # bookings displaced from the PLANTED answer at tick 0
    wake: str = "constraint"     # what makes a region eligible: "pressure" | "constraint"
    # --- experiment E: the noise control for the fading result -----------------
    noise: float = 0.0           # per-note, per-tick chance the workers' VIEW of the
                                 # exact trace is wrong. The trace itself stays exact.
    noise_mode: str = "flip"     # "flip": wrong either way; "drop": true notes go missing,
                                 # which is the only error a faded note can make


def make_constraint(rules):
    if not rules.constraint:
        return None
    return LADDER[rules.constraint](rules.param)


@dataclass
class Cost:
    ticks: int = 0
    cells_inspected: int = 0     # the coordinator's bottleneck, made countable
    proposals: int = 0
    writes: int = 0
    undo: int = 0                # writes that cleared or overwrote a booking
    solved_at: int = None
    trace_bits: float = 0.0      # what the medium had to publish, per read
    trace_scalars: int = 0
    trace_reads: int = 0         # entries of trace read, charged as cells
    drift: int = 0               # ticks where the maintained trace was wrong
    checks: int = 0
    stale: int = 0               # notes standing that are no longer true
    wrong: int = 0               # notes wrong either way: standing-but-false or true-but-missing
    note_checks: int = 0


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
#               a worker accepts a move that lowers ITS OWN region's pressure, plus
#               whatever it can work out about the whole-board constraint FROM THE
#               PUBLISHED TRACE ALONE. The boss accepts a move that lowers the total
#               pressure of everything it can see, and evaluates the constraint exactly
#               on that view. At full visibility that is the true global objective,
#               which is the boss's entire structural advantage.
#
# The two sides start from the same ignorance and update it the same way. The boss's
# belief starts as an empty board -- public knowledge -- and is corrected where it pays
# to look and where it writes. The workers' trace starts from the same empty board and
# is corrected only by writes, each writer folding in the one cell it changed. Neither
# side is ever handed a free scan of the board. `--refresh` relaxes exactly that, as a
# control: it lets a global observer republish the trace every tick, and charges the
# board for it, which separates "this trace is too small to be USED" from "this trace is
# too small to be KEPT UP TO DATE".
#
# An earlier version of this file gave the boss a greedy inner loop with no inhibition
# and it solved 10% of boards at full visibility -- it burned into a local minimum while
# the workers, throttled by their cooldowns, kept escaping. That was a bug in the
# comparison, not a finding about hierarchy, and it is exactly the kind of thing this
# rewrite is meant to make impossible.
# ─────────────────────────────────────────────────────────────────────────────

def start_board(seed, fill, perturb=0, planted=None):
    """The board at tick 0. Empty by default; with `fill` > 0 a fraction of cells hold a
    random meeting, so the search must undo things rather than only add them; with
    `perturb` K > 0 the board is the planted answer with K bookings each moved to a random
    empty cell, so what needs repairing is K gaps in otherwise full columns, and how far
    the fix has to reach is set by the column's length rather than by chance.

    Drawn from its own stream, keyed on the seed, so a run with fill 0 consumes exactly the
    random numbers it always did and every earlier row still reproduces. The start board is
    public knowledge on both sides: the coordinator's belief and the published trace are
    both built from it, the same way the empty board was.
    """
    sch = pf.fresh_schedule()
    if perturb > 0:
        rng = random.Random((seed + 1) * 7919 + 1)
        sch = dict(planted)
        filled = sorted(c for c, v in sch.items() if v is not None)
        # each displaced booking goes to its own otherwise-empty room, at a random slot,
        # so the strays never form a gap between themselves and the only violations are
        # the K holes left in the full columns. The fix for a hole at slot s with its
        # stray at s' is one move of distance min(|s - s'|, s, S - 1 - s): the stray back
        # in, or the column's end shifted in. That distance grows with the board.
        used_rooms = {r for (r, _), v in sch.items() if v is not None}
        spare = [r for r in pf.ROOMS if r not in used_rooms]
        rooms = rng.sample(spare, perturb) if len(spare) >= perturb else None
        for i, cell in enumerate(rng.sample(filled, perturb)):
            if rooms:
                dest = (rooms[i], rng.choice(pf.SLOTS))
            else:
                dest = rng.choice(sorted(c for c, v in sch.items() if v is None))
            sch[dest], sch[cell] = sch[cell], None
        return sch
    if fill <= 0:
        return sch
    rng = random.Random((seed + 1) * 7919)
    mids = sorted(pf.MEETINGS)
    for cell in sorted(sch):
        if rng.random() < fill:
            sch[cell] = rng.choice(mids)
    return sch


def run(seed, rules, boss):
    random.seed(seed)
    schedule = start_board(seed, rules.start_fill, rules.perturb,
                           problems.get(rules.problem).planted)
    suppress = {slot: 0 for slot in pf.SLOTS}
    dead = set()                 # regions whose agent has died for good
    boss_alive, boss_reboot = True, 0
    last_seen = {slot: -1 for slot in pf.SLOTS}
    # What the boss thinks the board looks like. Starts correct (an empty board is
    # public knowledge) and goes stale wherever it has not looked recently.
    belief = dict(schedule)
    cost = Cost()
    con = make_constraint(rules)
    level = rules.level
    # The workers' side of the same coin: what the medium currently says about the
    # whole board. Same starting point as the boss's belief, same start board.
    trace = con.publish(schedule, level) if con else None
    wake = rules.wake == "constraint" and con is not None
    # Fading notes. The noticeboard holds a strength per note instead of a fact. Nobody
    # erases anything: workers re-assert what they can see, and the rest decays away.
    fading = bool(con and (rules.decay or rules.forget) and level in con.DECAYABLE
                  and not boss)
    strength = {k: 0.0 for k in con.note_space()} if fading else None
    if fading:
        # the start board is public, so its notes begin asserted
        for slot in pf.SLOTS:
            for k in con.notes(slot, {r: schedule[(r, slot)] for r in pf.ROOMS}):
                strength[k] = 1.0
        # one readable bit per note; a real medium needs a few more per note to represent
        # freshness, which is noted in learnings.md rather than hidden here
        trace.scalars = len(strength)
        trace.bits = float(len(strength))
    if trace:
        cost.trace_bits, cost.trace_scalars = trace.bits, trace.scalars
    region_size = len(pf.ROOMS)
    budget = rules.budget_cells or (region_size * len(pf.SLOTS))
    n_visible = max(1, min(len(pf.SLOTS), budget // region_size))

    def penalty(sch):
        return con.penalty(sch) if con else 0.0

    for now in range(rules.max_ticks):
        cost.ticks = now + 1

        # An agent that is not there cannot re-assert anything, which is the whole reason
        # memory might be worth having. Drawn here, once, so that absence means the same
        # thing for refreshing and for acting. Guarded on `fading` so that runs without a
        # fading noticeboard draw exactly the random numbers they always did, and the
        # outage numbers recorded earlier in this file still reproduce.
        absent = set()
        if fading and rules.outage:
            absent = {s for s in pf.SLOTS if random.random() < rules.outage}

        if fading:
            # 1. everything fades
            if rules.decay:
                f = 0.5 ** (1.0 / rules.decay)
                for k in strength:
                    strength[k] *= f
            if rules.forget:
                # the control: forgetting at a fixed rate instead of on a half-life, so a
                # win for decay has to be a win for the SHAPE of the fade and not merely
                # for the fact that notes go away at all
                for k in strength:
                    if random.random() < rules.forget:
                        strength[k] = 0.0
            # 2. every agent that is present re-asserts what its own region shows. This
            #    is the only way anything gets written, and each agent reads nothing but
            #    the cells it was already reading.
            asserted = 0
            for slot in pf.SLOTS:
                if slot in dead or slot in absent:
                    continue
                region = {r: schedule[(r, slot)] for r in pf.ROOMS}
                for k in con.notes(slot, region):
                    strength[k] = 1.0
                    asserted += 1
            # refreshing is a noticeboard operation, so it is counted in both totals --
            # otherwise the "cells" column, which is cells_inspected minus trace reads,
            # goes DOWN as agents do more work
            cost.trace_reads += asserted
            cost.cells_inspected += asserted
            # how often a note actually has to be cleared. If this is near zero, neither
            # fading nor the control can matter, and the sweep below is measuring nothing.
            live = {k for k in strength if strength[k] >= 0.5}
            true_now = set()
            for slot in pf.SLOTS:
                true_now.update(con.notes(slot, {r: schedule[(r, slot)]
                                                 for r in pf.ROOMS}))
            cost.stale += len(live - true_now)
            cost.wrong += len(live ^ true_now)
            cost.note_checks += 1
            con.materialise(trace, level, strength)

        # The control for the fading result. The trace stays exact and maintained; what
        # the workers READ this tick is a copy with a random fraction of its notes wrong.
        # If this reproduces what fading notes did, the fading did nothing but add noise.
        view = trace
        if con and not boss and rules.noise and not fading:
            present = con.present(trace, level)
            space = con.note_space()
            if rules.noise_mode == "drop":
                seen = {k for k in present if random.random() >= rules.noise}
            else:
                seen = {k for k in space
                        if (k in present) != (random.random() < rules.noise)}
            view = Trace(scalars=trace.scalars, bits=trace.bits)
            con.materialise(view, level, {k: float(k in seen) for k in space})
            true_now = set()
            for slot in pf.SLOTS:
                true_now.update(con.notes(slot, {r: schedule[(r, slot)]
                                                 for r in pf.ROOMS}))
            cost.stale += len(seen - true_now)
            cost.wrong += len(seen ^ true_now)
            cost.note_checks += 1

        if con and not boss and rules.refresh:
            # The control arm: somebody with sight of everything recomputes the trace.
            # Charged at the whole board, because that is what it costs to produce.
            trace = view = con.publish(schedule, level)
            cost.cells_inspected += region_size * len(pf.SLOTS)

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
            # A region whose own cells are fine still has work to do if the constraint
            # is broken. The boss knows that from its belief; a worker from the trace.
            # Without this, neither arm can ever REPAIR a violation, only avoid one --
            # invisible from an empty board, and 0% for both arms from a scrambled one.
            hot = wake and penalty(belief) > 0
            eligible = [s for s in visible
                        if (hot or region_pressure(schedule, s) >= rules.threshold)
                        and suppress[s] <= now]
        else:
            hot = wake and con.violated(view, level, schedule)
            eligible = [s for s in pf.SLOTS
                        if (hot or region_pressure(schedule, s) >= rules.threshold)
                        and suppress[s] <= now and s not in dead]
            # Each worker reads its own region only, and would not benefit from more.
            # This is the line the budget sweep is testing: it does not move.
            visible = eligible
            # own region, plus one adjacent cell per room in each direction when the
            # coupling term is live and actually has to be observed
            per_agent = region_size * min(len(pf.SLOTS),
                                          max(3 if COUPLING > 0 else 1, 2 * REACH + 1))
            cost.cells_inspected += per_agent * len(eligible)
            if trace and trace.scalars:
                # Conservative: every active worker is charged for the WHOLE trace, not
                # just the entries it looks at. That direction of error favours the boss.
                cost.trace_reads += trace.scalars * len(eligible)
                cost.cells_inspected += trace.scalars * len(eligible)

        # Transient outage: an agent that is simply not there this tick.
        if rules.outage:
            if boss:
                if random.random() < rules.outage:
                    continue
            elif fading:
                eligible = [s for s in eligible if s not in absent]
            else:
                eligible = [s for s in eligible if random.random() >= rules.outage]

        if not eligible:
            if objective(schedule) + penalty(schedule) == 0:
                cost.solved_at = now
                break
            continue

        def gain(patch, slot):
            """A worker scores its own region's pressure, plus whatever the published
            trace tells it about the whole-board constraint. The boss scores the REAL
            objective, constraint included, evaluated on its belief about the board.

            Belief is exact for regions it inspected this tick -- including the one it is
            writing to -- and stale elsewhere. That is the honest model of a coordinator
            under partial observability, and it is precisely where it should start losing:
            not by being given a worse objective, but by acting on older information.
            """
            if not boss:
                forked = apply_to(schedule, patch)
                slots = {slot} | {cell[1] for cell, _ in writes_of(patch)}
                g = sum(region_pressure(schedule, s) - region_pressure(forked, s)
                        for s in slots)
                if con:
                    # THE RULE OF THIS EXPERIMENT: the constraint reaches a worker only
                    # through the trace and its own region. Never through the board.
                    region = {r: schedule[(r, slot)] for r in pf.ROOMS}
                    ws = writes_of(patch)
                    if len(ws) == 1:
                        g -= con.delta(view, level, region, patch, schedule)
                    else:
                        # a swap is priced as its two writes in sequence, folding the
                        # first into a private copy of the trace before pricing the
                        # second -- still nothing but the trace and the region
                        t = copy.deepcopy(view)
                        after = dict(schedule)
                        for cell, new in ws:
                            one = {"cell": cell, "new_value": new}
                            reg = {r: after[(r, cell[1])] for r in pf.ROOMS}
                            g -= con.delta(t, level, reg, one, schedule)
                            con.update(t, level, cell, after[cell], new)
                            after[cell] = new
                return g
            after = apply_to(belief, patch)
            return ((objective(belief) + penalty(belief))
                    - (objective(after) + penalty(after)))

        per = max(1, rules.proposals // len(eligible))
        winners = []
        for slot in eligible:
            best = None
            for _ in range(per):
                patch = propose(schedule, slot, visible if boss else
                                ([s for s in pf.SLOTS if abs(s - slot) <= REACH]
                                 if REACH else None))
                cost.proposals += 1
                g = gain(patch, slot)
                if accept(g) and (best is None or g > best[0]):
                    best = (g, patch)
            if best:
                winners.append((slot, best[1]))

        random.shuffle(winners)
        for slot, patch in winners:
            if not accept(gain(patch, slot)):
                continue                      # somebody moved first; re-validated
            touched = {slot}
            for cell, new in writes_of(patch):
                old = schedule[cell]
                schedule[cell] = new
                belief[cell] = new
                touched.add(cell[1])
                if old is not None:
                    cost.undo += 1
                if con and not boss and not fading:
                    # the writer folds its own change into the medium: one cell, no scan
                    con.update(trace, level, cell, old, new)
            if con and not boss and fading:
                # the writer re-asserts what it just put down; what it removed is left
                # to fade, which is the entire point -- it does not have to know
                # whether it removed the last one
                region = {r: schedule[(r, slot)] for r in pf.ROOMS}
                for k in con.notes(slot, region):
                    strength[k] = 1.0
                con.materialise(trace, level, strength)
            cost.writes += 1
            for s in touched:
                suppress[s] = now + rules.inhibition

        if con and not boss and rules.verify and not fading:
            cost.checks += 1
            if canonical(con.publish(schedule, level).values) != canonical(trace.values):
                cost.drift += 1

        # An external referee calls it, on the real board, by the real goal -- so neither
        # arm is scored on its own proxy.
        if objective(schedule) + penalty(schedule) == 0:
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
    checks = sum(c.checks for c, _ in runs)
    nc = sum(c.note_checks for c, _ in runs)
    out = {"stale": (sum(c.stale for c, _ in runs) / nc) if nc else None,
           "wrong": (sum(c.wrong for c, _ in runs) / nc) if nc else None,
           "undo": statistics.median(c.undo for c, _ in runs),
           "arm": arm, "solve": len(solved) / seeds,
           "bits": runs[0][0].trace_bits, "scalars": runs[0][0].trace_scalars,
           "drift": (sum(c.drift for c, _ in runs) / checks) if checks else None}
    if not solved:
        out.update(ticks=None, cells=None, reads=None, proposals=None, writes=None,
                   clean=0.0)
        return out
    clean = sum(1 for c, sch in solved
                if not audit(sch)["duplicates"] and not audit(sch)["missing"])
    out.update(ticks=statistics.median(c.ticks for c, _ in solved),
               cells=statistics.median(c.cells_inspected - c.trace_reads
                                       for c, _ in solved),
               reads=statistics.median(c.trace_reads for c, _ in solved),
               proposals=statistics.median(c.proposals for c, _ in solved),
               writes=statistics.median(c.writes for c, _ in solved),
               clean=clean / len(solved))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Reporting
# ─────────────────────────────────────────────────────────────────────────────

# `cells` is observation of the BOARD -- own region for a worker, its window for the
# boss. `trace` is reads of the published trace, charged separately because every active
# worker is billed for the whole trace whether or not it consults all of it, and that
# convention would otherwise swamp the column it is reported in.
HEAD = (f"{'trace published':22s} {'nums':>5s} {'bits':>7s} {'%board':>7s} {'kept':>5s} "
        f"{'solve':>6s} {'clean':>6s} {'steps':>6s} {'cells':>8s} {'trace':>9s} "
        f"{'props':>7s} {'undo':>5s} {'stale':>6s} {'wrong':>6s}")


def row(label, r, bits_ref):
    frac = f"{r['bits'] / bits_ref * 100:6.1f}%" if r["bits"] else "   0.0%"
    kept = "—" if r["drift"] is None else ("yes" if r["drift"] == 0 else "DRIFT")
    stale = "—" if r["stale"] is None else f"{r['stale']:.2f}"
    wrong = "—" if r.get("wrong") is None else f"{r['wrong']:.2f}"
    if r["ticks"] is None:
        return (f"{label:22s} {r['scalars']:5d} {r['bits']:7.1f} {frac} {kept:>5s} "
                f"{r['solve']*100:5.0f}% {'—':>6s} {'—':>6s} {'—':>8s} {'—':>9s} "
                f"{'—':>7s} {r['undo']:5.0f} {stale:>6s} {wrong:>6s}")
    return (f"{label:22s} {r['scalars']:5d} {r['bits']:7.1f} {frac} {kept:>5s} "
            f"{r['solve']*100:5.0f}% {r['clean']*100:5.0f}% {r['ticks']:6.0f} "
            f"{r['cells']:8.0f} {r['reads']:9.0f} {r['proposals']:7.0f} {r['undo']:5.0f} "
            f"{stale:>6s} {wrong:>6s}")


def sweep_ladder(args, common, bits_ref, board):
    """One rung: every trace size from nothing up to the whole board, plus the boss."""
    con_cls = LADDER[args.constraint]
    probe = con_cls(args.param)
    planted = problems.get(args.problem).planted
    feasible = probe.penalty(planted) == 0 if planted else None
    print(f"rung `{args.constraint}` param={args.param} │ planted solution "
          f"{'satisfies' if feasible else 'VIOLATES'} the constraint")
    if args.refresh:
        print("control: a global observer republishes the trace each tick "
              "(charged at the whole board)")
    print()
    print(HEAD)
    levels = args.levels or list(con_cls.LEVELS)
    for lv in levels:
        rules = Rules(level=lv, verify=True, **common)
        r = compare("stigmergic", rules, args.seeds)
        note = "*" if (lv in con_cls.UNMAINTAINABLE or lv.startswith("part:")) else ""
        print(row(lv + note, r, bits_ref))
    print()
    budgets = args.budgets or [board]
    for b in budgets:
        rules = Rules(budget_cells=b, level="none", **common)
        c = compare("coordinator", rules, args.seeds)
        c["bits"], c["scalars"], c["drift"] = 0.0, 0, None
        pct = b / board * 100
        print(row(f"boss, sees {pct:.0f}%", c, bits_ref))


def main():
    ap = argparse.ArgumentParser(description="no-boss vs boss, same substrate")
    ap.add_argument("--problem", default="scaled", choices=sorted(problems.REGISTRY))
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--proposals", type=int, default=24)
    ap.add_argument("--max-ticks", type=int, default=600)
    ap.add_argument("--coupling", type=float, default=0.0,
                    help="penalty per room reused in adjacent slots; 0 = separable")
    ap.add_argument("--room-budget", type=int, default=0,
                    help="legacy: at most this many DISTINCT rooms board-wide, evaluated "
                         "the OLD way (a whole-board counterfactual oracle). Equivalent "
                         "to --constraint count --param K --level oracle.")
    ap.add_argument("--constraint", default="", choices=[""] + sorted(LADDER),
                    help="which rung of the whole-board constraint ladder to impose")
    ap.add_argument("--param", type=int, default=0,
                    help="K distinct rooms / Q rooms per person / number of pairs")
    ap.add_argument("--level", default="",
                    help="publish just this one trace level instead of sweeping")
    ap.add_argument("--levels", nargs="*", default=None,
                    help="the trace levels to sweep, smallest first")
    ap.add_argument("--refresh", action="store_true",
                    help="control: a global observer republishes the trace every tick")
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
    ap.add_argument("--decay", type=float, default=0.0,
                    help="half-life in steps for a published note. Notes fade unless an "
                         "agent re-asserts them from its own region, so nobody has to "
                         "know when to erase one. 0 = off.")
    ap.add_argument("--forget", type=float, default=0.0,
                    help="control for --decay: clear each note with this chance per step "
                         "instead of fading it on a half-life")
    ap.add_argument("--prior", type=float, default=1.0,
                    help="how hard a worker prices what its trace cannot resolve; 0 "
                         "ignores it, 1 prices it at the prior. Swept, never assumed.")
    ap.add_argument("--last", type=float, default=1.0,
                    help="how strongly a worker removing a booking behind a presence "
                         "note assumes it was the last one: 0 = the note stays true, "
                         "1 = it clears. Only matters when something gets removed.")
    ap.add_argument("--pairs", type=int, default=0,
                    help="how many conflicting meeting pairs the `pair` rung uses")
    ap.add_argument("--decays", type=float, nargs="*", default=None,
                    help="sweep: one row per half-life, at --level, plus the never-forget "
                         "and fixed-rate controls given by --forgets")
    ap.add_argument("--forgets", type=float, nargs="*", default=None,
                    help="sweep: one row per fixed forgetting rate, at --level")
    ap.add_argument("--noises", type=float, nargs="*", default=None,
                    help="control for the fading result: sweep the chance per note per "
                         "step that a worker's view of the EXACT trace is wrong")
    ap.add_argument("--noise-mode", default="flip", choices=["flip", "drop"],
                    help="flip: a note is wrong either way; drop: true notes go missing, "
                         "the only error a faded note can make")
    ap.add_argument("--flat", type=float, default=0.3,
                    help="chance a move that changes the score by exactly zero is "
                         "accepted. 0 = the strict rule 5 every row before 2026-09-10 "
                         "used; pass it to reproduce those rows.")
    ap.add_argument("--dup-weight", type=float, default=3.0,
                    help="what one duplicate placement costs in the coverage score. At 3 "
                         "it is cheaper than the gap (5) that clearing it may open, which "
                         "is the trap on the contiguity rung.")
    ap.add_argument("--reach", type=int, default=0,
                    help="how many slots either side a WORKER's swap partner may come "
                         "from; 0 = its own region only. The worker is charged for the "
                         "regions it can now see.")
    ap.add_argument("--swap", type=float, default=0.0,
                    help="chance a proposal swaps two cells instead of editing one. A "
                         "worker swaps within its own region; the boss swaps any two "
                         "cells it can see. 0 = the single-cell proposer used everywhere "
                         "else.")
    ap.add_argument("--perturb", type=int, default=0,
                    help="start from the planted answer with this many bookings each "
                         "moved to a random empty cell: K gaps in full columns, whose "
                         "repair distance is set by the column length")
    ap.add_argument("--start-fill", type=float, default=0.0,
                    help="fraction of cells holding a random meeting at step 0, so the "
                         "search has to undo work. 0 = the empty board every earlier "
                         "row started from.")
    ap.add_argument("--wake", default="constraint", choices=["pressure", "constraint"],
                    help="what makes a region eligible to act: its own pressure only "
                         "(the old behaviour, which can never repair a whole-board "
                         "violation) or also a violated constraint, read from the trace "
                         "by a worker and from its belief by the boss")
    args = ap.parse_args()

    globals()["COUPLING"] = args.coupling
    globals()["PRIOR"] = args.prior
    globals()["LAST"] = args.last
    globals()["SWAP"] = args.swap
    globals()["FLAT"] = args.flat
    globals()["REACH"] = args.reach
    WEIGHTS["dup"] = args.dup_weight
    problem = problems.get(args.problem)
    pf.load_problem(problem)
    build_pairs(problem, args.pairs or args.param)
    region_size, n_regions = len(problem.rooms), len(problem.slots)
    board = region_size * n_regions
    bits_ref = board_bits()
    if args.room_budget:                       # the old flag, now an explicit ladder rung
        args.constraint, args.param, args.level = "count", args.room_budget, "oracle"
    print(f"{problem.describe()}   region = {region_size} cells, board = {board} cells "
          f"= {bits_ref:.0f} bits")
    print(f"{args.seeds} seeds │ {args.proposals} proposals/tick shared │ coverage signal "
          f"│ same random proposer both arms │ coupling={args.coupling} │ "
          f"start fill={args.start_fill} │ perturb={args.perturb} │ wake on {args.wake} "
          f"│ last={args.last} │ "
          f"swap={args.swap} │ flat={args.flat} │ dup weight={args.dup_weight} │ "
          f"reach={args.reach}\n")

    common = dict(proposals=args.proposals, max_ticks=args.max_ticks,
                  problem=args.problem, constraint=args.constraint, param=args.param,
                  refresh=args.refresh, decay=args.decay, forget=args.forget,
                  outage=args.outage, death=args.death,
                  boss_standby=args.boss_standby, worker_standby=args.worker_standby,
                  start_fill=args.start_fill, wake=args.wake, perturb=args.perturb)

    if args.constraint and not args.level:
        sweep_ladder(args, common, bits_ref, board)
        return

    if args.noises:
        print(HEAD)
        rules = Rules(level=args.level, verify=True, **common)
        print(row("exact, no noise", compare("stigmergic", rules, args.seeds), bits_ref))
        for p in args.noises:
            rules = Rules(level=args.level, verify=True,
                          **dict(common, noise=p, noise_mode=args.noise_mode))
            print(row(f"{args.noise_mode} p={p:g}", compare("stigmergic", rules, args.seeds),
                      bits_ref))
        c = compare("coordinator", Rules(budget_cells=board, level="none", **common),
                    args.seeds)
        c["bits"], c["scalars"], c["drift"] = 0.0, 0, None
        print(row("boss, sees 100%", c, bits_ref))
        return

    if args.decays or args.forgets:
        # the fading sweep: the same trace level, carried as re-asserted notes that fade
        # on a half-life, or are cleared at a fixed rate, or never forgotten (decay=0)
        print(HEAD)
        for h in [0.0] + list(args.decays or []):
            rules = Rules(level=args.level, verify=True, **dict(common, decay=h))
            print(row("never forget" if h == 0 else f"half-life {h:g}",
                      compare("stigmergic", rules, args.seeds), bits_ref))
        for p in args.forgets or []:
            rules = Rules(level=args.level, verify=True, **dict(common, forget=p))
            print(row(f"forget p={p:g}", compare("stigmergic", rules, args.seeds), bits_ref))
        c = compare("coordinator", Rules(budget_cells=board, level="none", **common),
                    args.seeds)
        c["bits"], c["scalars"], c["drift"] = 0.0, 0, None
        print(row("boss, sees 100%", c, bits_ref))
        return

    budgets = args.budgets or sorted({region_size, board // 4 or region_size,
                                      board // 2, board * 3 // 4, board})
    budgets = [b for b in budgets if b >= region_size]
    rules = Rules(level=args.level or "none", verify=True, **common)
    s = compare("stigmergic", rules, args.seeds)
    print(HEAD)
    print(row("no boss (1 region)", s, bits_ref))
    for b in budgets:
        c = compare("coordinator", Rules(budget_cells=b, level="none", **common),
                    args.seeds)
        c["bits"], c["scalars"], c["drift"] = 0.0, 0, None
        print(row(f"boss, sees {b / board * 100:.0f}%", c, bits_ref))


if __name__ == "__main__":
    main()
