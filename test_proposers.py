"""
test_proposers.py — offline tests for the proposer layer.

No API key and no network. The LLM path is exercised against a fake client, so the
plumbing (prompt rendering, structured-output parsing, shape-checking, caching,
refusal and error handling, call budget) is verified before a single real token is
spent. Run with:  python3 -m unittest -v test_proposers

The interesting test is test_locality_is_structural: it asserts the architectural
property directly rather than trusting a sentence in the prompt.
"""

import os
import random
import shutil
import statistics
import tempfile
import unittest

import castes
import harness as hs
import pressure_field as pf
import problems
import proposers


def board(**placements):
    """A schedule with the given (room, slot) -> meeting placements, rest empty."""
    schedule = pf.fresh_schedule()
    for key, mid in placements.items():
        room, slot = key.split("_")
        schedule[(room, int(slot))] = mid
    return schedule


def signals_for(schedule, slot, cfg):
    return hs.measure_signals(schedule, slot, cfg)


class FakeResponse:
    def __init__(self, text, stop_reason="end_turn"):
        self.stop_reason = stop_reason
        self.content = [type("Block", (), {"type": "text", "text": text})()]


class FakeMessages:
    def __init__(self, script):
        self._script = list(script)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._script[min(len(self.calls) - 1, len(self._script) - 1)]
        if isinstance(item, Exception):
            raise item
        return item


class TypedCaps:
    """Mimics the SDK's ModelCapabilities: a pydantic-style object, NOT a dict.

    This is the shape that actually ships. An earlier probe walked it with .get()
    and raised on every lookup, which the fallback then reported as "supports
    nothing" -- correct-looking for older models, a silent downgrade for current
    ones. Hence a test.
    """

    def __init__(self, data):
        self._data = data

    def model_dump(self):
        return self._data


class FakeModels:
    """Stands in for the Models API capability probe."""

    def __init__(self, caps, typed=False):
        self._caps = caps
        self._typed = typed

    def retrieve(self, model):
        if self._caps is None:
            raise RuntimeError("models endpoint unavailable")
        caps = TypedCaps(self._caps) if self._typed else self._caps
        return type("Model", (), {"capabilities": caps})()


MODERN = {"thinking": {"types": {"adaptive": {"supported": True}}},
          "effort": {"low": {"supported": True}}}
LEGACY = {"thinking": {"types": {"adaptive": {"supported": False}}},
          "effort": {"low": {"supported": False}}}


class FakeClient:
    def __init__(self, script, caps=MODERN, typed_caps=False):
        self.messages = FakeMessages(script)
        self.models = FakeModels(caps, typed=typed_caps)


OK = '{"patches": [{"room": "R1", "meeting": 2, "why": "fills the gap"}]}'


class TestLocality(unittest.TestCase):
    """The claim under test: a proposer physically cannot see another region."""

    def test_locality_is_structural(self):
        cfg = hs.Config(signal="occupancy")
        # Two boards identical inside slot 0, different everywhere else.
        a = board(R1_0=1)
        b = board(R1_0=1, R1_2=3, R2_3=4)

        prompt_a = proposers.render_prompt(
            proposers.build_region_view(a, 0, signals_for(a, 0, cfg), cfg.weights), 4)
        prompt_b = proposers.render_prompt(
            proposers.build_region_view(b, 0, signals_for(b, 0, cfg), cfg.weights), 4)

        # Under the separable signal the region's view is byte-identical: nothing
        # about slots 2 and 3 reaches the agent, by construction rather than by
        # instruction. This is CLAUDE.md non-negotiable #4, as a test.
        self.assertEqual(prompt_a, prompt_b)
        self.assertNotIn("TIME BLOCK 2", prompt_a)

    def test_coverage_signal_leaks_bounded_global_state(self):
        """The documented cost of the Goodhart fix, pinned as a test.

        Coverage's duplicate/unplaced terms are cross-region, so the same local cells
        can now render differently depending on the rest of the board. The raw cells
        of other slots still never appear -- only their effect on this region's own
        signal readings. That is the bounded coupling harness.py's separability probe
        measures (28.8% of accepted moves raise a neighbour). If this test ever starts
        passing as 'identical', coverage silently stopped seeing duplicates.
        """
        cfg = hs.Config(signal="coverage")
        a = board(R1_0=1)
        b = board(R1_0=1, R1_2=1)          # meeting 1 now placed twice, elsewhere

        prompt_a = proposers.render_prompt(
            proposers.build_region_view(a, 0, signals_for(a, 0, cfg), cfg.weights), 4)
        prompt_b = proposers.render_prompt(
            proposers.build_region_view(b, 0, signals_for(b, 0, cfg), cfg.weights), 4)

        self.assertNotEqual(prompt_a, prompt_b)
        self.assertNotIn("TIME BLOCK 2", prompt_b)   # still no raw view of other slots


