"""三入口動作查核只採計同一次基準上可追溯的完整測例。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import store
from b3d.game_commands_m18 import PANELS
from game.editor.actions import actions, digest
from game.editor.client import Client
from game.editor.parity import compare, SURFACES
from scripts.m18_compare import reread
from tests.test_cli import invoke


class ParityTests(unittest.TestCase):
    def test_transfer_uses_a_retry_key_without_replacing_callers_key(self):
        client = Client(dict(workspace="test", actions=actions()))
        params = dict(player_id="p1", destination_instance_id="coast")
        req = client.request("game.net.transfer",["origin"],params)
        self.assertEqual(req["options"]["idempotency_key"], req["request_id"])
        retry = client.request("game.net.transfer",["origin"],params,options=req["options"])
        self.assertEqual(retry["options"],req["options"])
        self.assertNotIn("options",client.request("game.net.inspect",["origin"],{}))

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "evidence"
        self.folder.mkdir()
        self.catalog = [dict(operation="game.editor.scene", panels=["level", "project"])]
        self.op = self.catalog[0]["operation"]

    def check(self, panels=("level",), worlds=("world",)):
        with patch("game.editor.parity.actions", return_value=self.catalog), \
                patch("game.editor.parity.revision", return_value="base"):
            return compare(self.root, "main", self.root, worlds, panels)

    def write(self, name, trace):
        (self.folder / f"{name}.json").write_text(json.dumps(trace), encoding="utf8")

    def submit(self, surface, panel="level", world="world", case="one", change=None):
        workspace = str(self.root / surface)
        ident = f"{case}-{world}-{panel}-{surface}"
        request = dict(operation=self.op, protocol="1.0", request_id=ident, branch="main",
                       targets=[world], workspace=workspace, parameters=dict(path=workspace + "/file"),
                       base_revision="base", options=dict(idempotency_key=ident))
        result = dict(value=1)
        response = dict(protocol="1.0", request_id=ident, success=True, result=result)
        reading = dict(request=dict(request, request_id="read-" + ident),
                       response=dict(response, request_id="read-" + ident))
        interaction = {
            "cli": dict(entry="b3d execute --stdin"),
            "blender": dict(panel=panel, operator="b3d.editor", actions=[self.op, "run"]),
            "standalone": dict(panel=panel, mapped=True, selected_operation=self.op, events=["execute_button.invoke"]),
        }
        trace = dict(world_id=world, surface=surface, operation=self.op, panel=panel, case_id=case,
                     revision="base", catalog=digest(self.catalog), request=request, response=response,
                     reading=reading, semantic=result, reopened=result, interaction=interaction[surface])
        if change:
            change(trace)
        self.write(ident, trace)
        return trace

    def test_selection_and_counts_across_worlds_and_panels(self):
        self.catalog[0]["panels"] = PANELS
        for surface in SURFACES:
            self.submit(surface)
        result = self.check()
        self.assertTrue(result["selection_complete"])
        self.assertFalse(result["complete"])
        partial = self.check(PANELS, ["world", "other"])
        self.assertFalse(partial["selection_complete"])
        self.assertEqual(partial["summary"], dict(registered_operations=1, registered_pairs=len(PANELS),
            selected_operations=1, expected_pairs=2 * len(PANELS), passed_pairs=1,
            covered_operations=1, passed_operations=0))
        for panel in PANELS:
            for surface in SURFACES:
                self.submit(surface, panel)
        self.assertTrue(self.check(PANELS)["complete"])

    def test_stale_and_partial_cases_do_not_fill_each_others_gaps(self):
        self.submit("blender", change=lambda t: t.update(catalog="old"))
        self.submit("standalone", change=lambda t: t.update(revision="old"))
        self.submit("cli")
        self.submit("standalone", case="two")
        self.submit("blender", case="two")
        report = self.check()["items"][0]
        self.assertEqual(report["version_mismatch"][0]["surfaces"], ["blender", "standalone"])
        self.assertEqual(len(report["unexecuted"]), 2)
        self.assertFalse(report["passed"])

    def test_malformed_files_and_duplicates_are_preserved(self):
        for surface in SURFACES:
            trace = self.submit(surface)
        self.write("duplicate", trace)
        self.write("failed", dict(trace, response=dict(trace["response"], success=False,
                                                        error=dict(code="CAPABILITY_UNAVAILABLE"))))
        self.write("unkeyed", dict(trace, world_id=[]))
        (self.folder / "malformed.json").write_text('{"x":1,"x":2}', encoding="utf8")
        result = self.check()
        self.assertEqual(result["invalid_files"], ["malformed.json", "unkeyed.json"])
        report = result["items"][0]
        self.assertEqual(report["unsupported"], [self.op])
        self.assertEqual({i["reason"] for i in report["issues"]}, {"duplicate", "unsupported"})
        self.assertFalse(report["passed"])

    def test_bad_or_replayed_evidence_cannot_pass(self):
        self.submit("standalone")
        self.submit("blender")
        for reason, change in [
            ("invalid_case", lambda t: t.update(case_id=[])),
            ("invalid_interaction", lambda t: t.update(interaction={"panel": "level"})),
            ("invalid_request", lambda t: t["response"].update(request_id="wrong")),
            ("failed", lambda t: t["response"].update(success=False)),
            ("reading_invalid_envelope", lambda t: t.pop("reading")),
            ("reading_failed", lambda t: t["reading"]["response"].update(success=False)),
            ("reading_invalid_request", lambda t: t["reading"]["response"].update(request_id="wrong")),
            ("invalid_reading", lambda t: t["reading"]["request"].update(workspace="other")),
            ("wrong_task", lambda t: t["reading"]["request"].update(operation="task.get")),
            ("reopen_mismatch", lambda t: t.update(reopened=dict(value=True))),
            ("semantic_mismatch", lambda t: t.update(semantic=2, reopened=2)),
            ("request_mismatch", lambda t: t["request"].update(base_revision="old")),
            ("request_mismatch", lambda t: t["request"].update(parameters=dict(path="other"))),
            ("request_mismatch", lambda t: t["request"].update(targets=["other"])),
            ("request_mismatch", lambda t: t["request"].update(options=dict(dry_run=True))),
            ("reused_request", lambda t: [t[k].update(request_id="one-world-level-blender")
                                           for k in ("request", "response")]),
            ("shared_workspace", lambda t: [r["request"].update(workspace=str(self.root / "blender"))
                                              for r in (t, t["reading"])]),
        ]:
            with self.subTest(reason=reason):
                self.submit("cli", change=change)
                report = self.check()["items"][0]
                self.assertFalse(report["passed"])
                self.assertIn(reason, {i["reason"] for i in report["issues"]})

    def test_matching_snapshots_do_not_hide_a_different_task_result(self):
        def task(trace):
            task_id = "game_" + trace["surface"]
            trace["response"]["result"] = dict(task_id=task_id, status="succeeded", value=1)
            trace["reading"]["request"].update(operation="task.get", parameters=dict(task_id=task_id))
            trace["reading"]["response"]["result"] = dict(
                task_id=task_id, operation=self.op, status="succeeded", result=dict(value=1))

        for surface in SURFACES:
            trace = self.submit(surface, change=task)
        self.assertTrue(self.check()["selection_complete"])
        trace["reading"]["response"]["result"]["result"]["value"] = 2
        self.write(trace["request"]["request_id"], trace)
        report = self.check()["items"][0]
        self.assertFalse(report["passed"])
        self.assertEqual(report["issues"][0]["reason"], "task_result_mismatch")

    @staticmethod
    def setup_packet(trace, operation, params, result, **fields):
        key = operation + "-" + trace["surface"]
        request = dict(trace["request"], request_id=key, operation=operation, parameters=params)
        request.update(fields)
        return dict(request=request, response=dict(trace["response"], request_id=key, result=result))

    def test_stream_requires_the_join_epoch_and_the_confirmed_snapshot(self):
        self.op = self.catalog[0]["operation"] = "game.net.stream"

        def stream(trace):
            epoch, key = "epoch-" + trace["surface"], "connection-" + trace["surface"]
            common = dict(instance_id="world", authority_epoch=epoch)
            peer = dict(caller="p0", authority_epoch=epoch, connection_id=key)
            info = dict(authority_epoch=epoch, endpoint="127.0.0.1:1234")
            joined = dict(common, player_id="p0", role="player", ready=True, connection_id=key, tick=0)
            trace["setup"] = dict(alice=self.setup_packet(trace, "game.net.join",
                dict(caller="p0", player_id="p0", role="player"), dict(info, items=[joined])))
            trace["request"]["parameters"] = dict(peer, ticks=1)
            sample = dict(tick=1, applied_tick=1, applied_digest="d", server_digest="d")
            item = dict(common, player_id="p0", connection_id=key, tick=0, last_tick=1,
                        samples=[sample], view={"tick": 1})
            trace["response"]["result"] = dict(info, items=[item])
            trace["reading"]["request"].update(operation="game.net.inspect", parameters=dict(peer, resync=True))
            observed = dict(common, tick=1, packet=dict(visible_digest="d", snapshot={"tick": 1}))
            trace["reading"]["response"]["result"] = dict(info, items=[observed])

        for surface in SURFACES:
            self.submit(surface, change=stream)
        self.assertTrue(self.check()["selection_complete"])
        for change in (
            lambda t: t["request"]["parameters"].update(authority_epoch="other"),
            lambda t: t["request"]["parameters"].update(connection_id="other"),
            lambda t: t["reading"]["request"]["parameters"].update(connection_id="other"),
            lambda t: t["reading"]["request"]["parameters"].update(authority_epoch="other"),
            lambda t: t["response"]["result"]["items"][0].update(player_id="other"),
            lambda t: t["response"]["result"]["items"][0].update(view={"tick": 2}),
            lambda t: t["response"]["result"]["items"][0]["samples"][0].update(tick=0),
            lambda t: t["response"]["result"]["items"][0]["samples"][0].update(applied_digest="wrong"),
            lambda t: t["reading"]["response"]["result"]["items"][0]["packet"].update(visible_digest="wrong"),
        ):
            trace = self.submit("cli", change=stream)
            change(trace)
            self.write(trace["request"]["request_id"], trace)
            self.assertFalse(self.check()["selection_complete"])

    def test_only_a_verified_join_can_supply_a_connection(self):
        def join(trace):
            surface = trace["surface"]
            key = "connection-" + surface
            info = dict(authority_epoch="epoch-" + surface, endpoint="127.0.0.1:1234")
            common = dict(instance_id="world", authority_epoch=info["authority_epoch"])
            params = dict(caller="p0", player_id="p0", role="player")
            row = dict(common, player_id="p0", role="player", ready=True, connection_id=key)
            trace["setup"] = dict(alice=self.setup_packet(trace, "game.net.join", params, dict(info, items=[row])))
            trace["request"]["parameters"] = dict(caller="p0", connection_id=key)
            if self.op != "game.net.leave":
                trace["request"]["parameters"].update(player_id="p0", ticks=6)
            trace["response"]["result"] = dict(info, items=[common])

        for op in ("game.net.leave", "game.net.watch", "game.net.benchmark"):
            self.op = self.catalog[0]["operation"] = op
            for surface in SURFACES:
                self.submit(surface, change=join)
            self.assertTrue(self.check()["selection_complete"])
            for field, value in (("operation", "game.net.inspect"), ("workspace", "other"),
                                 ("targets", ["other"]), ("branch", "other"), ("request_id", "other")):
                trace = self.submit("cli", change=join)
                trace["setup"]["alice"]["request"][field] = value
                self.write(trace["request"]["request_id"], trace)
                self.assertFalse(self.check()["selection_complete"])
            for change in (
                lambda t: t.pop("setup"),
                lambda t: t["request"]["parameters"].update(connection_id="old"),
                lambda t: t["setup"]["alice"]["response"].update(success=False),
                lambda t: t["setup"]["alice"]["response"]["result"]["items"][0].update(ready=False),
                lambda t: t["setup"]["alice"]["request"]["parameters"].update(auto_ack=False),
                lambda t: t["response"]["result"].update(authority_epoch="old"),
                lambda t: t["request"]["parameters"].update(caller="other"),
                lambda t: t["request"]["parameters"].update(ticks=12),
            ):
                trace = self.submit("cli", change=join)
                change(trace)
                self.write(trace["request"]["request_id"], trace)
                self.assertFalse(self.check()["selection_complete"])
            for surface in SURFACES:
                trace = self.submit(surface, change=join)
                trace["request"]["parameters"].update(connection_id="reused")
                trace["setup"]["alice"]["response"]["result"]["items"][0].update(connection_id="reused")
                self.write(trace["request"]["request_id"], trace)
            self.assertFalse(self.check()["selection_complete"])

    def test_revocation_binds_the_active_attempt_and_original_task(self):
        self.op = self.catalog[0]["operation"] = "game.trial.revoke"

        def revoke(trace):
            key, task = "attempt_" + trace["surface"], "game_" + trace["surface"]
            first = dict(attempt_id=key, generation=1, task_id=task, status="running")
            case = dict(seed=7, case_id="case_123", active=key, attempts=[first])
            trace["request"].update(targets=["trial_123"], parameters=dict(attempt_id=key))
            trace["setup"] = dict(
                run=self.setup_packet(trace, "game.trial.run", {}, dict(task_id=task),
                                      targets=["tp_123"], options={"async": True}),
                active=self.setup_packet(trace, "game.trial.inspect", dict(fields=["cases"]),
                                         dict(items=[dict(trial_id="trial_123", cases=[case])])))
            trace["response"]["result"] = dict(revoked=True, case_id="case_123")
            trace["reading"]["response"]["result"] = dict(case_id="case_123", seed=7,
                                                           attempts=[dict(first, status="revoked")])

        for surface in SURFACES:
            self.submit(surface, change=revoke)
        self.assertTrue(self.check()["selection_complete"])
        for change in (
            lambda t: t["setup"]["run"]["response"]["result"].update(task_id="old"),
            lambda t: t["request"]["parameters"].update(attempt_id="old"),
            lambda t: t["setup"]["active"]["response"]["result"]["items"][0]["cases"][0].update(active="old"),
            lambda t: t["reading"]["response"]["result"]["attempts"][0].update(status="published"),
            lambda t: t["response"]["result"].update(case_id="other"),
        ):
            trace = self.submit("cli", change=revoke)
            change(trace)
            self.write(trace["request"]["request_id"], trace)
            self.assertFalse(self.check()["selection_complete"])

    def test_cli_accepts_extended_report_and_reread_records_original_reply(self):
        workspace = self.root / "base"
        store.init(workspace, "lighthouse")
        query = dict(protocol="1.0", request_id="parity", branch="main", workspace=str(workspace),
                     operation="game.editor.parity", targets=["lighthouse"], parameters={"panels": PANELS})
        code, reply = invoke("execute", "--stdin", stdin=json.dumps(query))
        self.assertEqual(code, 0, reply)
        result = reply["result"]
        self.assertFalse(result["complete"])
        self.assertFalse(result["selection_complete"])
        self.assertEqual(result["summary"]["expected_pairs"], sum(len(a["panels"]) for a in actions()))
        self.assertEqual(result["summary"]["passed_pairs"], 0)
        query.update(operation=self.op, parameters={}, request_id="scene")
        code, reply = invoke("execute", "--stdin", stdin=json.dumps(query))
        self.assertEqual(code, 0, reply)
        state, reading = reread(dict(panel="level", request=query, response=reply), workspace)
        self.assertEqual(state, reply["result"])
        self.assertEqual(reading["response"]["result"], state)
        self.assertNotEqual(reading["request"]["request_id"], query["request_id"])


if __name__ == "__main__":
    unittest.main()
