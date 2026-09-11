"""
problems.py — problem instances, so scale is a flag instead of an edit.

The seed's 4 meetings / 2 rooms / 4 slots is small enough that "did it work" has an
unambiguous answer, which is why it stays the default. But several findings in
learnings.md are explicitly suspected of being scale-dependent -- most importantly
the separability result, where the coverage signal violates non-negotiable #4 on ~29%
of accepted moves and converges anyway. Four regions is not enough evidence that a
ratchet absorbs globally-harmful moves in general.

Instances are **planted**: the generator first lays down a known conflict-free
schedule, then reads the meetings off it. So a zero-pressure, zero-duplicate solution
provably exists and any failure to find one is the search's fault, not the instance's.
That matters -- on an instance of unknown feasibility, "solve rate 3%" and "this
instance is unsatisfiable" look identical from the outside.

People are drawn from a pool small enough that attendees recur across time blocks,
so the overlap constraint actually binds. Without that the problem degenerates into
pure bin-packing and the coordination question stops being interesting.
"""

import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Problem:
    name: str
    meetings: dict            # meeting_id -> set of attendees
    rooms: list
    slots: list
    planted: dict = field(default=None, compare=False)   # a known-good schedule

    @property
    def cells(self):
        return len(self.rooms) * len(self.slots)

    def ownership(self):
        """meeting_id -> the ONE region allowed to hold it.

        Read off the planted schedule where there is one, so the planted solution stays
        reachable under the constraint. Otherwise dealt round-robin, which is how the
        planted schedules were built in the first place.

        This exists for the `owned` signal, whose entire purpose is to remove the last
        shared term from the coverage design. Under coverage, "how many meetings are
        unplaced *anywhere*" is a global fact that every region counts separately -- the
        confound behind both the region-size table and the board-gate result. Give each
        meeting a home and that term becomes local, and the whole signal becomes a genuine
        sum of independent parts.
        """
        if self.planted:
            return {mid: slot for (room, slot), mid in self.planted.items()
                    if mid is not None}
        return {mid: self.slots[i % len(self.slots)]
                for i, mid in enumerate(sorted(self.meetings))}

    def describe(self):
        return (f"{self.name}: {len(self.meetings)} meetings, {len(self.rooms)} rooms, "
                f"{len(self.slots)} slots ({self.cells} cells)")


TOY = Problem(
    name="toy",
    meetings={
        1: {"alice", "bob"},
        2: {"bob", "carol"},
        3: {"alice", "dave"},
        4: {"carol", "dave"},
    },
    rooms=["R1", "R2"],
    slots=[0, 1, 2, 3],
)


def make_planted(name, n_meetings, n_rooms, n_slots,
                 n_people=12, attendees_per_meeting=2, seed=0):
    """Build a feasible instance by planting a conflict-free schedule first.

    Meetings are dealt round-robin across slots, and every meeting sharing a slot
    draws its attendees from a *disjoint* sample of the people pool -- so the planted
    schedule has zero overlaps and zero duplicates by construction. Agents are not
    told about it and are free to find a different valid schedule; it exists only so
    that feasibility is a fact rather than a hope.
    """
    rng = random.Random(seed)
    rooms = [f"R{i + 1}" for i in range(n_rooms)]
    slots = list(range(n_slots))
    people = [f"p{i:02d}" for i in range(n_people)]

    by_slot = {slot: [] for slot in slots}
    for mid in range(1, n_meetings + 1):
        by_slot[slots[(mid - 1) % n_slots]].append(mid)

    for slot, mids in by_slot.items():
        need = len(mids) * attendees_per_meeting
        if need > n_people:
            raise ValueError(
                f"slot {slot} needs {need} distinct attendees but the pool holds "
                f"{n_people}; raise n_people or n_slots")
        if len(mids) > n_rooms:
            raise ValueError(f"slot {slot} holds {len(mids)} meetings but only "
                             f"{n_rooms} rooms exist")

    meetings, planted = {}, {(room, slot): None for room in rooms for slot in slots}
    for slot, mids in by_slot.items():
        pool = rng.sample(people, len(mids) * attendees_per_meeting)
        for i, mid in enumerate(mids):
            chunk = pool[i * attendees_per_meeting:(i + 1) * attendees_per_meeting]
            meetings[mid] = set(chunk)
            planted[(rooms[i], slot)] = mid

    return Problem(name=name, meetings=meetings, rooms=rooms, slots=slots, planted=planted)