class TestPatchValidation(unittest.TestCase):
    def test_accepts_a_placement_and_a_clear(self):
        self.assertEqual(
            proposers._to_patch({"room": "R1", "meeting": 3}, 2),
            {"cell": ("R1", 2), "new_value": 3})
        self.assertEqual(
            proposers._to_patch({"room": "R2", "meeting": proposers.CLEAR}, 0),
            {"cell": ("R2", 0), "new_value": None})

    def test_rejects_anything_outside_the_legal_move_set(self):
        for bad in [
            {"room": "R9", "meeting": 1},        # room that does not exist
            {"room": "R1", "meeting": 99},       # meeting that does not exist
            {"room": "R1"},                      # missing field
            {"meeting": 1},
            "not even a dict",
            None,
        ]:
            self.assertIsNone(proposers._to_patch(bad, 0), bad)


class TestLLMProposer(unittest.TestCase):
    def setUp(self):
        self.cfg = hs.Config(signal="coverage")
        self.schedule = pf.fresh_schedule()
        self.signals = signals_for(self.schedule, 0, self.cfg)

    def _propose(self, proposer, slot=0, k=2, schedule=None):
        schedule = self.schedule if schedule is None else schedule
        return proposer.propose(schedule, slot, k,
                                signals_for(schedule, slot, self.cfg), self.cfg.weights)

    def test_parses_structured_output_into_patches(self):
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)]))
        patches = self._propose(p)
        self.assertEqual(patches, [{"cell": ("R1", 0), "new_value": 2}])
        self.assertEqual(p.stats["calls"], 1)

    def test_repeat_visits_draw_down_a_pool_rather_than_replaying_one_answer(self):
        """Serving one frozen answer per region state starves exploration: rejected
        candidates get re-proposed forever and the region cannot escape. A revisit
        must consume unserved candidates, never re-serve the same ones."""
        batch = ('{"patches": [' + ", ".join(
            f'{{"room": "R1", "meeting": {m}, "why": "x"}}' for m in (1, 2, 3, 4)) + ']}')
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(batch)]))
        first = self._propose(p, k=2)
        second = self._propose(p, k=2)
        self.assertEqual(p.stats["calls"], 1)       # one call served both visits
        self.assertEqual(p.stats["pool_hits"], 1)
        self.assertNotEqual(first, second)          # and they are DIFFERENT candidates

    def test_exhausted_pool_triggers_a_fresh_call(self):
        batch = '{"patches": [{"room": "R1", "meeting": 1, "why": "x"}]}'
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(batch)]))
        self._propose(p, k=1)
        self._propose(p, k=1)
        self.assertEqual(p.stats["calls"], 2)

    def test_different_region_is_a_separate_call(self):
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)]))
        self._propose(p, slot=0)
        self._propose(p, slot=1)
        self.assertEqual(p.stats["calls"], 2)

    def test_refusal_yields_no_patches_and_is_counted(self):
        p = proposers.LLMProposer(
            client=FakeClient([FakeResponse("", stop_reason="refusal")]))
        self.assertEqual(self._propose(p), [])
        self.assertEqual(p.stats["refusals"], 1)

    def test_transport_error_yields_no_patches_and_is_counted(self):
        p = proposers.LLMProposer(client=FakeClient([RuntimeError("connection reset")]))
        self.assertEqual(self._propose(p), [])
        self.assertEqual(p.stats["errors"], 1)

    def test_unparseable_output_is_counted_not_raised(self):
        p = proposers.LLMProposer(client=FakeClient([FakeResponse("sorry, no JSON here")]))
        self.assertEqual(self._propose(p), [])
        self.assertEqual(p.stats["errors"], 1)

    def test_malformed_patches_are_dropped_individually(self):
        mixed = ('{"patches": [{"room": "R1", "meeting": 2, "why": "ok"},'
                 ' {"room": "NOPE", "meeting": 2, "why": "bad room"}]}')
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(mixed)]))
        patches = self._propose(p, k=4)
        self.assertEqual(len(patches), 1)
        self.assertEqual(p.stats["rejected"], 1)

    def test_request_shape_follows_probed_capabilities(self):
        """Swapping models must stay a one-flag change: parameters that 400 on older
        models (adaptive thinking, effort) are only sent when the model supports them."""
        modern = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)], caps=MODERN))
        self._propose(modern)
        sent = modern._client.messages.calls[0]
        self.assertEqual(sent["thinking"], {"type": "adaptive"})
        self.assertEqual(sent["output_config"]["effort"], "low")

        legacy = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)], caps=LEGACY))
        self._propose(legacy)
        sent = legacy._client.messages.calls[0]
        self.assertNotIn("thinking", sent)
        self.assertNotIn("effort", sent["output_config"])
        # structured outputs are supported on both, so this must survive either way
        self.assertIn("format", sent["output_config"])

    def test_probe_reads_the_sdk_typed_capabilities_object(self):
        """The real SDK returns ModelCapabilities, not a dict. Walking it with .get()
        raised, and the fallback made that look like 'model supports nothing'."""
        p = proposers.LLMProposer(
            client=FakeClient([FakeResponse(OK)], caps=MODERN, typed_caps=True))
        self._propose(p)
        sent = p._client.messages.calls[0]
        self.assertEqual(sent["thinking"], {"type": "adaptive"})
        self.assertEqual(sent["output_config"]["effort"], "low")

    def test_capability_probe_failure_falls_back_to_minimal_shape(self):
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)], caps=None))
        self._propose(p)
        sent = p._client.messages.calls[0]
        self.assertNotIn("thinking", sent)
        self.assertNotIn("effort", sent["output_config"])

    def test_call_budget_stops_spending(self):
        p = proposers.LLMProposer(max_calls=1, client=FakeClient([FakeResponse(OK)]))
        self._propose(p, slot=0)
        self._propose(p, slot=1)          # distinct region, so not a cache hit
        self.assertEqual(p.stats["calls"], 1)
        self.assertEqual(p.stats["budget_skips"], 1)

    def test_does_not_silently_fall_back_to_random(self):
        """A failing LLM arm must look failed, not quietly become the control arm."""
        p = proposers.LLMProposer(client=FakeClient([RuntimeError("boom")]))
        self.assertEqual(self._propose(p, k=4), [])
        self.assertEqual(p.stats["patches"], 0)


