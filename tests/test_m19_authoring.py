"""離線來源套件邊界。用小型封存檔測試，毋須編譯或下載。"""
import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

from scripts import m19_authoring as kit, m19_delivery


class AuthoringScopeTests(unittest.TestCase):
    def test_linux_cpu_lighting_sources_are_closed_and_read_only(self):
        import re
        from b3d import m19source
        tree = m19source.source_tree(["lighting"])
        self.assertFalse(kit.RENDER.intersection(m19source.source_tree(["physics"])))
        cmake = tree["game/linux/CMakeLists.txt"].decode()
        pending = set(re.findall(r"\.\./(render/[\w.]+\.cpp)\b", cmake))
        self.assertIn("render/dispatch.cpp", pending)
        seen = set()
        while pending:
            name = pending.pop()
            seen.add(name)
            key = "game/" + name
            self.assertIn(key, tree.keys())
            self.assertFalse(m19source.editable(tree, key))
            for header in re.findall(r'^\s*#include "([^"]+)"', tree[key].decode(), re.M):
                game = m19source.ROOT / "game"
                path = (game / name).parent.joinpath(header).resolve()
                if not path.is_file() or not path.is_relative_to(game / "render"):
                    continue
                relative = path.relative_to(game).as_posix()
                if relative not in seen:
                    pending.add(relative)
        self.assertEqual({"game/" + name for name in seen}, kit.RENDER)

    def test_matches_research_cli_inputs(self):
        from b3d import m19source

        required = set()
        for modules in (["memory"], ["trial"], ["core"], m19source.DEFAULT, list(m19source.MODULE_FILES)):
            required.update(m19source.source_tree(modules))
        game = m19source.ROOT / "game"
        packaged = set(kit.EXTRA)
        for path in game.rglob("*"):
            name = path.relative_to(m19source.ROOT).as_posix()
            if path.is_file() and kit.allowed(name):
                packaged.add(name)
        self.assertEqual(packaged, required)
        self.assertFalse(any(name.startswith("tests/test_m14_") for name in packaged))
        self.assertNotIn("game/editor/demo.cpp", packaged)

    def test_only_module_aware_editors_include_the_complete_set(self):
        from b3d import m19source
        tree = m19source.source_tree(list(m19source.MODULE_FILES))
        tree.update(m19source.source_tree(m19source.DEFAULT))
        manifest = {name: kit.digest(data) for name, data in tree.items()}
        legacy = kit.sources(m19source.ROOT, manifest)
        self.assertFalse(kit.EXPANDED.intersection(legacy))
        manifest[kit.MODULE_CLI] = kit.digest((m19source.ROOT / kit.MODULE_CLI).read_bytes())
        current = kit.sources(m19source.ROOT, manifest)
        self.assertEqual(current.keys() - legacy.keys(), kit.EXPANDED)
        self.assertTrue(m19source.MODULE_EDIT <= current.keys())
        for key in kit.EXPANDED:
            with self.assertRaisesRegex(ValueError, "MISSING_MODULE_INPUTS"):
                kit.sources(m19source.ROOT, {k: v for k, v in manifest.items() if k != key})


    def test_network_module_is_complete_or_absent(self):
        from b3d import m19source
        tree = m19source.source_tree(["network"])
        network = {key for key in tree if key.startswith("game/network/")}
        self.assertEqual(network, kit.NETWORK)
        tree.update(m19source.source_tree(m19source.DEFAULT))
        manifest = {name: kit.digest(data) for name, data in tree.items()}
        current = kit.sources(m19source.ROOT, manifest)
        self.assertTrue(network <= current.keys())
        self.assertFalse(m19source.editable(tree, kit.PLAYER_LINK))
        legacy = {name: sha for name, sha in manifest.items() if name not in kit.LIVE | {kit.PLAYER_LINK}}
        self.assertFalse(network & kit.sources(m19source.ROOT, legacy).keys())
        for key in network:
            with self.assertRaisesRegex(ValueError, "MISSING_NETWORK_INPUTS"):
                kit.sources(m19source.ROOT, {k: v for k, v in manifest.items() if k != key})
        with self.assertRaisesRegex(ValueError, "MISSING_NETWORK_INPUTS"):
            kit.sources(m19source.ROOT, {k: v for k, v in manifest.items() if k not in kit.LIVE})

    def test_player_link_does_not_backfill_older_network_sources(self):
        old = {key: b"old source" for key in kit.STREAM_NETWORK}
        kit.check_network(old)
        with self.assertRaisesRegex(ValueError, "NETWORK_VERSION_MISMATCH"):
            kit.check_network(old | {kit.PLAYER_LINK: b"header"})
        for key in ("game/network/transport.cpp", "game/network/module.cpp"):
            with self.assertRaisesRegex(ValueError, "MISSING_NETWORK_INPUTS"):
                kit.check_network(old | {key: b'#include "player_link.hpp"'})


