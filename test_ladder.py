"""test_ladder.py — the properties the trace-size measurement rests on, as assertions.

Every number in the "ladder of whole-board constraints" section of learnings.md depends
on four things being true. Each of them was checked once by hand and then written down
here, because each is exactly the kind of thing that quietly stops being true.

  1. FEASIBILITY. The planted schedule satisfies every rung, so a perfect answer exists
     and a failure is the search's fault rather than the instance's.
  2. EXACTNESS. A level advertised as the sufficient statistic really does reproduce the
     true penalty change for every single-cell move.
  3. NO PEEKING. A worker's constraint term is a function of the published trace and its
     own region ONLY. If a level can tell that the board was replaced with noise, it is
     reading the board, and the measured trace size is a fiction.
  4. LOCAL MAINTENANCE. Each maintainable trace can be kept current by writers folding in
     the one cell they changed -- no global scan anywhere. A trace only a global observer
     could produce is a coordinator in disguise, whatever its size.

No network needed.
"""

import random
import unittest

import arena
import pressure_field as pf
import problems


def rung(key, param, problem="scaled"):
    p = problems.get(problem)
    pf.load_problem(p)
    arena.build_pairs(p, param or 60)
    return arena.LADDER[key](param), p


def random_board(rng, fill=0.45):
    sch = pf.fresh_schedule()
    for cell in sch:
        if rng.random() < fill:
            sch[cell] = rng.choice(list(pf.MEETINGS))
    return sch


def random_patch(rng, slot):
    return {"cell": (rng.choice(pf.ROOMS), slot),
            "new_value": rng.choice([None] + list(pf.MEETINGS))}


RUNGS = [("count", 3), ("member", 3), ("pair", 60), ("assign", 0)]

# the level each rung's headline number is claimed at, and the level that is claimed to
# be the exact sufficient statistic
EXACT = {"count": "per-room", "member": "person-room",
         "pair": "meeting-room", "assign": "room-bitmap"}
SMALLEST = {"count": "used-set", "member": "person-room-bits",
            "pair": "meeting-room-slot", "assign": "per-room-3"}


class Feasibility(unittest.TestCase):
    """Rule from problems.py: build from a known-good answer, so failure is the search's."""

    def test_planted_satisfies_every_rung(self):
        for key, param in RUNGS:
            con, p = rung(key, param)
            self.assertEqual(con.penalty(p.planted), 0.0,
                             f"{key}: the planted schedule violates the constraint, so "
                             f"the instance may be unsolvable and any result is void")

    def test_planted_satisfies_every_rung_on_the_big_board(self):
        for key, param in [("count", 5), ("pair", 200), ("assign", 0)]:
            con, p = rung(key, param, "big")
            self.assertEqual(con.penalty(p.planted), 0.0, key)

    def test_every_rung_actually_binds(self):
        """A rung nobody can violate measures nothing. Each must be reachable-and-broken
        by ordinary random boards, or the ladder is decorative."""
        rng = random.Random(1)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            broken = sum(1 for _ in range(200) if con.penalty(random_board(rng)) > 0)
            self.assertGreater(broken, 100,
                               f"{key}: random boards almost never violate it")


class Exactness(unittest.TestCase):
    """A level called the sufficient statistic must actually be sufficient."""

    def test_exact_levels_reproduce_the_true_penalty_change(self):
        rng = random.Random(2)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in (EXACT[key], "oracle"):
                for _ in range(400):
                    sch = random_board(rng)
                    slot = rng.choice(pf.SLOTS)
                    patch = random_patch(rng, slot)
                    truth = con.penalty(arena.apply_to(sch, patch)) - con.penalty(sch)
                    region = {r: sch[(r, slot)] for r in pf.ROOMS}
                    got = con.delta(con.publish(sch, lv), lv, region, patch, sch)
                    self.assertAlmostEqual(got, truth, places=9,
                                           msg=f"{key}/{lv} is not exact")

    def test_the_smallest_working_level_is_not_exact(self):
        """The headline is that a LOSSY trace is enough. If these ever became exact the
        result would be much less interesting, and the claim would need rewording."""
        rng = random.Random(3)
        for key, param in RUNGS:
            if key == "count":
                continue          # used-set is exact on the moves the search makes
            con, _ = rung(key, param)
            lv = SMALLEST[key]
            wrong = 0
            for _ in range(400):
                sch = random_board(rng)
                slot = rng.choice(pf.SLOTS)
                patch = random_patch(rng, slot)
                truth = con.penalty(arena.apply_to(sch, patch)) - con.penalty(sch)
                region = {r: sch[(r, slot)] for r in pf.ROOMS}
                got = con.delta(con.publish(sch, lv), lv, region, patch, sch)
                wrong += abs(got - truth) > 1e-9
            self.assertGreater(wrong, 0, f"{key}/{lv} turned out to be exact after all")