class TestLocalEnvLoader(unittest.TestCase):
    """The credential path, so a broken loader fails a test rather than a live run."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, ".env")
        self._saved = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, text, mode=0o600):
        with open(self.path, "w") as handle:
            handle.write(text)
        os.chmod(self.path, mode)

    def test_loads_pairs_and_ignores_comments_and_blanks(self):
        self._write("# a comment\n\nANTHROPIC_API_KEY=sk-ant-test\nOTHER = spaced \n")
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ.pop("OTHER", None)
        self.assertTrue(proposers.load_local_env(self.path))
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "sk-ant-test")
        self.assertEqual(os.environ["OTHER"], "spaced")

    def test_strips_surrounding_quotes(self):
        self._write("ANTHROPIC_API_KEY='sk-ant-quoted'\n")
        os.environ.pop("ANTHROPIC_API_KEY", None)
        proposers.load_local_env(self.path)
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "sk-ant-quoted")

    def test_a_real_environment_variable_always_wins(self):
        self._write("ANTHROPIC_API_KEY=from-file\n")
        os.environ["ANTHROPIC_API_KEY"] = "from-environment"
        proposers.load_local_env(self.path)
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "from-environment")

    def test_missing_file_is_not_an_error(self):
        self.assertFalse(proposers.load_local_env(os.path.join(self.tmp, "nope")))


class TestCastes(unittest.TestCase):
    """The two structural claims castes.py makes, asserted rather than assumed."""

    def setUp(self):
        pf.load_problem(problems.get("toy"))

    def test_caste_fields_partition_the_monolith_field(self):
        """sum_c P^c_i == P_i. Without this the arms are optimising different things
        and every comparison in the caste table is meaningless."""
        cfg = hs.Config(signal="coverage")
        random.seed(3)
        schedule = pf.fresh_schedule()
        for cell in list(schedule)[:5]:
            schedule[cell] = random.choice(list(pf.MEETINGS))
        colony, _ = castes.build("split", {"gap", "overlap", "dup"}, cfg.threshold)
        for slot in pf.SLOTS:
            signals = hs.measure_signals(schedule, slot, cfg)
            parts = sum(c.field(signals, cfg.weights) for c in colony)
            self.assertAlmostEqual(parts, hs.region_pressure(schedule, slot, cfg))

    def test_a_caste_cannot_emit_a_move_outside_its_repertoire(self):
        """ACT is a body, not a briefing: a forager must be structurally unable to
        clear a cell, the same way locality is structural for the proposers."""
        random.seed(0)
        schedule = pf.fresh_schedule()
        schedule[("R1", 0)] = 1
        forager, marshal, pruner = castes.PRESETS["split"]
        for patch in forager.propose(schedule, 0, 50):
            self.assertIsNotNone(patch["new_value"], "forager cleared a cell")
            self.assertIsNone(schedule[patch["cell"]], "forager overwrote a full cell")
        for patch in pruner.propose(schedule, 0, 50):
            self.assertIsNone(patch["new_value"], "pruner placed a meeting")
        for patch in marshal.propose(schedule, 0, 50):
            self.assertIsNotNone(schedule[patch["cell"]], "marshal touched an empty cell")

    def test_a_caste_only_sees_the_axes_it_senses(self):
        """The prompt a caste-aware LLM proposer renders must not mention an axis the
        caste has no organ for -- otherwise SENSE is a suggestion, not a restriction."""
        cfg = hs.Config(signal="coverage")
        forager = castes.PRESETS["split"][0]
        view = proposers.build_region_view(pf.fresh_schedule(), 0,
                                           hs.measure_signals(pf.fresh_schedule(), 0, cfg),
                                           cfg.weights, forager)
        prompt = proposers.render_prompt(view, 2)
        self.assertIn("gap", prompt)
        self.assertNotIn("overlap", prompt)
        self.assertNotIn("dup ", prompt)

    def test_blind_castes_are_dropped_not_silently_idled(self):
        colony, dropped = castes.build("split", {"gap", "overlap"}, 0.5)
        self.assertEqual(dropped, ["pruner"], "occupancy has no dup axis to sense")
        self.assertEqual([c.name for c in colony], ["forager", "marshal"])

    def test_single_caste_arm_is_the_seed_loop_unchanged(self):
        """Regression guard for the whole caste refactor: the mono colony must land on
        the exact documented baseline, which it only can if it drew the same numbers."""
        cfg = hs.Config(signal="coverage", max_ticks=200)
        ticks = [hs.run_once(seed, cfg, verbosity=0)["solved_at"] for seed in range(50)]
        self.assertNotIn(None, ticks)
        self.assertEqual(statistics.median(ticks), 4)


class TestBandit(unittest.TestCase):
    """The durability trace. Its whole justification is that it carries information the
    acceptance gate does not, so the tests are about what it credits and when."""

    def setUp(self):
        pf.load_problem(problems.get("toy"))

    def test_nothing_is_credited_before_the_verdict_is_due(self):
        """Grounded on DELAYED truth: a write filed this tick must still be unjudged on
        the next one, or the reward is just the gate's opinion wearing a hat."""
        b = castes.Bandit(settle=3)
        b.record_write(0, 0, "forager", ("R1", 0), None)
        for now in (0, 1, 2):
            b.settle_due(now, {("R1", 0): 4})
            self.assertEqual(b.stats["resolved"], 0, f"judged early at tick {now}")
        b.settle_due(3, {("R1", 0): 4})
        self.assertEqual(b.stats["resolved"], 1)

    def test_only_a_true_revert_counts_as_a_loss(self):
        """The distinction the whole design turns on. A pruner clears a cell and a
        forager later drops a DIFFERENT meeting into it -- the pruner's work stood, the
        cell simply moved on. Only the cell coming back to its old value is a failure."""
        b = castes.Bandit(settle=1)
        b.record_write(0, 0, "pruner", ("R1", 0), 3)      # cleared meeting 3
        b.settle_due(1, {("R1", 0): 7})                    # someone put 7 there
        self.assertEqual(b.counts["pruner"], [1.0, 0.0], "moving on is not a revert")

        b2 = castes.Bandit(settle=1)
        b2.record_write(0, 0, "pruner", ("R1", 0), 3)
        b2.settle_due(1, {("R1", 0): 3})                   # meeting 3 is back
        self.assertEqual(b2.counts["pruner"], [0.0, 1.0], "a true revert must be a loss")

    def test_counts_decay_like_every_other_trace(self):
        """Non-negotiable #3 applies to win/loss counts too, or a caste that was useful
        during the opening descent draws a wage forever."""
        b = castes.Bandit(half_life=1)
        b.counts["forager"] = [8.0, 4.0]
        b.decay()
        self.assertAlmostEqual(b.counts["forager"][0], 4.0)
        self.assertAlmostEqual(b.counts["forager"][1], 2.0)

    def test_allocation_ignores_demand_entirely(self):
        """The point of the bandit arm: past the activation threshold, the field is spent
        information. Wildly different demands with equal reputations must not shift the
        split -- if they do, this is just the response rule again."""
        random.seed(11)
        b = castes.Bandit()
        b.counts["forager"] = [40.0, 0.0]
        b.counts["pruner"] = [0.0, 40.0]
        loud_forager = castes.allocate_bandit({"forager": 12.0, "pruner": 0.6}, 4, b, 0)
        loud_pruner = castes.allocate_bandit({"forager": 0.6, "pruner": 12.0}, 4, b, 0)
        self.assertEqual(loud_forager, loud_pruner, "allocation moved with demand")
        self.assertGreater(loud_forager["forager"], loud_forager["pruner"],
                           "the durable caste should get the larger share")

    def test_an_unproven_caste_explores_rather_than_starving(self):
        """Non-negotiable #7. A flat Beta(1,1) posterior samples across the whole unit
        interval, so a caste with no track record keeps getting tried. That is the
        exploration budget arriving from the prior instead of from a tuned epsilon."""
        random.seed(5)
        b = castes.Bandit()
        draws = [b.sample(0, "newcomer") for _ in range(300)]
        self.assertLess(min(draws), 0.2)
        self.assertGreater(max(draws), 0.8)

    def test_scope_region_keeps_separate_reputations_per_block(self):
        b = castes.Bandit(scope="region", settle=0)
        b.record_write(0, 0, "forager", ("R1", 0), None)
        b.record_write(0, 1, "forager", ("R1", 1), None)
        b.settle_due(0, {("R1", 0): 4, ("R1", 1): None})
        self.assertEqual(b.counts[(0, "forager")], [1.0, 0.0])
        self.assertEqual(b.counts[(1, "forager")], [0.0, 1.0])

    def test_the_bandit_arm_runs_the_whole_loop_and_judges_real_writes(self):
        cfg = hs.Config(signal="coverage", problem="scaled", castes="split",
                        caste_budget="bandit", max_ticks=500)
        pf.load_problem(problems.get("scaled"))
        r = hs.run_once(seed=1, cfg=cfg, verbosity=0)
        pf.load_problem(problems.get("toy"))
        self.assertIsNotNone(r["solved_at"], "bandit arm failed to converge")
        self.assertGreater(r["bandit"].stats["resolved"], 20,
                           "too few settled writes for the trace to mean anything")


