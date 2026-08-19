"""
test_proposers.py — offline tests for the proposer layer.

No API key and no network. The LLM path is exercised against a fake client, so the
plumbing (prompt rendering, structured-output parsing, shape-checking, caching,
refusal and error handling, call budget) is verified before a single real token is
spent. Run with:  python3 -m unittest -v test_proposers

The interesting test is test_locality_is_structural: it asserts the architectural
property directly rather than trusting a sentence in the prompt.
"""

import unittest

import harness as hs
import pressure_field as pf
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


class FakeModels:
    """Stands in for the Models API capability probe."""

    def __init__(self, caps):
        self._caps = caps

    def retrieve(self, model):
        if self._caps is None:
            raise RuntimeError("models endpoint unavailable")
        return type("Model", (), {"capabilities": self._caps})()


MODERN = {"thinking": {"types": {"adaptive": {"supported": True}}},
          "effort": {"low": {"supported": True}}}
LEGACY = {"thinking": {"types": {"adaptive": {"supported": False}}},
          "effort": {"low": {"supported": False}}}


class FakeClient:
    def __init__(self, script, caps=MODERN):
        self.messages = FakeMessages(script)
        self.models = FakeModels(caps)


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

    def test_identical_region_is_never_paid_for_twice(self):
        p = proposers.LLMProposer(client=FakeClient([FakeResponse(OK)]))
        self._propose(p)
        self._propose(p)
        self.assertEqual(p.stats["calls"], 1)
        self.assertEqual(p.stats["cache_hits"], 1)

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