class NoPeeking(unittest.TestCase):
    """The whole measurement is void if a trace level secretly reads the board."""

    def test_non_oracle_levels_cannot_tell_the_board_was_replaced_with_noise(self):
        rng = random.Random(4)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in con.LEVELS:
                if lv in ("none", "oracle"):
                    continue
                for _ in range(150):
                    sch = random_board(rng)
                    slot = rng.choice(pf.SLOTS)
                    patch = random_patch(rng, slot)
                    region = {r: sch[(r, slot)] for r in pf.ROOMS}
                    trace = con.publish(sch, lv)
                    real = con.delta(trace, lv, region, patch, sch)
                    noise = con.delta(trace, lv, region, patch, random_board(rng))
                    self.assertEqual(real, noise,
                                     f"{key}/{lv} reads the board behind the trace")

    def test_the_no_peeking_check_has_power(self):
        """Positive control: `oracle` DOES read the board, so the check above must be
        able to detect that. Without this the test could pass by being inert."""
        rng = random.Random(5)
        con, _ = rung("pair", 60)
        differed = 0
        for _ in range(150):
            sch = random_board(rng)
            slot = rng.choice(pf.SLOTS)
            patch = random_patch(rng, slot)
            region = {r: sch[(r, slot)] for r in pf.ROOMS}
            trace = con.publish(sch, "oracle")
            a = con.delta(trace, "oracle", region, patch, sch)
            b = con.delta(trace, "oracle", region, patch, random_board(rng))
            differed += a != b
        self.assertGreater(differed, 0, "the tamper check cannot detect board reads")


class LocalMaintenance(unittest.TestCase):
    """A trace has to be keepable by the writers, one changed cell at a time."""

    def test_maintained_trace_matches_a_recomputation(self):
        rng = random.Random(6)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in con.LEVELS:
                if lv in ("none", "oracle") or lv in con.UNMAINTAINABLE:
                    continue
                sch = pf.fresh_schedule()
                trace = con.publish(pf.fresh_schedule(), lv)
                for _ in range(300):
                    cell = (rng.choice(pf.ROOMS), rng.choice(pf.SLOTS))
                    old = sch[cell]
                    new = rng.choice([None] + list(pf.MEETINGS))
                    sch[cell] = new
                    con.update(trace, lv, cell, old, new)
                self.assertEqual(arena.canonical(trace.values),
                                 arena.canonical(con.publish(sch, lv).values),
                                 f"{key}/{lv} drifted from a recomputation")

    def test_levels_declared_unmaintainable_really_do_drift(self):
        """The declaration has to be earned. If a level marked unmaintainable never
        drifted under arbitrary writes, the mark would be scaring readers off a trace
        that is actually fine."""
        rng = random.Random(7)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in con.UNMAINTAINABLE:
                if lv == "total":
                    continue           # trivially unmaintainable: nothing to update
                sch = pf.fresh_schedule()
                trace = con.publish(pf.fresh_schedule(), lv)
                # fill the board, then empty it again. Emptying is where every one of
                # these traces loses: a writer cannot tell whether the booking it just
                # removed was the last one, so it can never clear what it once set.
                # Drift is checked all the way along, because an all-empty end state
                # makes several of these traces agree again by coincidence.
                drifted = False
                for phase in (list(pf.MEETINGS), [None]):
                    for _ in range(300):
                        cell = (rng.choice(pf.ROOMS), rng.choice(pf.SLOTS))
                        old = sch[cell]
                        new = rng.choice(phase)
                        sch[cell] = new
                        con.update(trace, lv, cell, old, new)
                        drifted |= (arena.canonical(trace.values)
                                    != arena.canonical(con.publish(sch, lv).values))
                self.assertTrue(drifted,
                                f"{key}/{lv} is marked unmaintainable but never drifts")

    def test_canonical_compares_by_value_not_by_repr(self):
        """The bug this replaced: a set that had been added to and discarded from was
        reported as different from an identical set built fresh, which showed up as a
        drift that was not there."""
        a = set(range(30))
        for i in range(0, 30, 2):
            a.discard(i)
        self.assertEqual(arena.canonical({"occ": {"R1": a}}),
                         arena.canonical({"occ": {"R1": set(range(1, 30, 2))}}))


