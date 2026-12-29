"""同分支的單世界及多世界預覽通道應各自提交與還原。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, game, m20, store
from scripts.m20_candidate import call, candidate, channels


class CandidateTargets(unittest.TestCase):
    def test_channels_are_scoped_to_the_complete_world_set(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root/"workspace"
            store.init(ws, "兩組候選")
            build = root/"build"
            build.mkdir()
            # Minimal ELF headers test staging and history only. No binaries run.
            for name in ("b3d-server", "b3d-install"):
                (build/name).write_bytes(b"\x7fELF\x02\x01"+bytes(12)+b">\0"+bytes(44))
            params = dict(products=["server"], platforms=["linux-x64"],
                          build_dirs={"linux-x64":str(build)})
            solo, _ = candidate(ws, params)
            prior = call(ws, "promote", dict(channel="preview", release_id=solo["release_id"],
                                              expected_generation=0, expected_release_id=None))
            assets = game.data_root(ws, "main")/"assets"
            for sub in ("manifests", "worlds"):
                (assets/sub).mkdir(exist_ok=True, parents=True)
            for world in ("lamp", "gate"):
                raw = m20.encode(dict(world_id=world, release=True, blocks={}))
                revision = m20.digest(raw)
                (assets/"manifests"/revision).write_bytes(raw)
                (assets/"worlds"/m20.digest(world.encode())).write_text(revision, encoding="ascii")
            targets = ["coast", "lamp", "gate"]
            params["entry_world_id"] = "coast"
            multi, state = candidate(ws, params, targets=targets)
            self.assertEqual(state["channels"], [])
            self.assertEqual(state["index"]["entry_world_id"], "coast")
            history = channels(ws, params, multi, targets=targets)["events"]
            self.assertEqual([event["operation"] for event in history], ["promote", "promote", "rollback"])
            self.assertEqual(history[0]["release_id"], history[-1]["release_id"])
            with self.assertRaises(B3DError) as exc:
                call(ws, "rollback", dict(channel="preview", release_id=solo["release_id"],
                     expected_generation=3, expected_release_id=history[-1]["release_id"]), targets=targets)
            self.assertEqual(exc.exception.code, "INVALID_ARGUMENT")
            self.assertEqual(call(ws, "inspect", {"release_id":solo["release_id"]})["channels"],
                             [prior["event"]])
            self.assertEqual(call(ws, "inspect", {"release_id":multi["release_id"]},
                                  targets=targets)["channels"], history)