def encoded(data):
    return json.dumps(data, sort_keys=True).encode()


def zipped(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return output.getvalue()


def tarred(files):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return output.getvalue()


class AuthoringTests(unittest.TestCase):
    def setUp(self):
        self.make_kit()

    def make_kit(self, expanded=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.args = a = argparse.Namespace(index=root / "index.json", snapshot=root / "snapshot.json",
                                           output=root / "source.zip", platform="windows-x64",
                                           destination=root / "開發 測試")
        editor = {name: b"raise AssertionError()" for name in kit.RESEARCH_CLI}
        editor["game/editor/sample.gltf"] = b"sample"
        source = {name: b"test" for name in kit.REQUIRED}
        for module in ("assets", "physics", "play"):
            source[f"game/{module}/module.cmake"] = b"module"
        if expanded:
            editor[kit.MODULE_CLI] = b"raise AssertionError()"
            source.update({name: b"module" for name in kit.EXPANDED | kit.NETWORK})
            source["game/network/module.cpp"] = b'#include "player_link.hpp"'
        source.update(editor)
        source["game/editor/demo.cpp"] = b"excluded"
        for name, data in source.items():
            path = root / "source" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        a.snapshot.write_bytes(encoded({name: kit.digest(data) for name, data in source.items()}))
        a.snapshot_sha256 = kit.digest(a.snapshot.read_bytes())
        packages = []
        for platform in kit.PLATFORMS:
            win = platform == "windows-x64"
            suffix = ".exe" if win else ""
            filename = "b3d-editor-" + platform + (".zip" if win else ".tar.gz")
            files = editor | {".runtime/game/build/b3d-game.exe": b"game",
                              ".runtime/game/build/b3d-island" + suffix: b"island"}
            if win:
                files["b3d-editor.exe"] = b"editor"
            header = dict(platform=platform, product="editor", build_id=platform)
            files["manifest.json"] = encoded(dict(plan_id="plan", **header, files=[
                dict(path=name, sha256=kit.digest(data), mode=0o644) for name, data in files.items()]))
            data = zipped(files) if win else tarred(files)
            (root / filename).write_bytes(data)
            packages.append(dict(**header, filename=filename, artifact_id=kit.digest(data),
                                 manifest_digest=kit.digest(files["manifest.json"])))
            build = root / platform.split("-")[0]
            build.mkdir()
            (build / "compiled.json").write_bytes(encoded(dict(snapshot_sha256=a.snapshot_sha256,
                binaries={"b3d-game" + suffix: kit.digest(b"game"), "b3d-island" + suffix: kit.digest(b"island"),
                          "b3d-editor.exe": kit.digest(b"editor")})))
        a.index.write_bytes(encoded(dict(release_id="a" * 64, plan_id="plan", packages=packages)))
        a.index_sha256 = kit.digest(a.index.read_bytes())
        a.bundle = a.output
        a.bundle_sha256 = kit.pack(a)["bundle_sha256"]

    def test_capabilities_distinguish_catalog_and_verified_bundle(self):
        from b3d import m19source
        def inspect(*args, error=None):
            run = subprocess.run([sys.executable, "-I", "-B", kit.__file__, "capabilities", *args],
                                 capture_output=True, check=False)
            row = json.loads(run.stdout)
            if error:
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(error, row["error"])
                return
            self.assertEqual(run.returncode, 0, row)
            return row["result"]

        catalog = inspect()
        self.assertNotIn("bundle", catalog)
        self.assertEqual(catalog["native_modules"], list(m19source.MODULE_FILES))
        self.assertEqual(catalog["modules"][-1], m19source.DEFAULT)
        optional = {row["name"]: row for row in catalog["optional_modules"]}
        self.assertEqual(set(optional), {"network", *kit.MODULE_INPUTS})
        self.assertEqual(optional["network"]["requires"], sorted(kit.LIVE))
        for name in kit.MODULE_INPUTS:
            self.assertEqual(optional[name]["requires_editor"], [kit.MODULE_CLI])
        a = self.args
        inspect("--bundle", a.bundle, error="BUNDLE_AND_DIGEST_REQUIRED")
        inspect("--bundle-sha256", a.bundle_sha256, error="BUNDLE_AND_DIGEST_REQUIRED")
        inspect("--bundle", a.bundle, "--bundle-sha256", "0" * 64, error="SHA256_MISMATCH")
        old = inspect("--bundle", a.bundle, "--bundle-sha256", a.bundle_sha256)["bundle"]
        self.assertEqual(old["native_modules"], ["assets", "physics", "play"])
        self.assertFalse(old["player_link_header"])
        self.make_kit(expanded=True)
        a = self.args
        new = inspect("--bundle", a.bundle, "--bundle-sha256", a.bundle_sha256)["bundle"]
        self.assertEqual(new["native_modules"], catalog["native_modules"])
        self.assertTrue(new["player_link_header"])
        self.assertFalse(new["compiled"] or new["editor_verified"] or a.destination.exists())
        content = kit.archive(a.bundle.read_bytes())
        content["source/" + kit.PLAYER_LINK] = b"different"
        a.bundle.write_bytes(zipped(content))
        inspect("--bundle", a.bundle, "--bundle-sha256", kit.digest(a.bundle.read_bytes()),
                error="SOURCE_CONTENT_MISMATCH")

    def test_module_kit_requires_matching_editor_and_complete_source(self):
        a = self.args
        bundle = kit.archive(a.bundle.read_bytes())
        meta = json.loads(bundle["source.json"])
        key = "game/lighting/material.cpp"
        meta["files"][key] = kit.digest(b"module")
        bundle["source/" + key] = b"module"
        bundle["source.json"] = encoded(meta)
        a.bundle.write_bytes(zipped(bundle))
        a.bundle_sha256 = kit.digest(a.bundle.read_bytes())
        with self.assertRaisesRegex(ValueError, "MODULE_EDITOR_MISMATCH"):
            kit.assemble(a)
        self.assertFalse(a.destination.exists())

        self.make_kit(expanded=True)
        a = self.args
        kit.assemble(a)
        self.assertEqual((a.destination / key).read_bytes(), b"module")
        self.assertEqual((a.destination / "game/editor/sample.gltf").read_bytes(), b"sample")
        a.destination = a.destination.parent / "incomplete"
        bundle = kit.archive(a.bundle.read_bytes())
        meta = json.loads(bundle["source.json"])
        del meta["files"][key], bundle["source/" + key]
        bundle["source.json"] = encoded(meta)
        a.bundle.write_bytes(zipped(bundle))
        a.bundle_sha256 = kit.digest(a.bundle.read_bytes())
        with self.assertRaisesRegex(ValueError, "MISSING_MODULE_INPUTS"):
            kit.assemble(a)
        with self.assertRaisesRegex(ValueError, "MISSING_MODULE_INPUTS"):
            kit.capabilities(a)
        self.assertFalse(a.destination.exists())

    def test_player_link_is_verified_before_writing_a_destination(self):
        self.make_kit(expanded=True)
        a = self.args
        bundle = kit.archive(a.bundle.read_bytes())
        meta = json.loads(bundle["source.json"])
        del meta["files"][kit.PLAYER_LINK], bundle["source/" + kit.PLAYER_LINK]
        bundle["source.json"] = encoded(meta)
        a.bundle.write_bytes(zipped(bundle))
        a.bundle_sha256 = kit.digest(a.bundle.read_bytes())
        with self.assertRaisesRegex(ValueError, "MISSING_NETWORK_INPUTS"):
            kit.assemble(a)
        with self.assertRaisesRegex(ValueError, "MISSING_NETWORK_INPUTS"):
            kit.capabilities(a)
        self.assertFalse(a.destination.exists())
        cpp = "game/network/module.cpp"
        bundle["source/" + cpp] = b"old network"
        meta["files"][cpp] = kit.digest(bundle["source/" + cpp])
        bundle["source.json"] = encoded(meta)
        a.bundle.write_bytes(zipped(bundle))
        a.bundle_sha256 = kit.digest(a.bundle.read_bytes())
        kit.assemble(a)
        self.assertFalse((a.destination / kit.PLAYER_LINK).exists())

    def test_two_editors_no_overwrite(self):
        a = self.args
        for platform in kit.PLATFORMS:
            a.platform = platform
            a.destination = a.destination.parent / ("開發 " + platform)
            result = kit.assemble(a)
            self.assertFalse(result["compiled"])
            self.assertFalse((a.destination / "game/editor/demo.cpp").exists())
            self.assertEqual((a.destination / "game/editor/sample.gltf").read_bytes(), b"sample")
            self.assertEqual((a.destination / "game/src/memory.cpp").read_bytes(), b"test")
            with self.assertRaisesRegex(ValueError, "DESTINATION_EXISTS"):
                kit.assemble(a)

    def test_reject_unpinned_inputs(self):
        a = self.args
        for name in ("index", "bundle", "b3d-editor-windows-x64.zip"):
            path = getattr(a, name, a.index.parent / name)
            data = path.read_bytes()
            path.write_bytes(data + b"x")
            with self.assertRaisesRegex(ValueError, "SHA256_MISMATCH"):
                kit.assemble(a)
            self.assertFalse(a.destination.exists())
            path.write_bytes(data)

    def test_repeatable_pack(self):
        a = self.args
        a.output = a.output.parent / "repacked.zip"
        self.assertEqual(kit.pack(a)["bundle_sha256"], a.bundle_sha256)
        with self.assertRaises(FileExistsError):
            kit.pack(a)

    def test_delivery_binds_tools_and_both_platforms(self):
        a = self.args
        folder = a.bundle.parent
        metadata = json.loads(kit.archive(a.bundle.read_bytes())["source.json"])
        for name in ("M19_AUTHORING.md", "check_m19_authoring.py", "m19_authoring.py"):
            (folder / name).write_bytes(b"fixture")
        reports = {}
        for platform in kit.PLATFORMS:
            path = folder / (platform + ".json")
            assembly = dict(platform=platform, release_id=metadata["release_id"], snapshot_sha256=a.snapshot_sha256,
                            editor_sha256=metadata["editors"][platform])
            path.write_bytes(encoded(dict(
                assembly=assembly, index_sha256=a.index_sha256, bundle_sha256=a.bundle_sha256,
                assembly_tool_sha256=kit.digest(b"fixture"), check_tool_sha256=kit.digest(b"fixture"),
                modules=["memory"], compiled=True, original_unchanged=True, checked_builds=2,
                unauthorized="CAPABILITY_UNAVAILABLE", baseline="old", candidate="new",
                source_digest="input", candidate_source_digest="change")))
            reports[platform] = path
        result = m19_delivery.deliver(folder, folder, reports)
        outer = kit.pinned(folder / result["file"], result["sha256"])
        files = kit.archive(outer)
        self.assertEqual({k.removeprefix("authoring/"): kit.digest(v) for k, v in files.items()}, result["files"])
        with self.assertRaises(FileExistsError):
            m19_delivery.deliver(folder, folder, reports)
        (folder / "m19_authoring.py").write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "Missing verification"):
            m19_delivery.deliver(folder, folder, reports)

    def test_reject_wrong_release(self):
        a = self.args
        a.index.write_bytes(a.index.read_bytes() + b" ")
        a.index_sha256 = kit.digest(a.index.read_bytes())
        with self.assertRaisesRegex(ValueError, "SOURCE_VERSION_MISMATCH"):
            kit.assemble(a)
        self.assertFalse(a.destination.exists())

    def test_reject_source_drift(self):
        a = self.args
        path = a.snapshot.parent / "source/game/src/memory.cpp"
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA256_MISMATCH"):
            kit.pack(a)
        snapshot = json.loads(a.snapshot.read_bytes())
        snapshot["game/src/memory.cpp"] = kit.digest(path.read_bytes())
        a.snapshot.write_bytes(encoded(snapshot))
        a.snapshot_sha256 = kit.digest(a.snapshot.read_bytes())
        with self.assertRaisesRegex(ValueError, "NATIVE_SNAPSHOT_MISMATCH"):
            kit.pack(a)

    def test_reject_new_editor_files_and_aliases(self):
        a = self.args
        inputs = kit.archive(a.bundle.read_bytes())
        for name in ["game/editor/demo.cpp", "game/editor/sample.gltf", "game/src/MEMORY.cpp",
                     "game/src/../editor/x.cpp", "game/src/CON.cpp", "game/src/test\\x.cpp"]:
            with self.subTest(path=name):
                info = json.loads(inputs["source.json"])
                info["files"][name] = kit.digest(b"changed")
                data = zipped(inputs | {"source.json": encoded(info), "source/" + name: b"changed"})
                a.bundle.write_bytes(data)
                a.bundle_sha256 = kit.digest(data)
                with self.assertRaisesRegex(ValueError, "FORBIDDEN_SOURCE|INVALID_PATH|DUPLICATE_PATH"):
                    kit.assemble(a)
                self.assertFalse(a.destination.exists())


if __name__ == "__main__":
    unittest.main()
