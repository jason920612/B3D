"""M20 讀取式核對。實際產品測試只在本機保留完整 QA 資料時執行。"""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import m20_readiness as ready


ROOT = Path(__file__).resolve().parents[1]
FOUND = ROOT / ".runtime/m20/foundry"
REPORT = ROOT / "docs/game/M20_FOUNDRY.json"
MACHINES = ROOT / "docs/game/M20_MACHINE_FOUNDRY"
PIN = "580a811be46112e1e2f9d976a82a820496038710fe2910d228439f7ec9f7b99c"
PINS = {"windows-x64": "303550c8b4d281173efb67d4ddc2fe0cd47728189f39da4a3c0bbb482dd60a4c",
        "linux-x64": "99ae9d6b03eeb656f451a0e46a424ce8ae595c022d4a229a08e7209c41d23cea"}
MACHINE_INPUTS = {p: (MACHINES / (p + ".json"), pin) for p, pin in PINS.items()}


def save(path, d):
    body = json.dumps(d).encode()
    path.write_bytes(body)
    return path, sha256(body).hexdigest()


class InventoryChecks(unittest.TestCase):
    def setUp(self):
        report = json.loads(REPORT.read_bytes())
        self.rid = report["release_id"]
        self.index = report["evidence_sha256"]["packages/index.json"]

    def test_inventory_does_not_certify_machine(self):
        for platform, given in MACHINE_INPUTS.items():
            row = ready.inventory(platform, given, self.rid, self.index)
            self.assertEqual(row["status"], "measured")
            self.assertFalse(row["clean_host_verified"])
            self.assertFalse(row["independent_host_verified"])
            self.assertIn("shared_host", row["reasons"])
            self.assertIn("inventory_not_attested_by_run", row["reasons"])

    def test_missing_wrong_machine_or_spurious_attestation(self):
        def check(provided):
            return ready.inventory("linux-x64", provided, self.rid, self.index)
        self.assertEqual(check(None)["status"], "missing")
        self.assertEqual(check(MACHINE_INPUTS["windows-x64"])["status"], "mismatch")
        path, pin = MACHINE_INPUTS["linux-x64"]
        self.assertEqual(check((path, "0"*64))["reasons"], ["digest_mismatch"])
        data = json.loads(path.read_bytes())
        with TemporaryDirectory() as tmp:
            for bad in (dict(platform="windows-x64"), dict(release_id="0"*64), dict(index_sha256="a"*64),
                        dict(clean_host_verified=True), dict(stable=True), dict(external_distribution=True),
                        dict(gpu={**data["gpu"], "hardware_backend_verified": True}),
                        dict(storage={**data["storage"], "available_bytes": -1}),
                        dict(environment="native"), dict(shared_host=False)):
                with self.subTest(field=next(iter(bad))):
                    self.assertEqual(check(save(Path(tmp)/"machine.json", {**data, **bad}))["status"], "mismatch")

    def test_index_matrix_cannot_shrink(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"packages").mkdir()
            index = dict(external_distribution=False, packages=[dict(product="sdk", platform="windows-x64")])
            index["release_id"] = ready.m20.digest(index)
            _, pin = save(root/"packages/index.json", index)
            path, digest = save(root/"qa.json", dict(release_id=index["release_id"], external_distribution=False,
                                                     evidence_sha256={"packages/index.json": pin}))
            with self.assertRaisesRegex(ValueError, "product_matrix"):
                ready.evaluate(root, path, digest, {})

    def test_wrong_manifest_pin_fails_before_copy(self):
        with self.assertRaisesRegex(ValueError, "digest_mismatch"):
            ready.evaluate(FOUND, REPORT, "0"*64, {})