class TestDurabilityInhibition(unittest.TestCase):
    """The trace pointed at attendance, and the control it has to clear."""

    def setUp(self):
        pf.load_problem(problems.get("toy"))

    def test_a_reverted_caste_stays_home_more_often(self):
        random.seed(4)
        b = castes.Bandit()
        b.counts["flaky"] = [0.0, 60.0]
        b.counts["solid"] = [60.0, 0.0]
        flaky = sum(castes.admits(b, 0, "flaky", "eligibility", 0.5) for _ in range(400))
        solid = sum(castes.admits(b, 0, "solid", "eligibility", 0.5) for _ in range(400))
        self.assertLess(flaky, 80)
        self.assertGreater(solid, 320)

    def test_the_random_control_ignores_the_trace_entirely(self):
        """It only means something as a control if the posterior cannot leak into it."""
        random.seed(8)
        b = castes.Bandit()
        b.counts["flaky"] = [0.0, 60.0]
        seen = sum(castes.admits(b, 0, "flaky", "random", 0.65) for _ in range(600))
        self.assertGreater(seen, 340, "the control must not be reading durability")
        self.assertLess(seen, 440)

    def test_cooldown_stretches_for_an_unreliable_caste(self):
        random.seed(2)
        b = castes.Bandit()
        b.counts["flaky"] = [0.0, 60.0]
        b.counts["solid"] = [60.0, 0.0]
        self.assertGreater(castes.cooldown_for(b, 0, "flaky", 2, "cooldown"), 4)
        self.assertLessEqual(castes.cooldown_for(b, 0, "solid", 2, "cooldown"), 3)
        self.assertEqual(castes.cooldown_for(b, 0, "flaky", 2, "off"), 2,
                         "cooldown must be untouched when the trace is off")

    def test_inhibition_arm_lowers_writes_per_tick(self):
        """The whole justification for this arm over the allocation one: it has to move
        the variable that governs the system, or it is the same null again."""
        pf.load_problem(problems.get("scaled"))
        try:
            base = hs.Config(signal="coverage", problem="scaled", max_ticks=500,
                             castes="split", caste_gate="local")
            gated = hs.Config(signal="coverage", problem="scaled", max_ticks=500,
                              castes="split", caste_gate="local",
                              bandit_inhibit="eligibility")
            def writes_per_tick(cfg):
                total = 0.0
                for seed in range(6):
                    r = hs.run_once(seed, cfg, verbosity=0)
                    ticks = (r["solved_at"] + 1) if r["solved_at"] else cfg.max_ticks
                    total += r["counters"]["applied_checked"] / ticks
                return total / 6
            self.assertLess(writes_per_tick(gated), writes_per_tick(base) * 0.8)
        finally:
            pf.load_problem(problems.get("toy"))


