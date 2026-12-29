"""Read-only mutation tests for an isolated shared-host editor exercise."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import m20_field_editor_extra as extra, m20_independent as field

BASE = Path(__file__).resolve().parents[1] / ".runtime/m20"
INDEX = BASE / "headland/packages/index.json"
INDEX_PIN = "8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975"
RUN = BASE / "field-headland-extra-linux-19bd85a0"
RUN_PIN = "89cd912df265d5174454afe1a71b13d98ccfa0a268b98ea0f4c2b54b44401ca2"
WINDOWS = BASE / "field-headland-extra-win-f7b09011"
WINDOWS_PIN = "6772ca073351b715fb4fdcfa93533ad8bb54d996184579c8ae2eb3971dd4586e"


class Extension(unittest.TestCase):
    def test_legacy_vs_incomplete(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(extra.verify(root, INDEX, {}, {}), dict(interactive_editor_viewport=False,
                             independent_editor_stream=False, evidence_sha256=None))
            (root/"editor-extra").mkdir()
            with self.assertRaises(ValueError):
                extra.verify(root, INDEX, {}, {})

    def test_projection_recomputed(self):
        geometry = {"part": ([(0,0,0), (1,0,0), (0,0,1)], [0,1,2])}
        frame = dict(size=[320,240], camera=[0,0,0], scale=10, faces=[
            ["part", "#aaccee", [160,132,168.660254,134.0336832,160,122.8645454]]])
        extra._project(geometry, frame)
        frame["faces"][0][2][0] += 1
        with self.assertRaisesRegex(ValueError, "editor_projection"):
            extra._project(geometry, frame)

    @unittest.skipUnless((WINDOWS/"run.json").is_file() and INDEX.is_file(), "需 Windows 隔離桌面實測資料。")
    def test_windows_hardware_is_still_shared(self):
        _, run = field.pin_file(WINDOWS/"run.json", WINDOWS_PIN)
        _, host = field.pin_file(WINDOWS/"before.json", run["before_sha256"])
        index = field.read_index(INDEX, INDEX_PIN)
        row = field.package(index, "editor", "windows-x64")
        ev = WINDOWS/"host/evidence"
        hashes = field.verify_raw(ev, run["host_checksums_sha256"])
        request = dict(run, artifact_id=row["artifact_id"])
        observed = field.editor_extra(ev, INDEX, request, host, hashes, True)
        self.assertEqual(observed, dict(interactive_editor_viewport=False, independent_editor_stream=False,
                         evidence_sha256="664abf831f09f5ab4859a28577d1c75c3ad37859d012f01491803bd05cf7e36b"))
        with self.assertRaisesRegex(ValueError, "field_not_independent"):
            field.check_machine(WINDOWS, run, request, {})

    def test_journal_binds_both_directions(self):
        challenge = "a"*64
        rid = challenge + "-gui_" + "b"*32
        req = dict(protocol="1.0", request_id=rid, branch="main", workspace="/tmp/"+challenge+"/island",
                   operation="game.net.stop", parameters={}, targets=["island"])
        reply = dict(protocol="1.0", request_id=rid, success=True, result={})
        def pair():
            return (json.dumps(dict(request=req)) + "\n" + json.dumps(dict(response=reply))).encode()
        self.assertEqual(extra._calls(pair(), challenge, "island")[0]["op"], "game.net.stop")
        reply["request_id"] = "other"
        with self.assertRaises((ValueError, KeyError)):
            extra._calls(pair(), challenge, "island")
        with self.assertRaises(ValueError):
            extra._calls(pair(), "c"*64, "island")


@unittest.skipUnless((RUN/"run.json").is_file() and INDEX.is_file(), "需 Headland 隔離視窗實測原始資料。")
class Headland(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.run_record = field.pin_file(RUN/"run.json", RUN_PIN)
        cls.index = field.read_index(INDEX, INDEX_PIN)
        cls.row = field.package(cls.index, "editor", "linux-x64")
        cls.ev = RUN/"host/evidence"
        cls.data = {p.name:p.read_bytes() for p in (cls.ev/"editor-extra").iterdir()}
        cls.challenge = cls.run_record["challenge"]
        cls.files, _, _ = extra.lamp.kit.read_editor(INDEX, cls.index, "linux-x64")

    def test_controller_recomputes_and_excludes_shared_host(self):
        _, host = field.pin_file(RUN/"before.json", self.run_record["before_sha256"])
        hashes = field.verify_raw(self.ev, self.run_record["host_checksums_sha256"])
        request = dict(self.run_record, artifact_id=self.row["artifact_id"])
        result = field.editor_extra(self.ev, INDEX, request, host, hashes, True)
        self.assertFalse(result["interactive_editor_viewport"])
        self.assertFalse(result["independent_editor_stream"])
        self.assertEqual(result["evidence_sha256"],
                         "4c92bf4df952fde2006079b95710b6136c5d000f0d811b138742c1bb488022c1")
        with self.assertRaisesRegex(ValueError, "field_not_independent"):
            field.check_machine(RUN, self.run_record, request, {})
        with self.assertRaises(ValueError):
            extra.verify(self.ev, INDEX, dict(request, challenge="0"*64), host)
        with self.assertRaisesRegex(ValueError, "field_editor_extra"):
            field.editor_extra(self.ev, INDEX, request, host, {**hashes, "editor-extra/canvas.json":"0"*64}, True)

    def test_viewport_rejects_stale_frames_and_false_selection(self):
        canvas = json.loads(self.data["canvas.json"])
        for change in ("duplicate", "unmapped", "selection", "pan", "triangle"):
            changed = deepcopy(canvas)
            shots = changed["shots"]
            if change == "duplicate":
                shots[2] = shots[1]
            elif change == "unmapped":
                shots[0]["mapped"] = False
            elif change == "selection":
                shots[1]["selection"] = None
            elif change == "pan":
                changed["pan"][0] += 1
            else:
                shots[-1]["faces"][0][2][0] += 2
            data = {**self.data, "canvas.json":json.dumps(changed).encode()}
            with self.subTest(change=change), self.assertRaises(ValueError):
                extra._check_viewport(data, self.challenge, self.files["game/editor/street_lamp.gltf"])

    def test_stream_rejects_tampering_even_with_unchanged_summary(self):
        original = [json.loads(x) for x in self.data["stream.jsonl"].splitlines()]
        for change in ("skipped", "swapped", "epoch", "resync", "subscription"):
            rows = deepcopy(original)
            items = [r["response"]["result"]["items"][0] for r in rows if "response" in r]
            live = [i for i in items if "samples" in i]
            if change == "skipped":
                del live[0]["samples"][1]
            elif change == "swapped":
                live[0]["connection_id"] = live[1]["connection_id"]
            elif change == "epoch":
                live[0]["authority_epoch"] = "changed"
            elif change == "resync":
                next(i for i in items if "packet" in i and i["tick"] == 3)["packet"]["visible_digest"] = "0"*64
            else:
                for item in items:
                    if "streaming" in item:
                        item["streaming"] = False
            data = {**self.data, "stream.jsonl":b"\n".join(json.dumps(r).encode() for r in rows)}
            with self.subTest(change=change), self.assertRaises(ValueError):
                extra._check_stream(data, self.challenge, extra.lamp.digest(self.files[extra.lamp.ROOT+"b3d-game.exe"]),
                                    extra.lamp.digest(self.files[extra.lamp.ROOT+"b3d-server"]),
                                    self.index["compatibility"]["network"])