# 20 meetings / 6 rooms / 10 slots -- the scale-up called for in learnings.md.
# 60 cells for 20 meetings, so two thirds of the board is meant to stay empty. That
# ratio is the point: it is exactly what the occupancy signal cannot express.
SCALED = make_planted("scaled", n_meetings=20, n_rooms=6, n_slots=10,
                      n_people=12, attendees_per_meeting=2, seed=1)

# A midpoint, so the separability trend has three points rather than two.
MEDIUM = make_planted("medium", n_meetings=10, n_rooms=4, n_slots=6,
                      n_people=10, attendees_per_meeting=2, seed=1)

# --- the separability control pair -------------------------------------------
# `scaled` vs `toy` varies region count, region size, meeting count, and density all
# at once, so "collateral shrinks with scale" is confounded four ways. These two
# instances are identical in every respect that matters -- 20 meetings, 60 cells,
# a 30-person pool -- and differ ONLY in how the same board is partitioned into
# regions: 4 fat ones or 10 thin ones.
#
# The pool is deliberately generous (30 people, vs 12 elsewhere). At 12, cutting the
# board to 4 slots forces each slot to be a near-perfect matching over the pool, the
# instance becomes nearly unsolvable for a single-cell proposer, and the measurement
# collapses into noise from stalled runs -- two earlier attempts at this control died
# exactly there. Slackening the attendee constraint removes that interference so the
# partition is the only thing left varying.
WIDE = make_planted("wide", n_meetings=20, n_rooms=15, n_slots=4,
                    n_people=30, attendees_per_meeting=2, seed=1)
TALL = make_planted("tall", n_meetings=20, n_rooms=6, n_slots=10,
                    n_people=30, attendees_per_meeting=2, seed=1)

# Prediction test. If region SIZE is what governs collateral -- because a bigger
# region swallows interactions that would otherwise cross a boundary -- then pushing
# region size past wide's 15 should drive collateral below its 7.3%. Same 20
# meetings, same 60 cells, same 30-person pool; regions of 30 cells.
HUGE = make_planted("huge", n_meetings=20, n_rooms=30, n_slots=2,
                    n_people=30, attendees_per_meeting=2, seed=1)

# Not a control -- a documented failure case. 20 meetings into 24 cells (83% of the
# board must be filled, against scaled's 33%) is where the single-cell random
# proposer dies: it needs coordinated swaps it cannot express, and 99.5% of its
# proposals are rejected. Kept because it is the natural argument for a smarter
# proposer, and the obvious first instance to point the llm arm at.
DENSE = make_planted("dense", n_meetings=20, n_rooms=6, n_slots=4,
                     n_people=12, attendees_per_meeting=2, seed=1)

# For the "too big for one head" arm of arena.py. 600 cells: a coordinator given a
# realistic inspection budget can only ever see a slice, so its belief about the rest is
# permanently stale. That is the regime this project's premise actually claims, and it had
# never been built.
BIG = make_planted("big", n_meetings=100, n_rooms=20, n_slots=30,
                   n_people=40, attendees_per_meeting=2, seed=1)

# For the reach experiment in arena.py. Same shape as `scaled` -- two meetings per slot,
# so the planted answer fills two rooms end to end and leaves four empty -- but 20 and 30
# slots long instead of 10. A booking displaced from a full column leaves a gap whose
# distance to the nearest end of the column grows with the column, and that distance is
# how far an agent has to reach to close it in one move.
LONG20 = make_planted("long20", n_meetings=40, n_rooms=6, n_slots=20,
                      n_people=12, attendees_per_meeting=2, seed=1)
LONG30 = make_planted("long30", n_meetings=60, n_rooms=6, n_slots=30,
                      n_people=12, attendees_per_meeting=2, seed=1)

REGISTRY = {p.name: p for p in (TOY, MEDIUM, SCALED, WIDE, TALL, HUGE, DENSE, BIG,
                                LONG20, LONG30)}


def get(name):
    if name not in REGISTRY:
        raise ValueError(f"unknown problem {name!r}; have {sorted(REGISTRY)}")
    return REGISTRY[name]