class TraceSize(unittest.TestCase):
    """Sizes are the measurement, so they get pinned down rather than left to drift."""

    def test_count_trace_is_independent_of_the_number_of_slots(self):
        """The headline scaling claim: the count rung needs one bit per ROOM, however
        many slots the board has."""
        sizes = {}
        for name in ("scaled", "big"):
            con, p = rung("count", 3, name)
            sizes[name] = con.publish(pf.fresh_schedule(), "used-set").bits
            self.assertEqual(sizes[name], len(p.rooms))
        self.assertEqual(sizes["scaled"], 6)
        self.assertEqual(sizes["big"], 20)

    def test_oracle_is_sized_at_the_whole_board(self):
        """`oracle` is the old behaviour kept for reproducibility. It must never again be
        billed as one number."""
        for key, param in RUNGS:
            con, _ = rung(key, param)
            self.assertEqual(con.publish(pf.fresh_schedule(), "oracle").bits,
                             arena.board_bits(), key)


class Waking(unittest.TestCase):
    """Whether a region may act on a broken constraint comes from `violated()`, which reads
    the trace. If that predicate lies, the repair regime measures nothing."""

    def test_exact_levels_agree_with_the_truth(self):
        rng = random.Random(8)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in (EXACT[key], "oracle"):
                for _ in range(200):
                    sch = random_board(rng, fill=rng.choice([0.1, 0.3, 0.5]))
                    self.assertEqual(con.violated(con.publish(sch, lv), lv, sch),
                                     con.penalty(sch) > 0, f"{key}/{lv}")

    def test_every_level_answers_without_crashing_and_none_sees_the_board(self):
        rng = random.Random(9)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in list(con.LEVELS) + ["part:1"]:
                if lv == "oracle":
                    continue
                for _ in range(50):
                    sch = random_board(rng)
                    trace = con.publish(sch, lv)
                    a = con.violated(trace, lv, sch)
                    b = con.violated(trace, lv, random_board(rng))
                    self.assertIs(type(a), bool, f"{key}/{lv}")
                    self.assertEqual(a, b, f"{key}/{lv} reads the board")

    def test_lossy_levels_never_claim_a_violation_that_is_not_there(self):
        """A lossy trace may miss a violation. It must not invent one, or every region
        wakes up forever and the proposal budget is spent on nothing."""
        rng = random.Random(10)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            for lv in con.LEVELS:
                if lv in ("none", "oracle", "total"):
                    continue
                for _ in range(200):
                    sch = random_board(rng, fill=rng.choice([0.1, 0.3]))
                    if con.penalty(sch) == 0:
                        self.assertFalse(con.violated(con.publish(sch, lv), lv, sch),
                                         f"{key}/{lv} invents a violation")


