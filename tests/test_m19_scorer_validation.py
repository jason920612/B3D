"""M19 的轉向探索只核對指定預測情境，不授予採用資格。"""
import json
import unittest
from unittest.mock import patch

from b3d import B3DError, m19scorervalidation as judge


def build(name):
    return dict(build_id=name, sha256=name, executable=name, modules=["npc_clearance"],
                source_files={judge.SCORER_ABI: "abi", judge.SCORER_PATH: name},
                artifacts={"lock": "reg", "lib": name},
                steering_policy=dict(platform="windows-x64", digest=name, binary_sha256=name,
                                     header_sha256="abi", source_sha256=name,
                                     registration="lock", library="lib"))


class ScorerValidation(unittest.TestCase):
    def setUp(self):
        self.baseline, self.candidate = build("baseline"), build("candidate")
        self.plan = dict(budget=dict(max_cases=4, max_ticks_per_case=2),
                         candidate_steering_policy=dict(digest="candidate"))
        self.velocity = [4, 0, 0]
        self.calls = 0

    def native(self, args, payload, timeout, binary):
        packet = json.loads(payload)
        params = packet["parameters"]
        name, tick = binary.name, params["tick"]
        self.calls += 1
        self.assertEqual(params.get("steer_module_sha256"), name if tick == 1 else None)
        if self.velocity is None and name == "candidate":
            return 2, dict(request_id=packet["request_id"], success=False, error=dict(
                code="EXECUTION_FAILED", message="Invalid external steering score"))
        velocity = self.velocity if name == "candidate" and tick == 1 else [3, -2, 0]
        reg = dict(module_id="clearance.v1", digest=name, binary_sha256=name,
                   platform="windows-x64", implementation="linked", abi=1)
        result = dict(target="crossing", tick=tick, registration=reg, steer_module="clearance.v1",
                      items=[dict(entity_id="walker", velocity_mps=velocity),
                             dict(entity_id="van", velocity_mps=[0, 0, 0])])
        return 0, dict(request_id=packet["request_id"], success=True, result=dict(items=[result]))

    def run_pair(self, stop=lambda: 5):
        with patch.object(judge, "_invoke", side_effect=self.native):
            return judge.paired(self.baseline, self.candidate, self.plan, stop)

    def test_different_safe_velocity_does_not_grant_qualification(self):
        raw, gates = self.run_pair()
        self.assertEqual(self.calls, 8)
        self.assertEqual(raw["candidate"]["first"], raw["candidate"]["replay"])
        self.assertTrue(gates["steering"]["changed"])
        self.assertEqual(gates["verdict"], "inconclusive")

    def test_reject_bad_score_and_overlap(self):
        for invalid in (None, [4, 1, 0], [3, 1.4, 0]):
            self.velocity = invalid
            raw, gates = self.run_pair()
            self.assertEqual(gates["failed_build"], "candidate")
            self.assertEqual(gates["verdict"], "fail")
            self.assertIn("diagnostic", raw["candidate"])

    def test_replay_divergence(self):
        def stop():
            if self.calls >= 6:
                self.velocity = [3, -2, 0]
            return 5
        raw, gates = self.run_pair(stop)
        self.assertNotEqual(raw["candidate"]["first"], raw["candidate"]["replay"])
        self.assertEqual(gates["verdict"], "fail")

    def test_stop_before_launch(self):
        def cancel():
            raise B3DError("CANCELLED", "取消")
        for code in ("CANCELLED", "BUDGET_EXCEEDED", "PLAN_EXPIRED"):
            if code != "CANCELLED":
                self.plan["budget"]["max_cases"] = 3 if code == "BUDGET_EXCEEDED" else 4
            if code == "PLAN_EXPIRED":
                self.candidate["artifacts"]["lib"] = "other"
            with self.assertRaises(B3DError) as caught:
                self.run_pair(cancel)
            self.assertEqual(caught.exception.code, code)
            self.assertEqual(self.calls, 0)
