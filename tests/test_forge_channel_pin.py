"""M4 使用者場景、批次工作及 Blender 參數的建置鎖。"""

from contextlib import closing
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from b3d import B3DError, collab, engine, store, studio, tasks


class EnginePinTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = store.init(self.root, "pin")["revision"]
        self.current = "stable-before"

    def require(self, expected=None):
        return dict(build_id=expected["build_id"] if expected else self.current,
                    version="4.5", mode="headless", engine_id="stable")

    def test_versioned_studio_uses_original_build_even_after_rollback(self):
        def render(scene, steps, directory, *, info, readonly, blend):
            if not readonly:
                (directory / "scene.blend").write_text(info["build_id"], encoding="utf-8")
            return dict(scene_id=scene, objects=[], results=[])

        with patch.object(engine, "_require", side_effect=self.require), \
                patch.object(studio, "run_blender", side_effect=render):
            before = studio.create(self.root, "Before")
            self.current = "candidate"
            candidate = studio.create(self.root, "After")
            old = studio.apply(self.root, "Before", [
                {"operation": "mesh.cube", "parameters": {"name": "Block", "size": 1}}])
            self.current = "stable-before"
            inspected = studio.apply(self.root, "After", [
                {"operation": "api.get", "parameters": {"name": "Block"}}])
        self.assertEqual(before["source"]["engine"]["build_id"], "stable-before")
        self.assertEqual(old["source"]["engine"], before["source"]["engine"])
        self.assertEqual(candidate["source"]["engine"]["build_id"], "candidate")
        self.assertEqual(inspected["source"]["engine"], candidate["source"]["engine"])
        self.assertEqual(candidate["revision"], inspected["revision"])

    def test_missing_pin_does_not_implicitly_rebind_imported_scene(self):
        with closing(store.connect(self.root)) as db:
            studio.ensure(db)
            relative = ".b3d/studio/" + "a" * 32
            directory = self.root / relative
            directory.mkdir(parents=True)
            blend = directory / "scene.blend"
            blend.write_bytes(b"unlocked")
            db.execute("INSERT INTO studio_versions VALUES (?,?,?,?,?)",
                       ("Missing", self.base, relative, "{}", engine._digest(blend)))
        with patch.object(studio, "run_blender") as runner, self.assertRaises(B3DError) as error:
            studio.apply(self.root, "Missing", [
                {"operation": "mesh.cube", "parameters": {"name": "Block", "size": 1}}])
        self.assertEqual(error.exception.code, "MISSING_DEPENDENCY")
        runner.assert_not_called()

    def test_queued_city_retains_frozen_engine(self):
        pin = self.require()
        with closing(store.connect(self.root)) as db:
            store.save_plan(db, dict(plan_id="p", world_id="w", world_revision=None,
                            base_revision=self.base, source={"nodes": []},
                            model={"engine": pin, "summary": {}, "tiles": []}))
        with patch.object(tasks, "_launch"):
            task_id = tasks.submit(self.root, "p", {"async": True})["task_id"]
        self.current = "candidate"
        with patch.object(engine, "_require", side_effect=self.require) as choose, \
                patch.object(engine, "_run", side_effect=B3DError("CANCELLED", "stop")) as run, \
                patch.object(engine, "workspace", wraps=engine.workspace) as workspace:
            tasks.run(self.root, task_id)
        workspace.assert_called_once_with(self.root)
        choose.assert_called_once_with(pin)
        self.assertEqual(run.call_args.args[0]["build_id"], pin["build_id"])

    def test_bootstrap_precedes_load_and_follows_exit_guard(self):
        blend = self.root / "base.blend"
        blend.touch()
        info = {"path": "blender.exe"}

        def observe(argv, **kwargs):
            self.assertLess(argv.index("--python-exit-code"), argv.index("extension.py"))
            self.assertLess(argv.index("extension.py"), argv.index(blend.resolve()))
            self.assertLess(argv.index(blend.resolve()), argv.index(studio._SCRIPT))
            Path(argv[-1]).write_text(json.dumps({"ok": True}), encoding="utf-8")
            return SimpleNamespace(returncode=0)

        with patch.object(engine, "bootstrap", return_value=["--python", "extension.py"]), \
                patch.object(engine, "verify") as verify, \
                patch.object(studio.subprocess, "run", side_effect=observe):
            studio.run_blender("Test", [], self.root, blend=blend, readonly=True, info=info)
        verify.assert_called_once_with(info)

    def test_collaboration_keeps_source_build_and_checks_before_launch(self):
        blend = self.root / "source.blend"
        blend.touch()
        expected = self.require()
        state = dict(scene_id="City", blend=str(blend), revision=self.base, world_revision="w",
                     engine=expected, fields={}, conflicts=[])
        self.current = "candidate"
        record = dict(expected, path="old.exe", bootstrap="old.py")
        error = B3DError("REVISION_CONFLICT", "Changed source")
        with patch.object(engine, "_require", return_value=record) as require, \
                patch.object(engine, "verify", side_effect=error) as verify, \
                patch.object(collab.subprocess, "Popen") as launch, self.assertRaises(B3DError):
            collab._start(self.root, "City", "designer", "gui", None, state=state)
        require.assert_called_once_with(expected)
        verify.assert_called_once_with(record)
        launch.assert_not_called()
