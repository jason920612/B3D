"""核對單格交接包。暫存產品只含測試文字與標準聲明，不會執行工具包。"""
from argparse import Namespace
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from b3d import m20, m20_archive
from scripts import m20_field_handoff as handoff, m20_host_tools as tools, m20_offline_kit


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def preview(root):
    products = root / "products"
    products.mkdir()
    index = dict(plan_id="1"*64, packages=[], external_distribution=False)
    for product, platform in m20.MATRIX:
        ext = ".zip" if platform == "windows-x64" else ".tar.gz"
        name = f"b3d-{product}-{platform}{ext}"
        stage = root / name
        stage.mkdir()
        (stage / "sample.txt").write_text(name)
        row = m20_archive.pack(stage, products / name, product, platform, dict(plan_id=index["plan_id"]))
        index["packages"].append(dict(row, filename=name, external_distribution=False))
    rid = m20.digest(index)
    index["release_id"] = rid
    (products / "index.json").write_bytes(m20.encode(index))
    (products / "README.txt").write_text("test")
    summary = dict(release_id=rid, external_distribution=False,
                   artifacts={r["filename"]: r["artifact_id"] for r in index["packages"]},
                   evidence_sha256={"packages/index.json": digest(products / "index.json")})
    (root / "qa.json").write_bytes(m20.encode(summary))
    preview = products.rename(root / f"B3D-M20-preview-{rid[:8]}")
    with redirect_stdout(StringIO()):
        m20_offline_kit.pack(root, root, root / "qa.json")
    return preview, root / f"B3D-M20-offline-{rid[:8]}.zip"


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.preview, cls.offline = preview(cls.root)
        cls.kit = cls.root / "tools.zip"
        with ZipFile(cls.kit, "x") as kit:
            for name in tools.KIT + tools.NATIVE + tools.SUPPLEMENTAL:
                kit.writestr("scripts/" + name, "test")
            for name in ("M20_HOST_TOOLS.md", "README.md", "M20_FIELD_EDITOR.md", "M20_FIELD_NETWORK.md"):
                kit.writestr(name, "test")

    def setUp(self):
        self.args = Namespace(offline=self.offline, offline_sha256=digest(self.offline),
                              tools=self.kit, tools_sha256=digest(self.kit), verify=False,
                              platform="windows-x64", product="editor", destination=self.root / (self.id()+".zip"))

    def test_one_product_and_unchanged_bytes(self):
        args = self.args
        for platform, product, option in (("windows-x64", "editor", "--editor-extra"),
                                           ("linux-x64", "server", "m20_field.sh")):
            args.platform, args.product = platform, product
            args.destination = self.root / (product + ".zip")
            args.verify = False
            report = handoff.handoff(args)
            self.assertFalse(report["qualified"] or report["external_distribution"])
            self.assertEqual(report["handoff_sha256"], digest(args.destination))
            ext = ".zip" if platform == "windows-x64" else ".tar.gz"
            filename = f"b3d-{product}-{platform}{ext}"
            with ZipFile(args.destination) as z:
                self.assertCountEqual(z.namelist(), ["FIELD.md", "SHA256SUMS", "field-plus.zip",
                                                     "packages/index.json", "packages/"+filename])
                for name in ("index.json", filename):
                    self.assertEqual(z.read("packages/"+name), (self.preview/name).read_bytes())
                self.assertEqual(z.read("field-plus.zip"), self.kit.read_bytes())
                self.assertIn(option, z.read("FIELD.md").decode())
            args.verify = True
            self.assertEqual(handoff.handoff(args)["handoff_sha256"], report["handoff_sha256"])

    def test_wrong_product_existing_target_and_extra_member(self):
        args = self.args
        handoff.handoff(args)
        before = digest(args.destination)
        with self.assertRaisesRegex(ValueError, "destination_exists"):
            handoff.handoff(args)
        args.verify = True
        args.product = "sdk"
        with self.assertRaisesRegex(ValueError, "handoff_mismatch"):
            handoff.handoff(args)
        self.assertEqual(before, digest(args.destination))
        args.product = "editor"
        with ZipFile(args.destination, "a") as z:
            z.writestr("extra", "test")
        with self.assertRaisesRegex(ValueError, "handoff_mismatch"):
            handoff.handoff(args)

    def test_reject_untrusted_inputs_and_incomplete_tools(self):
        args = self.args
        for key in ("offline_sha256", "tools_sha256"):
            pin = getattr(args, key)
            setattr(args, key, "0"*64)
            with self.assertRaisesRegex(ValueError, "digest"):
                handoff.handoff(args)
            setattr(args, key, pin)
        args.tools = self.root / "incomplete.zip"
        with ZipFile(args.tools, "x") as z:
            z.writestr("README.md", "test")
        args.tools_sha256 = digest(args.tools)
        with self.assertRaisesRegex(ValueError, "field_plus_inventory"):
            handoff.handoff(args)
        self.assertFalse(args.destination.exists())