class StartBoard(unittest.TestCase):
    """The scrambled start must not disturb the random stream every earlier row used."""

    def test_fill_zero_is_the_empty_board(self):
        rung("count", 3)
        self.assertEqual(arena.start_board(5, 0.0), pf.fresh_schedule())

    def test_scramble_is_a_pure_function_of_the_seed(self):
        rung("count", 3)
        random.seed(1)
        a = arena.start_board(5, 0.35)
        random.seed(2)
        b = arena.start_board(5, 0.35)
        self.assertEqual(a, b)
        self.assertNotEqual(a, arena.start_board(6, 0.35))
        self.assertGreater(sum(1 for v in a.values() if v is not None), 0)

    def test_scramble_leaves_the_global_stream_alone(self):
        rung("count", 3)
        random.seed(3)
        before = random.random()
        random.seed(3)
        arena.start_board(5, 0.35)
        self.assertEqual(random.random(), before)

    def test_empty_start_runs_reproduce_with_the_new_eligibility(self):
        """From an empty board a violation never gets in, so waking on the constraint
        must change nothing -- the historical rows depend on it."""
        rung("count", 3)
        for wake in ("pressure", "constraint"):
            rules = arena.Rules(constraint="count", param=3, level="per-room", wake=wake,
                                max_ticks=200)
            got = [arena.run(s, rules, False)[0].solved_at for s in range(5)]
            if wake == "pressure":
                ref = got
            else:
                self.assertEqual(got, ref)

    def test_scrambled_start_actually_needs_undoing(self):
        """The whole reason for the flag: from a scrambled board the search removes
        things. If this is ever zero the repair regime has silently stopped being one."""
        rung("count", 3)
        rules = arena.Rules(start_fill=0.35, max_ticks=200)
        undo = sum(arena.run(s, rules, False)[0].undo for s in range(5))
        self.assertGreater(undo, 0)


class LastBookingGuess(unittest.TestCase):
    """A presence note cannot say whether the booking being removed is the last one behind
    it. `arena.LAST` is that guess, made explicit. It must be the ONLY thing deciding how
    a removal is priced at a presence level, and it must not touch an exact level."""

    def _removal_deltas(self, key, param, lv, last):
        rng = random.Random(11)
        con, _ = rung(key, param)
        old_last, arena.LAST = arena.LAST, last
        try:
            out = []
            for _ in range(300):
                sch = random_board(rng)
                slot = rng.choice(pf.SLOTS)
                filled = [r for r in pf.ROOMS if sch[(r, slot)] is not None]
                if not filled:
                    continue
                patch = {"cell": (rng.choice(filled), slot), "new_value": None}
                region = {r: sch[(r, slot)] for r in pf.ROOMS}
                out.append(con.delta(con.publish(sch, lv), lv, region, patch, sch))
            return out
        finally:
            arena.LAST = old_last

    def test_pessimistic_never_credits_a_removal_and_optimistic_sometimes_does(self):
        for key, param in RUNGS:
            if key == "assign":
                continue              # its bitmap is exact: the cell IS the note
            lv = SMALLEST[key]
            self.assertTrue(all(d >= 0 for d in self._removal_deltas(key, param, lv, 0.0)),
                            f"{key}/{lv}: with LAST=0 a removal was credited")
            self.assertTrue(any(d < 0 for d in self._removal_deltas(key, param, lv, 1.0)),
                            f"{key}/{lv}: with LAST=1 no removal is ever credited")

    def test_exact_levels_ignore_the_guess(self):
        for key, param in RUNGS:
            lv = EXACT[key]
            self.assertEqual(self._removal_deltas(key, param, lv, 0.0),
                             self._removal_deltas(key, param, lv, 1.0), f"{key}/{lv}")

    def test_materialised_notes_are_marked_as_presence(self):
        """A counter level's delta fed 0/1 notes must know they are not counts."""
        for key, param in RUNGS:
            con, _ = rung(key, param)
            lv = con.DECAYABLE[0]
            trace = con.publish(pf.fresh_schedule(), lv)
            self.assertFalse(trace.presence)
            con.materialise(trace, lv, {k: 1.0 for k in con.note_space()})
            self.assertTrue(trace.presence, f"{key}/{lv}")