class TestCreditAssignment(unittest.TestCase):
    """The three ways of assigning blame for a write, and what each can actually know."""

    def setUp(self):
        pf.load_problem(problems.get("toy"))

    @staticmethod
    def _judge(credit, cell_now, pressure_now, pressure_before=5.0, cell_before=None):
        b = castes.Bandit(settle=0, credit=credit)
        b.record_write(0, 0, "forager", ("R1", 0), cell_before, pressure_before)
        b.settle_due(0, {("R1", 0): cell_now}, lambda s, slot: pressure_now)
        return b.counts["forager"]

    def test_revert_blames_the_supplier_regardless_of_what_followed(self):
        """The documented failure: 'revert' cannot tell a pointless undo from a handover,
        so in a two-sided loop it scores whichever caste supplies the work."""
        self.assertEqual(self._judge("revert", None, 2.0), [0.0, 1.0])
        self.assertEqual(self._judge("revert", None, 9.0), [0.0, 1.0])

    def test_progress_excuses_a_revert_when_the_block_moved_forward(self):
        """The literal distinction asked for: undone by somebody who then made headway
        is not held against you."""
        self.assertEqual(self._judge("progress", None, 2.0), [1.0, 0.0])
        self.assertEqual(self._judge("progress", None, 9.0), [0.0, 1.0])

    def test_marginal_ignores_reverts_and_asks_only_whether_the_block_improved(self):
        """The difference-reward question. Note it can BLAME a write that still stands,
        which neither other rule can -- that is the new information."""
        self.assertEqual(self._judge("marginal", 4, 9.0), [0.0, 1.0],
                         "a standing write that left the block worse must be blamed")
        self.assertEqual(self._judge("marginal", None, 2.0), [1.0, 0.0],
                         "a reverted write in an improved block must be credited")

    def test_credit_falls_back_to_revert_without_a_pressure_probe(self):
        """No pressure history means no marginal question to ask; it must degrade to the
        simple rule rather than silently crediting everything."""
        b = castes.Bandit(settle=0, credit="marginal")
        b.record_write(0, 0, "forager", ("R1", 0), None)      # no pressure_before
        b.settle_due(0, {("R1", 0): None})                     # no probe
        self.assertEqual(b.counts["forager"], [0.0, 1.0])

    def test_difference_scores_a_write_against_a_world_without_it(self):
        """The wonderful-life utility. The shadow must receive every LATER write, so what
        is compared is 'the same history minus one action' rather than 'the board as it
        was when I wrote'."""
        emptiness = lambda s, slot: sum(1 for v in s.values() if v is None)
        b = castes.Bandit(settle=2, credit="difference")
        b.record_write(0, 0, "forager", ("R1", 0), None, None,
                       {("R1", 0): None, ("R2", 0): None})
        b.propagate(("R2", 0), 9)                       # a later, unrelated write
        actual = {("R1", 0): 4, ("R2", 0): 9}
        b.settle_due(2, actual, emptiness)
        self.assertEqual(b.counts["forager"], [1.0, 0.0])

    def test_a_write_that_was_undone_scores_neutral_not_blamed(self):
        """The whole point of the upgrade. Under `revert` this is a loss, which is what
        made that rule scapegoat whichever caste supplies the work."""
        emptiness = lambda s, slot: sum(1 for v in s.values() if v is None)
        b = castes.Bandit(settle=1, credit="difference")
        b.record_write(0, 0, "forager", ("R1", 0), None, None, {("R1", 0): None})
        b.propagate(("R1", 0), None)                    # somebody clears it again
        b.settle_due(1, {("R1", 0): None}, emptiness)
        self.assertEqual(b.counts["forager"], [0.0, 0.0], "no evidence either way")
        self.assertEqual(b.stats["neutral"], 1)

    def test_a_write_never_lands_in_its_own_counterfactual(self):
        """Ordering guard: propagate must run BEFORE the write opens its shadow, or the
        counterfactual contains the very action it is supposed to be missing."""
        b = castes.Bandit(settle=0, credit="difference")
        b.propagate(("R1", 0), 4)                       # no shadows open yet: a no-op
        b.record_write(0, 0, "forager", ("R1", 0), None, None, {("R1", 0): None})
        self.assertIsNone(b.pending[0][6][("R1", 0)],
                          "the shadow must not contain this write")

    def test_marginal_carries_axes_a_caste_local_gate_cannot_see(self):
        """The justification for the whole arm. Under a local gate a forager is graded on
        `gap` alone, so a placement that creates a duplicate passes. The marginal credit
        is computed on the FULL region field, so it can still call that write bad."""
        cfg = hs.Config(signal="coverage", caste_gate="local")
        forager = castes.PRESETS["split"][0]
        schedule = pf.fresh_schedule()
        schedule[("R1", 0)] = 1
        after = dict(schedule)
        after[("R2", 1)] = 1                                   # a duplicate of meeting 1
        sig_before = hs.measure_signals(schedule, 1, cfg)
        sig_after = hs.measure_signals(after, 1, cfg)
        self.assertLess(forager.field(sig_after, cfg.weights),
                        forager.field(sig_before, cfg.weights),
                        "the local gate should wave this through")
        self.assertGreater(hs.region_pressure(after, 1, cfg),
                           hs.region_pressure(schedule, 1, cfg),
                           "the full field should condemn it")


