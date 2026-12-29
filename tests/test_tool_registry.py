import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from b3d import B3DError, store
from b3d import tool_registry as registry


def package(name="city.road-surface", version="1.2.0", deps=None, extra=()):
    path = Path(__file__).resolve().parents[1] / "examples/tools/road/manifest.json"
    manifest = json.loads(path.read_text("utf-8"))
    manifest.update(id=name, version=version)
    manifest["requires"]["packages"] = deps or {}
    manifest["permissions"].extend(extra)
    return manifest


class ToolRegistryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.initial = store.init(self.root, "registry")["revision"]

    def blocked(self, code, func, *args, **kwargs):
        with self.assertRaises(B3DError) as error:
            func(self.root, *args, **kwargs)
        self.assertEqual(error.exception.code, code)
        return error.exception.details

    def test_immutable_and_search(self):
        self.assertEqual(registry.search(self.root), {"revision": self.initial, "items": []})
        first = registry.register(self.root, package(), base_revision=self.initial)
        self.blocked("REVISION_CONFLICT", registry.register, package(version="2.0.0"),
                     base_revision=self.initial)
        again = registry.register(self.root, package())
        self.assertEqual(first["revision"], again["revision"])
        self.assertFalse(again["created"])
        self.blocked("REVISION_CONFLICT", registry.register, dict(package(), description="改寫"))
        self.blocked("NOT_FOUND", registry.resolve, first["spec"])
        registry.install(self.root, first["spec"])
        found = registry.search(self.root, "路面")["items"]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["active"])
        self.assertEqual(found[0]["digest"], first["digest"])

    def test_upgrade_then_restore_preserves_snapshots(self):
        old = registry.register(self.root, package())
        lock = registry.install(self.root, old["id"])["lock"]
        new = registry.register(self.root, package(version="2.0.0"))
        self.blocked("REVISION_CONFLICT", registry.install, new["spec"],
                     base_revision=old["revision"])
        registry.install(self.root, new["spec"], base_revision=new["revision"])
        before = registry.pinned(self.root, old["spec"], old["digest"],
                                 lock_digest=lock["digest"])
        self.assertFalse(before["active"])
        self.assertEqual(before["lock"], lock)
        self.blocked("REVISION_CONFLICT", registry.pinned, old["spec"], old["digest"],
                     lock_digest="different")
        self.assertEqual(registry.resolve(self.root, old["id"])["digest"], new["digest"])
        registry.install(self.root, old["spec"])
        self.assertEqual(registry.resolve(self.root, old["id"])["lock"], lock)

    def test_dependency_denial_and_planning_do_not_mutate(self):
        old = registry.register(self.root, package())
        registry.install(self.root, old["spec"])
        other = registry.register(self.root, package("city.helper", extra=["network"]))
        new = registry.register(self.root, package(version="2.0.0", deps={"city.helper": "1.2.0"}))
        candidate = registry.install(self.root, new["spec"], plan=True)
        self.assertEqual(candidate["denied"], ["network"])
        self.assertEqual(candidate["lock"]["packages"][other["id"]]["digest"], other["digest"])
        self.blocked("PERMISSION_DENIED", registry.install, new["spec"])
        self.blocked("PERMISSION_DENIED", registry.resolve, new["spec"])
        self.blocked("PERMISSION_DENIED", registry.pinned, new["spec"], new["digest"])
        active = registry.resolve(self.root, old["id"])
        self.assertEqual(active["spec"], old["spec"])
        self.assertEqual(active["revision"], new["revision"])

    def test_missing_cycle_and_conflicting_versions(self):
        a = registry.register(self.root, package("x.a", deps={"x.b": "1.2.0"}))
        self.blocked("MISSING_DEPENDENCY", registry.install, a["id"])
        b = registry.register(self.root, package("x.b", deps={"x.a": "1.2.0"}))
        path = self.blocked("INVALID_ARGUMENT", registry.install, a["id"])["path"]
        self.assertEqual(path, [a["spec"], b["spec"], a["spec"]])
        registry.register(self.root, package("x.x"))
        registry.register(self.root, package("x.x", version="2.0.0"))
        registry.register(self.root, package("x.y", deps={"x.x": "1.2.0"}))
        z = registry.register(self.root, package("x.z", deps={"x.x": "2.0.0", "x.y": "1.2.0"}))
        self.blocked("REVISION_CONFLICT", registry.install, z["id"])

    def test_altered_dependency_detected_before_use(self):
        registry.register(self.root, package("x.helper"))
        main = registry.register(self.root, package(deps={"x.helper": "1.2.0"}))
        registry.install(self.root, main["id"])
        with closing(store.connect(self.root)) as db:
            db.execute("UPDATE tool_packages SET manifest='{}' WHERE id='x.helper'")
        self.blocked("REVISION_CONFLICT", registry.resolve, main["id"])

    def test_portable_verification_respects_callers_transaction(self):
        tool = registry.register(self.root, package())
        registry.install(self.root, tool["id"])
        with closing(store.connect(self.root)) as db:
            with self.assertRaises(B3DError), store.transaction(db):
                registry.ensure_schema(db)
                registry.verify(db)
                db.execute("UPDATE tool_active SET lock_json='{}'")
                registry.verify(db)
        self.assertTrue(registry.resolve(self.root, tool["id"])["active"])