class NoiseControl(unittest.TestCase):
    """The noise control corrupts a worker's view note by note. That only measures what it
    claims if reading notes out of a trace and writing them back is lossless."""

    def test_present_is_the_inverse_of_materialise(self):
        rng = random.Random(12)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            lv = con.DECAYABLE[0]
            for _ in range(50):
                sch = random_board(rng)
                trace = con.publish(sch, lv)
                notes = con.present(trace, lv)
                rebuilt = arena.Trace()
                con.materialise(rebuilt, lv, {k: float(k in notes) for k in con.note_space()})
                self.assertEqual(con.present(rebuilt, lv), notes, f"{key}/{lv}")
                self.assertEqual(notes, set().union(*(
                    con.notes(s, {r: sch[(r, s)] for r in pf.ROOMS}) for s in pf.SLOTS)),
                    f"{key}/{lv}: the trace's notes are not the board's notes")

    def test_noise_zero_reproduces_the_exact_run_and_noise_corrupts(self):
        rung("assign", 0)
        base = arena.Rules(constraint="assign", level="room-bitmap", start_fill=0.35,
                           max_ticks=60)
        a = [arena.run(s, base, False)[0].solved_at for s in range(4)]
        b = [arena.run(s, arena.Rules(**dict(vars(base), noise=0.0)), False)[0].solved_at
             for s in range(4)]
        self.assertEqual(a, b)
        c = arena.run(0, arena.Rules(**dict(vars(base), noise=0.2)), False)[0]
        self.assertGreater(c.wrong, 0)
        self.assertEqual(c.drift, 0, "noise must never touch the maintained trace itself")


class Swaps(unittest.TestCase):
    """A swap is priced as two writes in sequence against a private copy of the trace.
    At an exact level that must equal the true penalty change of the swap."""

    def _swap_delta(self, con, lv, sch, a, b):
        import copy
        region = {r: sch[(r, a[1])] for r in pf.ROOMS}
        t = copy.deepcopy(con.publish(sch, lv))
        d = 0.0
        for cell, new in [(a, sch[b]), (b, sch[a])]:
            d += con.delta(t, lv, region, {"cell": cell, "new_value": new}, sch)
            con.update(t, lv, cell, region[cell[0]], new)
            region[cell[0]] = new
        return d

    def test_sequential_pricing_is_exact_at_exact_levels(self):
        rng = random.Random(13)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            lv = EXACT[key]
            for _ in range(300):
                sch = random_board(rng)
                slot = rng.choice(pf.SLOTS)
                r1, r2 = rng.sample(pf.ROOMS, 2)
                a, b = (r1, slot), (r2, slot)
                truth = con.penalty(arena.apply_to(sch, {"writes": [(a, sch[b]), (b, sch[a])]})) \
                        - con.penalty(sch)
                self.assertAlmostEqual(self._swap_delta(con, lv, sch, a, b), truth, places=9,
                                       msg=f"{key}/{lv}")

    def test_swap_zero_leaves_the_random_stream_alone(self):
        rung("count", 3)
        old = arena.SWAP
        try:
            arena.SWAP = 0.0
            random.seed(4); a = [arena.propose(pf.fresh_schedule(), 0) for _ in range(20)]
            random.seed(4); b = [arena.propose(pf.fresh_schedule(), 0) for _ in range(20)]
            self.assertEqual(a, b)
            self.assertTrue(all("cell" in p for p in a))
            arena.SWAP = 1.0
            sch = pf.fresh_schedule(); sch[("R1", 0)] = 1
            p = arena.propose(sch, 0, [0, 3])
            self.assertIn("writes", p)
            (c1, v1), (c2, v2) = p["writes"]
            self.assertNotEqual(c1, c2)
            self.assertEqual(arena.apply_to(sch, p)[c1], sch[c2])
            self.assertEqual(arena.apply_to(sch, p)[c2], sch[c1])
        finally:
            arena.SWAP = old


