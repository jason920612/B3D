"""驗證服務邊界。使用真實規劃器與工作空間，隔離 Blender 執行。"""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError, core, store


CITY = Path(__file__).resolve().parents[1] / "examples" / "city" / "world.json"
PROBE = {"engine_id": "official", "available": True, "build_id": "test"}


class CoreTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.root = Path(root)
        self.enterContext(patch("b3d.engine.probe", return_value=PROBE))
        self.call("workspace.init", target=None, name="demo", path=root)

    def call(self, operation, *, target="city", base=None, **params):
        req = {"workspace": str(self.root), "operation": operation, "parameters": params}
        if target:
            req["targets"] = [target]
        if base:
            req["base_revision"] = base
        return core.dispatch(req)

    def publish(self, result):
        with closing(store.connect(self.root)) as db, store.transaction(db):
            plan = store.plan(db, result["plan_id"])
            store.publish(db, plan, {"blend": "test.blend", "preview": "test.png"})

    def test_frozen_source_and_persisted_overrides(self):
        source = self.root / "copy.json"
        source.write_bytes(CITY.read_bytes())
        first = self.call("world.plan", file=str(source))
        source.write_text("{}", encoding="utf-8")
        self.assertEqual([], self.call("world.list", target=None)["items"])
        self.publish(first)
        before = self.call("inspect")
        self.assertEqual(PROBE, before["engine"])
        self.assertEqual(10, len(before["buildings"]))
        self.assertEqual("blue", before["buildings"][0]["facade"])
        second = self.call("world.plan", set={"population": 1200})
        self.assertEqual(before["world_revision"], second["world_revision"])
        self.assertEqual(before, self.call("inspect"))
        self.publish(second)
        after = self.call("inspect")
        self.assertEqual(12, after["summary"]["buildings"])
        self.assertEqual(before["buildings"], after["buildings"][:10])
        self.assertEqual(1200, after["parameters"]["population"])
        self.assertEqual(after["revision"], self.call("world.list", target=None)["revision"])
        conflict = self.call("world.plan", set={"population": 0})
        self.assertTrue(conflict["conflicts"])
        with patch("b3d.tasks.submit") as submit, self.assertRaises(B3DError) as error:
            self.call("world.build", plan_id=conflict["plan_id"])
        self.assertEqual("REVISION_CONFLICT", error.exception.code)
        submit.assert_not_called()
        self.assertEqual(after, self.call("inspect"))

    def test_inspect_after_another_world_publishes(self):
        self.publish(self.call("world.plan", file=str(CITY)))
        initial = self.call("inspect")
        other = json.loads(CITY.read_text(encoding="utf-8"))
        other.update(id="other", overrides=[])
        path = self.root / "other.json"
        path.write_text(json.dumps(other), encoding="utf-8")
        self.publish(self.call("world.plan", target="other", file=str(path)))

        current = self.call("inspect")
        self.assertNotEqual(initial["revision"], current["revision"])
        self.assertEqual(self.call("inspect", target="other")["revision"], current["revision"])
        self.assertEqual(initial["revision"], current["source_revision"])
        self.assertEqual(initial["world_revision"], current["world_revision"])
        plan = self.call("world.plan", base=current["revision"], set={"population": 1200})
        self.assertEqual(current["revision"], plan["base_revision"])
        self.assertEqual(initial["world_revision"], plan["world_revision"])

    def test_plan_is_bound_to_world_and_explicit_base(self):
        plan = self.call("world.plan", file=str(CITY))
        with patch("b3d.tasks.submit") as submit:
            for target, base, code in (("other", None, "INVALID_ARGUMENT"),
                                       ("city", "stale", "REVISION_CONFLICT")):
                with self.assertRaises(B3DError) as error:
                    self.call("world.build", target=target, base=base, plan_id=plan["plan_id"])
                self.assertEqual(code, error.exception.code)
            submit.assert_not_called()
            self.call("world.build", base=plan["base_revision"], plan_id=plan["plan_id"])
            submit.assert_called_once_with(self.root.resolve(), plan["plan_id"], {})

    def test_invalid_inputs_rejected_before_plan(self):
        source = self.root / "broken.json"
        for body in ('{"id":"city","id":"city"}', '{"id":"city","seed":1e999}',
                     '{"id":"city","seed":NaN}', json.dumps({"id": "other"})):
            source.write_text(body, encoding="utf-8")
            with self.assertRaises(B3DError) as error:
                self.call("world.plan", file=str(source))
            self.assertEqual("INVALID_ARGUMENT", error.exception.code)
        with self.assertRaises(B3DError) as error:
            self.call("world.plan", file=str(CITY), base="stale")
        self.assertEqual("REVISION_CONFLICT", error.exception.code)

    def prepare_world(self, name):
        source = json.loads(CITY.read_text(encoding="utf-8"))
        source.update(id=name, overrides=[])
        path = self.root / "world.json"
        path.write_text(json.dumps(source), encoding="utf-8")
        return self.call("world.plan", target=name, file=str(path))

    def test_multi_world_paging_preserves_old_snapshot(self):
        for name in ("alpha", "gamma"):
            self.publish(self.prepare_world(name))
        req = {"workspace": str(self.root), "operation": "world.list", "parameters": {},
               "options": {"limit": 1}}
        first = core.dispatch(req)
        self.assertEqual(first["items"][0]["world_id"], "alpha")
        self.publish(self.prepare_world("beta"))
        self.publish(self.call("world.plan", target="gamma", set={"population": 1200}))
        req["options"]["cursor"] = first["next_cursor"]
        last = core.dispatch(req)
        self.assertEqual(last["revision"], first["revision"])
        self.assertEqual(last["items"][0]["world_id"], "gamma")
        self.assertEqual(last["items"][0]["summary"]["residents"], 1000)
        self.assertIsNone(last["next_cursor"])
        req.update(operation="inspect", targets=["gamma", "alpha"])
        with self.assertRaises(B3DError):
            core.dispatch(req)
        req["options"] = {"limit": 1}
        page = core.dispatch(req)
        self.assertEqual(page["items"][0]["parameters"]["population"], 1200)
        self.publish(self.call("world.plan", target="alpha", set={"population": 1100}))
        req["options"]["cursor"] = page["next_cursor"]
        self.assertEqual(core.dispatch(req)["items"][0]["parameters"]["population"], 1000)
        self.assertEqual(len(self.call("inspect", target="*")["items"]), 3)

    def test_inspect_building_cursor_locked(self):
        self.publish(self.call("world.plan", file=str(CITY)))
        req = {"workspace": str(self.root), "operation": "inspect", "parameters": {},
               "targets": ["city"], "options": {"limit": 6}}
        page = core.dispatch(req)
        self.publish(self.call("world.plan", set={"population": 1200}))
        req["options"]["cursor"] = page["next_cursor"]
        last = core.dispatch(req)
        self.assertEqual(len(last["buildings"]), 4)
        self.assertEqual(last["world_revision"], page["world_revision"])
        self.assertIsNone(last["next_cursor"])

    def test_multi_world_build_plan_pairs(self):
        plans = [self.prepare_world(name)["plan_id"] for name in ("alpha", "beta")]
        request = {"workspace": str(self.root), "targets": ["alpha", "beta"],
                   "operation": "world.build", "parameters": {"plan_ids": plans},
                   "options": {"async": True, "atomic": True}}
        with patch("b3d.batch.dispatch", return_value={"task_id": "demo"}) as submit:
            self.assertEqual(core.dispatch(request)["task_id"], "demo")
            normalized = submit.call_args.args[1]
            self.assertEqual(normalized["options"], request["options"])
            self.assertEqual(normalized["operation"], "batch.run")
            steps = normalized["parameters"]["steps"]
            self.assertEqual([s["parameters"]["plan_id"] for s in steps], plans)
            with self.assertRaises(B3DError):
                core.dispatch({**request, "base_revision": "stale"})
            self.assertEqual(submit.call_count, 1)
        with self.assertRaises(B3DError) as err:
            core.dispatch({**request, "targets": ["beta", "alpha"]})
        self.assertEqual(err.exception.code, "INVALID_ARGUMENT")

    def test_inspect_and_capture_follow_collaboration_at_requested_version(self):
        self.publish(self.call("world.plan", file=str(CITY)))
        before = self.call("inspect")
        scene = before["scene_id"]
        obj = before["buildings"][0]["id"]
        self.assertEqual(before["layer"], "base")
        req = {"workspace": str(self.root), "operation": "inspect", "parameters": {},
               "targets": ["city"], "options": {"limit": 6}}
        page = core.dispatch(req)
        change = self.call("collab.edit", target=scene, actor="A", base=before["revision"],
                           object=obj, field="scale", value=1.5)
        req["options"]["cursor"] = page["next_cursor"]
        self.assertEqual(core.dispatch(req)["layer"], "base")
        self.publish(self.call("world.plan", set={"population": 1200}))
        latest = self.call("inspect")
        self.assertEqual(latest["artifact_layer"], "base")
        self.assertEqual(latest["layer"], "collaboration")
        self.assertEqual(latest["collaboration"]["fields"][obj], {"scale": 1.5})
        self.assertEqual(latest["collaboration"]["last_edit_revision"], change["revision"])
        item = self.call("world.list", target=None)["items"][0]
        self.assertEqual(item["collaboration"]["override_count"], 1)
        with patch("b3d.collab.capture", return_value={"layer":"collaboration"}) as capture:
            self.assertEqual(self.call("view.capture", target=scene)["layer"], "collaboration")
            capture.assert_called_once()

    def test_native_capture_does_not_fall_back_to_city_with_same_name(self):
        # 世界 city 的場景 ID 為 city_main，通用場景 city 必須獨立取景。
        self.publish(self.call("world.plan", file=str(CITY)))
        with patch("b3d.native.dispatch", return_value={"path": "studio.png"}) as native:
            shot = self.call("view.capture", target="city", angle="front")
            self.assertEqual("studio.png", shot["path"])
            self.assertEqual(["city"], native.call_args.args[1]["targets"])
            self.assertEqual("front", native.call_args.args[1]["parameters"]["angle"])
            with self.assertRaises(B3DError) as exc:
                self.call("view.capture", target="missing_main")
            self.assertEqual("NOT_FOUND", exc.exception.code)
            native.assert_called_once()

    def test_m3_tool_and_simulation_do_not_invalidate_unrelated_city(self):
        plan = self.call("world.plan", file=str(CITY))
        examples = CITY.parents[1]
        tool = self.call("tool.register", target=None,
                         file=str(examples / "tools" / "road" / "manifest.json"))
        self.assertNotEqual(plan["base_revision"], tool["revision"])
        enabled = self.call("tool.install", target=tool["spec"], base=tool["revision"])
        self.assertNotEqual(tool["revision"], enabled["revision"])
        run = self.call("sim.run", target=None, workers=1,
                        file=str(examples / "simulation" / "bounce.json"))
        self.assertEqual(enabled["revision"], self.call("world.list", target=None)["revision"])
        self.publish(plan)
        scene = self.call("inspect")
        self.assertEqual(1000, scene["summary"]["residents"])
        with closing(store.connect(self.root)) as db:
            parent = db.execute("SELECT parent FROM revisions WHERE revision=?",
                                (scene["revision"],)).fetchone()[0]
            self.assertEqual(enabled["revision"], parent)
        self.assertEqual(run["digest"], self.call("sim.inspect", target=None,
                                                  run_id=run["run_id"])["digest"])
