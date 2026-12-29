"""M08-A02 隔離來源、衝突、恢復及欄位白名單。"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import json
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from b3d import B3DError, cli, game, m8_store as assets, m8_sync, store


def change(entity, key, value):
    return {"entity_id": entity, "field": key, "value": value}


def scene():
    matrix = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    nodes = {k: dict(name=k, matrix=matrix[:], visible=True, mesh=None, parent=None, materials=["shared"])
             for k in ("p1", "car", "tower", "lamp")}
    nodes["lamp"]["parent"] = "tower"
    nodes["tower"]["source"] = {"generated": True}
    return dict(nodes=nodes, materials={"shared": {"base_color": [1, 1, 1, 1]}}, meshes={}, textures={})


class Sync(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store.init(self.root, "sync")
        self.folder = game.data_root(self.root, "main") / "assets"
        self.path = self.root / "scene.json"
        self.path.write_bytes(assets.encode(scene()))
        self.source = assets.publish(self.folder, "island", scene(), self.path, {}, None)
        self.rev = self.source["revision"]
        self.trace = []

    def tearDown(self):
        self.assertEqual(self.path.read_bytes(), assets.encode(scene()))
        if os.getenv("B3D_SYNC_EVIDENCE"):
            path = Path(os.environ["B3D_SYNC_EVIDENCE"]) / (self._testMethodName + ".json")
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("x", encoding="utf8") as out:
                json.dump(dict(calls=self.trace, before=self.source["source_digest"],
                               after=assets.digest(self.path.read_bytes()), source_map=self.source["source_map"]),
                          out, ensure_ascii=False, indent=2)

    def call(self, action, rev=None, key=None, target="island", **params):
        op = action if action.startswith("game.") else "game.edit.sync"
        if action != op:
            params["action"] = action
        request = dict(protocol="1.0", request_id=uuid4().hex, operation=op, targets=[target],
                       options={"idempotency_key": key or uuid4().hex}, parameters=params)
        if op == "game.player.observe":
            request.pop("options")
        if rev:
            request["base_revision"] = rev
        cli.validate(request)
        record = dict(request=request)
        self.trace.append(record)
        try:
            record["result"] = game.execute(self.root, request)
        except B3DError as exc:
            record["error"] = dict(code=exc.code, details=exc.details)
            raise
        return record["result"]["items"][0]

    def proposal(self, entity, key, value, rev=None, actor="甲"):
        return self.call("propose", rev or self.rev, changes=[change(entity, key, value)], actor=actor)

    def commit(self, proposal, key=None):
        return self.call("commit", proposal["base_revision"], key, proposal_id=proposal["proposal_id"])

    def conflict(self, func, *args, **params):
        with self.assertRaises(B3DError) as caught:
            func(*args, **params)
        self.assertEqual(caught.exception.code, "REVISION_CONFLICT")
        return caught.exception.details

    def resolve(self, error, choice, **extra):
        return self.call("game.edit.resolve", error["revision"], conflict_id=error["conflict_id"],
                         reviewed_revision=error["revision"], choice=choice, **extra)

    def test_three_way_recheck_and_manual(self):
        first = self.proposal("car", "position", [2, 0, 0])
        second = self.proposal("car", "position", [4, 0, 0], actor="乙")
        old = self.commit(first)
        error = self.conflict(self.commit, second, "retry")
        self.assertEqual(error, self.conflict(self.commit, second, "retry"))
        item = error["conflicts"][0]
        self.assertEqual((item["base"], item["current"], item["proposed"]),
                         ([0, 0, 0], [2, 0, 0], [4, 0, 0]))
        self.assertEqual((error["current_actor"], error["proposal"]["actor"]), ("甲", "乙"))
        self.commit(self.proposal("car", "position", [8, 0, 0], old["revision"]))
        new = self.conflict(self.resolve, error, "proposed")
        self.assertNotEqual(error["conflict_id"], new["conflict_id"])
        self.assertEqual(new["conflicts"][0]["current"], [8, 0, 0])
        self.commit(self.resolve(new, "manual", changes=[change("car", "position", [6, 0, 0])]))
        self.assertEqual(self.call("pull")["fields"]["car"]["position"], [6, 0, 0])

    def test_delete_and_parent_dependency(self):
        move = self.proposal("lamp", "position", [1, 0, 0])
        deleted = self.proposal("car", "delete", True)
        edit = self.proposal("car", "visible", False)
        self.commit(self.proposal("tower", "position", [3, 4, 5]))
        self.assertEqual(self.conflict(self.commit, move)["conflicts"][0]["reason"], "parent_transform")
        self.commit(deleted)
        error = self.conflict(self.commit, edit)
        self.assertEqual(error["conflicts"][0]["reason"], "delete_edit")
        self.assertTrue(self.commit(self.resolve(error, "current"))["unchanged"])
        self.assertNotIn("car", self.call("pull")["fields"])

    def test_interrupted_receipt_and_resend(self):
        first = self.proposal("p1", "position", [1, 0, 0])
        original = m8_sync.Journal.put

        def lose_receipt(self, kind, *args):
            if kind == "event":
                raise RuntimeError("receipt lost")
            original(self, kind, *args)

        with patch.object(m8_sync.Journal, "put", lose_receipt), self.assertRaises(RuntimeError):
            self.commit(first, "lost")
        published = assets.head(self.folder, "island")
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(lambda _: self.commit(first, "lost"), range(2)))
        self.assertEqual(receipts[0], receipts[1])
        self.assertEqual(receipts[0]["revision"], published)
        self.assertEqual(len(self.call("pull")["events"]), 1)
        with self.assertRaises(B3DError) as exc:
            self.call("commit", self.rev, "lost", proposal_id="different")
        self.assertEqual(exc.exception.code, "IDEMPOTENCY_CONFLICT")

    def test_cli_receipt_and_branch_isolation(self):
        other = game.data_root(self.root, "review") / "assets"
        review = assets.publish(other, "island", scene(), self.path, {}, None)
        req = dict(protocol="1.0", request_id="preview", operation="game.edit.sync", targets=["island"],
                   parameters=dict(action="propose", changes=[change("p1", "visible", False)]),
                   options={"idempotency_key": "cli-preview"}, base_revision=self.rev)
        cli.validate(req)
        plan = game.dispatch(self.root, req)
        commit = dict(req, request_id="publish", options={"idempotency_key": "cli-publish"},
                      parameters={"action": "commit", "proposal_id": plan["items"][0]["proposal_id"]})
        cli.validate(commit)
        result = game.dispatch(self.root, commit)
        self.trace.extend([dict(request=req, result=plan), dict(request=commit, result=result)])
        self.assertEqual(result, game.dispatch(self.root, dict(commit, request_id="publish-again")))
        self.assertEqual(self.call("pull")["cursor"], 1)
        self.assertFalse(self.call("pull")["fields"]["p1"]["visible"])
        self.assertEqual(assets.head(other, "island"), review["revision"])
        with self.assertRaises(B3DError) as exc:
            game.execute(self.root, dict(commit, branch="review", base_revision=review["revision"]))
        self.assertEqual(exc.exception.code, "NOT_FOUND")

    def test_merge_shared_material_undo_and_redo(self):
        red = self.proposal("lamp", "base_color", [1, 0, 0, 1])
        hide = self.proposal("tower", "visible", False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            changed, hidden = list(pool.map(self.commit, (red, hide)))
        current = self.call("pull")
        self.assertEqual(current["fields"]["tower"]["base_color"], [1, 1, 1, 1])
        self.assertEqual(current["fields"]["lamp"]["base_color"], [1, 0, 0, 1])
        undo = self.commit(self.call("propose", current["revision"], undo=changed["transaction_id"]))
        self.assertEqual(self.call("pull")["fields"]["lamp"]["base_color"], [1, 1, 1, 1])
        self.commit(self.call("propose", undo["revision"], undo=undo["transaction_id"]))
        latest = self.call("pull", cursor=current["cursor"])
        self.assertFalse(latest["fields"]["tower"]["visible"])
        self.assertEqual(latest["fields"]["lamp"]["base_color"], [1, 0, 0, 1])
        self.assertEqual(len(latest["events"]), 2)

    def test_capture_whitelist(self):
        matrix = [0, 2, 0, 2, 1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 1]
        data = assets.encode(dict(sources=[dict(asset_id="island", revision=self.rev, transform=matrix)]))
        digest = assets.digest(data)
        assets.write(self.folder / "manifests" / digest, data)
        observed = dict(instance_id="play", tick=40, player_id="p1", position_m=[10, 2, 1],
                        car_position_m=[20, 4, 0], velocity=[0, 0, 2], manifest_digest=digest)
        with patch.object(m8_sync, "_observe", return_value=observed):
            kwargs = dict(target="play", scene_id="island", entities=["p1", "temp"], fields=["position", "velocity"])
            self.conflict(self.call, "game.play.capture", self.rev, tick=39, **kwargs)
            result = self.call("game.play.capture", self.rev, tick=40, **kwargs)
        self.assertEqual(len(result["excluded"]), 3)
        self.assertEqual(result["changes"], [change("p1", "position", [1, 4, 1])])
        self.assertEqual(self.call("pull")["revision"], self.rev)
        self.commit(result)
        current = self.call("pull")
        self.assertEqual(current["fields"]["p1"]["position"], [1, 4, 1])
        self.assertEqual(current["fields"]["car"]["position"], [0, 0, 0])
        self.assertNotIn("velocity", current["fields"]["p1"])

    def test_generated_overrides(self):
        matrix = scene()["nodes"]["tower"]["matrix"]
        matrix[0] = 3
        first = self.commit(self.proposal("tower", "matrix", matrix))
        self.commit(self.proposal("tower", "position", [1, 2, 3], first["revision"]))
        self.commit(self.proposal("tower", "visible", False))
        self.commit(self.proposal("car", "visible", False))
        entry = assets.read(self.folder, "island")
        matrix[3:12:4] = [1, 2, 3]
        self.assertEqual(entry["params"]["generated_overrides"], [
            change("tower", "matrix", matrix), change("tower", "visible", False)])

    def test_capture_entity_parent(self):
        data = assets.encode(dict(sources=[dict(asset_id="island", revision=self.rev)]))
        digest = assets.digest(data)
        assets.write(self.folder / "manifests" / digest, data)
        observed = dict(instance_id="play", tick=8, player_id="p1", position_m=[10, 2, 1],
                        manifest_digest=digest)
        entities = dict(observed, entities={"lamp": dict(position_m=[1, 2, 3], parent="tower")})
        with patch.object(m8_sync, "_observe", return_value=observed), \
                patch.object(game, "execute_native", return_value={"items": [entities]}) as read:
            result = self.call("game.play.capture", self.rev, target="play", tick=8,
                               scene_id="island", entities=["lamp"], fields=["position"])
        self.assertEqual(read.call_args.args[1]["parameters"], {"entity_ids": ["lamp"], "expected_tick": 8})
        self.assertEqual(result["changes"], [change("lamp", "position", [1, 2, 3])])

    @unittest.skipUnless(os.getenv("B3D_SYNC_GAME"), "需含 assets、play 的原生執行檔")
    def test_native_capture(self):
        source = dict(asset_id="island", revision=self.rev)
        self.trace.append(dict(runtime_sha256=assets.digest(Path(os.environ["B3D_SYNC_GAME"]).read_bytes())))
        with patch.dict(game._HOSTS, game=Path(os.environ["B3D_SYNC_GAME"]).resolve(strict=True)):
            compiled = self.call("game.asset.compile", sources=[source])
            self.trace.append(dict(manifest=assets.manifest(self.folder, compiled["manifest_digest"])))
            started = self.call("game.play.start", mode="headless", manifest_digest=compiled["manifest_digest"])
            instance = started["instance_id"]
            try:
                self.call("game.play.step", target=instance, ticks=2)
                state = self.call("game.player.observe", target=instance, player_id="p1")
                static = self.call("game.play.capture", self.rev, target=instance, tick=state["tick"],
                                   scene_id="island", entities=["lamp"], fields=["position"])
                self.assertEqual(static["changes"], [change("lamp", "position", [0, 0, 0])])
                proposed = self.call("game.play.capture", self.rev, target=instance, tick=state["tick"],
                                     scene_id="island", entities=["p1"], fields=["position", "velocity"])
                self.assertEqual(proposed["changes"], [change("p1", "position", state["position_m"])])
                self.assertEqual(proposed["excluded"][0]["field"], "velocity")
                self.assertEqual(self.call("pull")["revision"], self.rev)
                self.commit(proposed)
                new = self.call("pull")["fields"]
                self.assertEqual(new["p1"]["position"], state["position_m"])
                self.assertEqual(new["car"]["position"], [0, 0, 0])
                self.assertEqual(state, self.call("game.player.observe", target=instance, player_id="p1"))
            finally:
                self.call("game.play.stop", target=instance)

    @unittest.skipUnless(os.getenv("B3D_SYNC_BLEND"), "需另提供燈塔 .blend 隔離驗收來源")
    def test_background_native_disconnect(self):
        from b3d import m8_blend
        source = self.root / "lighthouse.blend"
        copyfile(os.environ["B3D_SYNC_BLEND"], source)
        digest = assets.digest(source.read_bytes())
        params = {"workspace": str(self.root), "format": "blend", "allow_loss": True}
        if os.getenv("B3D_SYNC_BLENDER"):
            params["blender"] = os.environ["B3D_SYNC_BLENDER"]
        original = m8_blend.import_asset(source, params)
        native = assets.publish(self.folder, "beacon", original, source, params, None)
        revision = native["revision"]
        conn = self.call("game.blender.attach", revision, target="beacon", mode="background")
        self.assertNotEqual(Path(conn["working_copy"]), source)
        self.assertEqual(assets.digest(Path(conn["working_copy"]).read_bytes()), digest)
        lamp = next(key for key, row in conn["fields"].items() if row["name"] == "Beacon_Lamp")
        delta = [change(lamp, "position", [1, 2, 3])]
        cid = conn["connection_id"]
        self.conflict(self.call, "propose", revision, target="beacon", connection_id=cid, sequence=3,
                      changes=delta)
        proposed = self.call("propose", revision, "resend", target="beacon", connection_id=cid,
                             sequence=1, changes=delta)
        self.call("game.blender.detach", target="beacon", connection_id=cid)
        self.assertEqual(proposed, self.call("propose", revision, "resend", target="beacon",
                                            connection_id=cid, sequence=1, changes=delta))
        commit = self.call("commit", revision, target="beacon", proposal_id=proposed["proposal_id"])
        reopened = assets.read(self.folder, "beacon", commit["revision"])
        node = m8_blend.import_asset(Path(reopened["path"]), params)["nodes"][lamp]
        self.assertEqual(node["matrix"][3:12:4], [1, 2, 3])
        self.assertEqual(assets.digest(source.read_bytes()), digest)
        self.assertEqual(assets.digest(Path(native["path"]).read_bytes()), digest)
        self.trace.append(dict(before=digest, after=assets.digest(source.read_bytes()), lamp=lamp,
                               metadata=original["metadata"], source_map=native["source_map"],
                               reopened=reopened["source_digest"], position=node["matrix"][3:12:4]))