class BackendChecks(unittest.TestCase):
    def setUp(self):
        self.device = dict(name="llvmpipe", api="1.3.100", available=True, backend="vulkan", device_type=4)
        self.trace = dict(checks={"vulkan_" + k: True for k in (
            "replay", "window", "opened_replay", "device", "capture", "shaders")},
            runs=dict(vulkan=dict(code=0, result=dict(renderer=dict(backend="vulkan", device=self.device)))))
        renderer = dict(device=self.device, backend="vulkan", frames=50, fallbacks=[], capture=dict(backend="vulkan"))
        self.run = dict(code=0, tick=5207, renderer=renderer, digest="mission")
        self.route = dict(runs={"vulkan": self.run, "vulkan-restore": dict(self.run)})

    def check(self):
        return ready.graphics_route(self.route, self.trace, "vulkan", "mission", dict(graphics=["RTX 4060"]))

    def test_software_even_when_gpu_visible(self):
        result = self.check()
        self.assertEqual(result["kind"], "software")
        self.assertFalse(result["adapter_name_observed"])

    def test_device_switch_and_wrong_api(self):
        self.device["api"] = "1.2.0"
        with self.assertRaisesRegex(ValueError, "vulkan_version"):
            self.check()
        self.device["api"] = "1.4.0"
        self.trace["runs"]["vulkan"]["result"]["renderer"]["device"] = dict(self.device, name="other")
        with self.assertRaisesRegex(ValueError, "traced_device_mismatch"):
            self.check()

    def test_restore_and_fallback_rejected(self):
        self.run["renderer"]["fallbacks"] = ["software"]
        with self.assertRaisesRegex(ValueError, "route_result"):
            self.check()
        self.run["renderer"]["fallbacks"] = []
        self.route["runs"]["vulkan-restore"]["digest"] = "different"
        with self.assertRaisesRegex(ValueError, "route_result"):
            self.check()

    def test_editor_route_requires_package_and_backend(self):
        cell = dict(platform="windows-x64", artifact_id="a", build_id="b", manifest_digest="m")
        routes = {backend: dict(status="unverified") for backend in ("d3d12", "vulkan")}
        ready.editor_routes(None, cell, routes, {})
        self.assertTrue(all(g["status"] == "unverified" for g in routes.values()))
        sample = dict(backend="d3d12", api="D3D12", hardware=True, device="GPU", driver="1", frames=2, passed=True)
        data = {**cell, "routes": {"d3d12": sample}}
        extra = dict(editors={"windows-x64": data})
        ready.editor_routes(extra, cell, routes, {})
        self.assertEqual(routes["d3d12"]["kind"], "hardware")
        self.assertEqual(routes["vulkan"]["status"], "unverified")
        sample["device"] = "WARP"
        with self.assertRaisesRegex(ValueError, "editor_software_device"):
            ready.editor_routes(extra, cell, routes, {})
        data["artifact_id"] = "b"
        with self.assertRaisesRegex(ValueError, "editor_package_mismatch"):
            ready.editor_routes(extra, cell, routes, {})


@unittest.skipUnless((FOUND/"packages/index.json").is_file(), "No archived Foundry QA tree")
class PackagedChecks(unittest.TestCase):
    def test_packaged_foundry_and_missing_sdk(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            index, summary, qa = ready.copy_bundle(FOUND, root, REPORT, PIN)
            self.assertTrue(qa["complete"])
            inventory = {p: ready.inventory(p, given, index["release_id"], qa["index_sha256"])
                         for p, given in MACHINE_INPUTS.items()}
            cells = [ready.inspect_cell(root, summary, item, inventory[item["platform"]]) for item in qa["items"]]
            self.assertEqual(sum(c["local_evidence"] == "local" for c in cells), 8)
            self.assertTrue(all(c["independent_machine"] == "unverified" for c in cells))
            self.assertEqual(sum(g.get("kind") == "hardware" for c in cells for g in c["graphics"].values()), 2)
            (root/"sdk-linux/report.json").unlink()
            result = ready.evidence.verify(root, index, PIN)
            self.assertFalse(result["complete"])
            issues = [i for i in result["items"] if i["machine"] != "local"]
            self.assertEqual(len(issues), 1)
            failed = ready.inspect_cell(root, summary, issues[0], inventory["linux-x64"])
            self.assertEqual(failed["local_evidence"], "missing")
            self.assertEqual(failed["capabilities"]["develop"], "unverified")
            self.assertIn("local_evidence_missing", failed["blockers"])

    @unittest.skipUnless((FOUND/"lamp-gpu/report.json").is_file(), "No supplemental editor evidence")
    def test_editor_playback_does_not_qualify_a_clean_host(self):
        pin = "5fa1c6a43fcb67707f444e14098cc9d553fd1f58f6d2b2ac00d552edbd0ae413"
        data = ready.evaluate(FOUND, REPORT, PIN, MACHINE_INPUTS, (FOUND/"lamp-gpu", pin))
        self.assertTrue(data["checks"]["local_workflows_complete"])
        self.assertEqual(data["checks"]["hardware_graphics_observed"], 4)
        self.assertEqual(data["checks"]["independent_cells"], 0)
        self.assertEqual({(r["platform"], r["product"], r["backend"], r["reason"])
                          for r in data["hardware_graphics_gaps"]},
                         {("linux-x64", p, "vulkan", "software_renderer") for p in ("player", "editor")})
        for p in ("player", "editor"):
            self.assertIn(f"hardware_graphics_unverified:linux-x64/{p}/vulkan", data["blockers"])
        self.assertFalse(data["stable"] or data["clean_host_verified"] or data["external_distribution"])
        for item in data["items"]:
            if item["product"] == "editor":
                self.assertIn("interactive_editor_viewport_unverified", item["blockers"])
                self.assertTrue(all(r["scope"] == "editor_playback" for r in item["graphics"].values()))
        expected = json.loads((ROOT/"docs/game/M20_FOUNDRY_READINESS_GPU.json").read_bytes())
        self.assertEqual(data, expected)


if __name__ == "__main__":
    unittest.main()