class TestHarnessIntegration(unittest.TestCase):
    def test_a_scripted_proposer_drives_the_whole_loop(self):
        """End-to-end through decay/propose/validate/apply with no network."""
        script = [{"patches": [{"room": room, "meeting": mid, "why": "x"}]}
                  for room in pf.ROOMS for mid in pf.MEETINGS]
        proposer = proposers.ScriptedProposer(script)
        cfg = hs.Config(signal="coverage", max_ticks=200)
        result = hs.run_once(seed=7, cfg=cfg, verbosity=0, proposer=proposer)

        self.assertIsNotNone(result["solved_at"], "scripted arm failed to converge")
        self.assertFalse(result["audit"]["gamed"], "coverage signal should not be gameable")
        self.assertGreater(proposer.stats["calls"], 0)

    def test_control_arm_still_reproduces_the_known_result(self):
        """Regression guard: the proposer refactor must not move the baseline."""
        cfg = hs.Config(signal="occupancy", max_ticks=200)
        gamed = 0
        for seed in range(25):
            result = hs.run_once(seed, cfg, verbosity=0)
            self.assertIsNotNone(result["solved_at"])
            gamed += bool(result["audit"]["gamed"])
        self.assertEqual(gamed, 25, "occupancy arm is documented as 100% gamed")


if __name__ == "__main__":
    unittest.main()
