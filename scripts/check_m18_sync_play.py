"""M18-A04 使用實際 M8 編譯器及 M10 原生宿主比較跟隨與固定版本。"""
from copy import deepcopy
import json
from math import isclose
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import game, m8_store, store
from b3d.m8_exchange import import_asset
from tests.test_cli import invoke
from tests.test_m8_exchange import ruler


def exercise(out, binary, backend=None):
    game._HOSTS["game"] = binary
    ws = out / "workspace"
    store.init(ws, "coast")
    folder = game.data_root(ws, "main") / "assets"
    scene = "harbor"
    source = out / "source.json"
    asset = import_asset(ROOT / "game/editor/tower_door.gltf", dict(format="gltf"))
    # The world-space door still matches the island, but world +Z is local +Y
    # under this rotated, non-uniformly scaled parent. p1 is a second candidate.
    parent = ruler()["nodes"]["P"]
    parent["matrix"] = [1,0,0,605, 0,0,-1,32, 0,2,0,1.8, 0,0,0,1]
    asset["nodes"]["P"] = parent
    asset["nodes"]["p1"] = dict(deepcopy(parent), name="p1")
    asset["nodes"]["tower_door"].update(parent="P", matrix=[
        1,0,0,0, 0,0,.5,0, 0,-1,0,0, 0,0,0,1])
    source.write_bytes(m8_store.encode(asset))
    initial = m8_store.publish(folder, scene, asset, source, {}, None)["revision"]

    def call(op, target, base=None, expected_error=None, external=False, **params):
        req = dict(operation="game." + op, protocol="1.0", request_id=uuid4().hex,
                   workspace=str(ws), branch="main", targets=[target], parameters=params)
        if base:
            req.update(base_revision=base)
        if op not in ("player.observe", "play.entities"):
            req.update(options={"idempotency_key": uuid4().hex})
        if external:
            cli = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "b3d", "execute", "--stdin", "--json"],
                                 cwd=ROOT, input=json.dumps(req), capture_output=True, encoding="utf8")
            assert cli.stdout, cli.stderr
            status, response = cli.returncode, json.loads(cli.stdout)
        else:
            status, response = invoke("execute", "--stdin", stdin=json.dumps(req))
        with (out / "trace.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(request=req, response=response)) + "\n")
        if expected_error:
            assert status and response["error"]["code"] == expected_error, response
            return
        assert status == 0 and response["success"], response
        return response["result"]["items"][0]

    def compile_source(revision, **options):
        return call("asset.compile", scene, sources=[dict(asset_id=scene, revision=revision)], **options)

    def start(digest):
        item = call("play.start", scene, manifest_digest=digest, mode="headless", seed=42,
                    lift_door="tower_door")
        instances.append(item["instance_id"])
        return item["instance_id"]

    def observe(instance):
        return call("player.observe", instance, player_id="p1")["manifest_digest"]

    instances = []
    try:
        baseline = compile_source(initial)["manifest_digest"]
        follow, fixed = start(baseline), start(baseline)
        assert follow != fixed
        change = dict(world_id=scene, resource_id="tower_door", layer="override",
                      field="base_color", value=[.8, .25, .5, 1])
        plan = call("editor.plan", scene, initial, changes=[change])
        assert plan["hot_update_candidates"]
        edited = call("editor.apply", scene, initial, plan_id=plan["plan_id"])["revision"]
        material = compile_source(edited)["manifest_digest"]
        assert material != baseline
        call("play.update", follow, target_tick=2, manifest_digest=material)
        call("play.step", follow, ticks=1)
        assert observe(follow) == baseline
        call("play.step", follow, ticks=1)
        call("play.step", fixed, ticks=2)
        assert observe(follow) == material and observe(fixed) == baseline
        collision = compile_source(edited, proxies=[dict(entity_id="tower_door", shape="box")])["manifest_digest"]
        call("play.update", follow, target_tick=3, manifest_digest=collision, expected_error="REVISION_CONFLICT")
        separate = start(collision)
        compile_source(edited, storage_bytes=1, expected_error="RESOURCE_EXHAUSTED")
        assert (folder / "worlds" / m8_store.digest(scene.encode())).read_text("ascii") == collision
        assert [observe(i) for i in instances] == [material, baseline, collision]
        def door(instance, tick):
            return call("play.entities", instance, entity_ids=["tower_door"],
                        expected_tick=tick)["entities"]["tower_door"]

        closed = door(follow, 2)
        run = call("play.run", follow, ticks=36000, trace=True)
        assert run["policy"]["done"] and not run["policy"]["failed"]
        with Path(run["trace"]).open(encoding="utf8") as stream:
            opened = [e for line in stream if "interaction.resolved" in line
                      for e in json.loads(line)["events"] if e["type"] == "interaction.resolved"
                      and e["target"] == "tower_door" and e["result"] == "success"]
        assert len(opened) == 1
        tick = run["tick"]
        selected = door(follow, tick)
        assert selected["visible"] and selected["parent"] == "P"
        assert closed["position_m"] == [0, 0, 0]
        x, y, z = selected["position_m"]
        assert x == z == 0 and y > 0, (selected, run["policy"])
        shell = selected["collision"]
        assert closed["collision"]["size_m"] == shell["size_m"]
        assert shell["center_m"][:2] == [605, 32]
        assert isclose(shell["center_m"][2], 1.8 + 2*y)
        assert shell["center_m"][2] - shell["size_m"][2]/2 > 3.8
        assert door(fixed, 2) == door(separate, 0) == closed
        before = m8_store.read(folder, scene)
        call("play.capture", follow, edited, scene_id=scene, tick=2,
             entities=["tower_door"], fields=["position"], expected_error="REVISION_CONFLICT")
        player = call("play.capture", follow, edited, scene_id=scene, tick=tick,
                      entities=["p1"], fields=["position", "velocity"])
        assert player["changes"] == [dict(entity_id="p1", field="position",
                                         value=run["observation"]["position_m"])]
        assert player["excluded"][0]["field"] == "velocity"
        proposal = call("play.capture", follow, edited, scene_id=scene, tick=tick,
                        entities=["tower_door"], fields=["position", "velocity"])
        assert proposal["proposal_id"] and proposal["excluded"][0]["field"] == "velocity"
        assert m8_store.head(folder, scene) == edited
        assert len(proposal["changes"]) == 1
        item = proposal["changes"][0]
        assert item["field"] == "position" and item["entity_id"] == "tower_door"
        assert item["value"] == selected["position_m"]
        assert m8_store.read(folder, scene) == before
        event = call("edit.sync", scene, edited, action="commit", proposal_id=proposal["proposal_id"])
        after = m8_store.read(folder, scene)
        expected = deepcopy(before["asset"])
        for i, value in zip((3, 7, 11), item["value"]):
            expected["nodes"]["tower_door"]["matrix"][i] = value
        assert after["asset"] == expected and after["revision"] != edited
        reread = call("edit.sync", scene, action="pull", external=True)
        assert reread["revision"] == event["revision"] == after["revision"]
        assert reread["fields"]["tower_door"]["position"] == item["value"]
        rebuilt = compile_source(event["revision"])["manifest_digest"]
        reopened = door(start(rebuilt), 0)
        assert reopened["matrix"] == selected["matrix"]
        assert all(isclose(a,b) for key in shell for a,b in zip(shell[key], reopened["collision"][key]))
        assert door(fixed, 2) == closed and door(follow, tick) == selected
        if backend:
            from m18_writeback_frames import verify_frames
            verify_frames(out, binary, backend, folder.parent, call, instances, fixed, separate,
                          baseline, material, collision, opened[0]["tick"])
        assert source.read_bytes() == m8_store.encode(asset)
        report = dict(binary=str(binary), digest=m8_store.digest(binary.read_bytes()),
                      baseline=baseline, material=material, collision=collision,
                      follow=follow, fixed=fixed, separate=separate, selected=selected,
                      tick=tick, opened=opened[0], closed=closed, rebuilt=rebuilt, reopened=reopened,
                      player_proposal=player, event=event, capture=item,
                      changed=after["revision"] != before["revision"])
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        return report
    finally:
        for instance in instances:
            call("play.stop", instance)


if __name__ == "__main__":
    parent = ROOT / ".runtime/m18"
    parent.mkdir(parents=True, exist_ok=True)
    binary = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else game._HOSTS["game"]
    if not binary.is_file():
        raise SystemExit("請先建置含 assets、play 的原生宿主。")
    out = Path(tempfile.mkdtemp(prefix="sync-play-", dir=parent))
    print(out, flush=True)
    print(json.dumps(exercise(out, binary, sys.argv[2] if len(sys.argv)>2 else None)))
