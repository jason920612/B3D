import os
from pathlib import Path
import unittest
from unittest.mock import patch

from b3d import B3DError, m19impact
from b3d.m19state import file_digest


PLAN = {"budget": {"max_cases": 12, "max_instances": 2, "max_ticks_per_case": 404}}


class ImpactTests(unittest.TestCase):
    def test_insufficient_budget_never_dispatches(self):
        with patch.object(m19impact, "_memory") as run:
            for key in PLAN["budget"]:
                budget = PLAN["budget"].copy()
                budget[key] -= 1
                raw, gates = m19impact.check(None, {}, {}, {}, {"budget": budget}, lambda: 5)
                self.assertEqual(raw["budget"], budget)
                self.assertEqual(gates["verdict"], "inconclusive")
            run.assert_not_called()

    def test_missing_memory_test_and_changed_artifact(self):
        build = dict(build_id="baseline", artifacts={})
        for key, reason in ((None, "missing_impact_evidence"), (__file__, "PLAN_EXPIRED")):
            if key:
                build["memory_test"] = key
            with patch.object(m19impact.subprocess, "run") as run:
                raw, gates = m19impact.check(None, {}, build, {}, PLAN, lambda: 10)
                run.assert_not_called()
                self.assertIn("diagnostic", raw)
                self.assertEqual(gates["verdict"], "inconclusive")
                self.assertEqual(gates["reason"], reason)

    def test_cancelled_probe_propagates(self):
        def stop():
            raise B3DError("CANCELLED", "cancel")
        build = dict(build_id="baseline", memory_test=__file__, artifacts={__file__: file_digest(__file__)})
        with self.assertRaisesRegex(B3DError, "cancel"):
            m19impact.check(None, {}, build, {}, PLAN, stop)

    def test_rejects_wrong_first_divergence_and_modified_replay(self):
        build = dict(build_id="candidate", executable="game", sha256="hash")

        def play(root, request, case):
            frames = case["external_frames"] or [[], [], [{"action": "move"}]] + [[] for _ in range(400)]
            states = [[i, "digest", 0] for i in range(1, len(frames) + 1)]
            if not frames[2]:
                states[divergence - 1][2] = 1
            elif case["external_frames"] and corrupt:
                states[0][1] = "different"
            return dict(ticks=len(frames), stop_reason="no_progress", reason="door_sealed",
                        initial=dict(world_id="harbor", seed=7, weather="rain", sealed_door=True),
                        lock=dict(binary="hash"), verdict="fail", failure_event=dict(tick=119),
                        inputs=[dict(target_tick=i, actions=f) for i, f in enumerate(frames, 1)],
                        states=states, state_fields=["tick", "digest", "position_m"],
                        last={}, observations=[], authority=[])

        with patch.object(m19impact, "play", play):
            for divergence, corrupt, expected in ((3, False, True), (4, False, False), (3, True, False)):
                self.assertEqual(m19impact._rain(None, {}, build, lambda: 1, {}), expected)

    @unittest.skipUnless(os.environ.get("B3D_M19_IMPACT_HOST") and os.environ.get("B3D_M19_MEMORY_TEST"),
                         "需指定完整宿主和 memory_test")
    def test_native_repeatability(self):
        host = str(Path(os.environ["B3D_M19_IMPACT_HOST"]).resolve())
        memory = str(Path(os.environ["B3D_M19_MEMORY_TEST"]).resolve())
        build = dict(build_id="a", executable=host, sha256=file_digest(host),
                     memory_test=memory, artifacts={memory: file_digest(memory)})
        raw, gates = m19impact.check(None, {}, build, dict(build, build_id="b"), PLAN, lambda: 30)
        self.assertEqual(gates["verdict"], "pass", (gates, raw.get("diagnostic")))
        self.assertNotEqual(raw["baseline"]["multiverse_budget"]["create"]["request"]["request_id"],
                            raw["candidate"]["multiverse_budget"]["create"]["request"]["request_id"])
        self.assertEqual(raw["candidate"]["rain_blocked"]["first_divergence"]["tick"], 3)
