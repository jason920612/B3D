from pathlib import Path
import tempfile
import unittest

from b3d import B3DError, store, tools


class ToolEntryTest(unittest.TestCase):
    def test_template_and_replay_across_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store.init(root, "factory")

            def call(action, target=None, **parameters):
                return tools.dispatch(root, {"operation": "tool." + action, "parameters": parameters,
                                             "targets": [target] if target else []})

            package = str(root / "tiles")
            spec = "example.tile"
            call("create", spec, path=package)
            with self.assertRaises(B3DError):
                call("create", spec, path=package)
            self.assertEqual(call("test", file=package)["tests"][0]["area"], 4)
            digest = call("build", file=package)["digest"]
            self.assertEqual(call("register", file=package)["digest"], digest)
            call("install", spec)
            original = call("run", spec, input={"size": 3})
            self.assertEqual(original["mesh"]["area"], 9)
            run_id = call("history")["items"][0]["run_id"]
            self.assertEqual(call("replay", run_id)["mesh"], original["mesh"])