class FlatMoves(unittest.TestCase):
    """`accept` is rule 5. With FLAT at 0 it must be exactly `g > 0` and draw nothing."""

    def test_strict_by_default_and_draws_nothing(self):
        old = arena.FLAT
        try:
            arena.FLAT = 0.0
            random.seed(5); before = random.random(); random.seed(5)
            self.assertFalse(arena.accept(0.0))
            self.assertFalse(arena.accept(-1.0))
            self.assertTrue(arena.accept(1e-9))
            self.assertEqual(random.random(), before)
            arena.FLAT = 1.0
            self.assertTrue(arena.accept(0.0))
            self.assertFalse(arena.accept(-1e-9))
        finally:
            arena.FLAT = old


class Reach(unittest.TestCase):
    """A reaching worker's swap is priced with each write's old value taken from that
    write's own slot. Getting that wrong would silently misprice every cross-slot move."""

    def test_cross_slot_swap_is_priced_exactly_at_exact_levels(self):
        import copy
        rng = random.Random(14)
        for key, param in RUNGS:
            con, _ = rung(key, param)
            lv = EXACT[key]
            for _ in range(300):
                sch = random_board(rng)
                s1 = rng.choice(pf.SLOTS[:-1]); s2 = s1 + 1
                a, b = (rng.choice(pf.ROOMS), s1), (rng.choice(pf.ROOMS), s2)
                patch = {"writes": [(a, sch[b]), (b, sch[a])]}
                truth = con.penalty(arena.apply_to(sch, patch)) - con.penalty(sch)
                t = copy.deepcopy(con.publish(sch, lv)); after = dict(sch); d = 0.0
                for cell, new in patch["writes"]:
                    reg = {r: after[(r, cell[1])] for r in pf.ROOMS}
                    d += con.delta(t, lv, reg, {"cell": cell, "new_value": new}, sch)
                    con.update(t, lv, cell, after[cell], new)
                    after[cell] = new
                self.assertAlmostEqual(d, truth, places=9, msg=f"{key}/{lv}")

    def test_reach_zero_is_the_region_only_swap(self):
        rung("count", 3)
        old = (arena.SWAP, arena.REACH)
        try:
            arena.SWAP, arena.REACH = 1.0, 0
            sch = pf.fresh_schedule()
            for _ in range(50):
                (c1, _), (c2, _) = arena.propose(sch, 4)["writes"]
                self.assertEqual(c1[1], 4); self.assertEqual(c2[1], 4)
            arena.REACH = 1
            partners = {arena.propose(sch, 4, [3, 4, 5])["writes"][1][0][1] for _ in range(200)}
            self.assertEqual(partners, {3, 4, 5})
        finally:
            arena.SWAP, arena.REACH = old


class Perturbed(unittest.TestCase):
    """`--perturb K` must produce exactly K holes in the planted columns, each stray in a
    room of its own, nothing missing and nothing duplicated -- so the only thing to repair
    is contiguity, and how far the repair reaches is a property of the board length."""

    def test_k_holes_and_nothing_else(self):
        for name in ("scaled", "long20", "long30"):
            p = problems.get(name); pf.load_problem(p)
            for seed in range(20):
                sch = arena.start_board(seed, 0, 3, p.planted)
                self.assertEqual(sorted(v for v in sch.values() if v), 
                                 sorted(v for v in p.planted.values() if v), name)
                holes = [c for c, v in p.planted.items() if v and sch[c] is None]
                strays = [c for c, v in sch.items() if v and p.planted[c] is None]
                self.assertEqual(len(holes), 3, name)
                self.assertEqual(len(strays), 3, name)
                self.assertEqual(len({r for r, _ in strays}), 3, f"{name}: strays share a room")
                self.assertEqual(arena.audit(sch), {"duplicates": 0, "missing": []}, name)
                con = arena.LADDER["assign"](0)
                self.assertGreater(con.penalty(sch), 0, f"{name}: no contiguity violation")

    def test_perturbed_start_is_a_pure_function_of_the_seed(self):
        p = problems.get("long20"); pf.load_problem(p)
        random.seed(1); a = arena.start_board(3, 0, 3, p.planted)
        random.seed(2); b = arena.start_board(3, 0, 3, p.planted)
        self.assertEqual(a, b)
        self.assertNotEqual(a, arena.start_board(4, 0, 3, p.planted))


if __name__ == "__main__":
    unittest.main()
