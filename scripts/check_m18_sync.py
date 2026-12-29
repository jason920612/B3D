"""真實 CLI 命令處理器、M8 日誌及編譯包。只使用新建的暫存工作空間。"""
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import game, game_editor_sync as editor, m8_store as assets, store
from tests.test_cli import invoke


def test(root, trace):
    store.init(root, "coast")
    folder = game.data_root(root, "main") / "assets"
    a, b = "harbor", "orchard"
    scenes = {a: "west", b: "east"}
    node = dict(matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], materials=[])
    data = dict(nodes={"door": dict(node, parent="tower"), "tower": node,
                       "lamp": dict(node, light={"energy": 10})},
                textures={}, materials={}, meshes={})
    source = root / "source.json"
    source.write_bytes(assets.encode(data))

    def call(op, world, base=None, error=None, key=None, **p):
        req = dict(protocol="1.0", workspace=str(root), branch="main", request_id=uuid4().hex,
                   operation="game." + op, parameters=p, targets=world if isinstance(world, list) else [world],
                   options={"idempotency_key": key or uuid4().hex})
        if base:
            req.update(base_revision=base)
        code, result = invoke("execute", "--stdin", stdin=json.dumps(req))
        trace.append(dict(request=req, response=result))
        if error:
            assert code and result["error"]["code"] == error, result
            return result["error"]["details"]
        assert code == 0, result
        return result["result"]

    def rev(world):
        return editor.revision(root, "main", world)

    def change(world, value, resource="door", field="position"):
        return dict(world_id=world, resource_id=resource, field=field, layer="override", value=value)

    def plan(world, *changes):
        return call("editor.plan", world, rev(world), changes=list(changes))["plan_id"]

    def pull(world, cursor=0):
        return call("edit.sync", scenes[world], action="pull", cursor=cursor)["items"][0]

    def write(world, *changes):
        base = rev(world)
        return call("editor.apply", world, base, plan_id=plan(world, *changes))

    manifests = {}
    for world, scene in scenes.items():
        head = assets.publish(folder, scene, data, source, {}, None)["revision"]
        refs = [dict(asset_id=scene, revision=head)]
        manifests[world] = call("asset.compile", world, sources=refs)["items"][0]["manifest_digest"]
        assert rev(world) == head

    initial = rev(a)
    pending = plan(a, change(a, [1.5, 0, 0], field="transform.local.translation_m"))
    assert rev(a) == initial
    proposal = call("edit.sync", "west", initial, action="propose", actor="artist",
                    changes=[dict(entity_id="door", field="position", value=[3, 0, 0])])["items"][0]
    call("edit.sync", "west", initial, action="commit", proposal_id=proposal["proposal_id"])
    write(b, change(b, {"energy": 80}, "lamp", "light"))
    conflict = call("editor.apply", a, initial, "REVISION_CONFLICT", plan_id=pending)
    row = conflict["conflicts"][0]
    assert [row[k][0] for k in ("base", "current", "proposed")] == [0, 3, 1.5]
    resolution = call("edit.resolve", "west", rev(a), choice="proposed",
                      conflict_id=conflict["conflict_id"], reviewed_revision=rev(a))["items"][0]
    before = rev(a)
    commit = call("edit.sync", "west", before, action="commit", proposal_id=resolution["proposal_id"])
    tx = commit["items"][0]["transaction_id"]
    write(a, change(a, False, "lamp", "visible"))
    undo = call("editor.undo", a, rev(a), edit_id=tx)
    assert pull(a)["fields"]["door"]["position"] == [3, 0, 0]
    current = rev(a)
    redo = call("editor.redo", a, current, edit_id=undo["edit_id"], key="lost_reply")
    replay = call("editor.redo", a, current, edit_id=undo["edit_id"], key="lost_reply")
    assert redo == replay
    reread = pull(a, 9999)
    assert reread["resync"] and reread["cursor"] == 5
    assert reread["fields"]["door"]["position"] == [1.5, 0, 0]
    assert reread["fields"]["lamp"]["visible"] is False
    east = pull(b)
    assert east["fields"]["door"]["position"] == [0, 0, 0]
    assert east["fields"]["lamp"]["light"] == {"energy": 80}

    # 同一批在其中一城引入父級競寫，另城仍能提交。
    both = [a, b]
    base = editor.revisions(root, "main", both)
    changes = [change(w, [6, 0, 0]) for w in both]
    batch = call("editor.plan", both, base, changes=changes)
    write(a, change(a, [1, 0, 0], "tower"))
    failed = call("editor.apply", both, base, "PARTIAL", plan_id=batch["plan_id"])
    assert failed["items"][0]["error"]["details"]["conflicts"][0]["reason"] == "parent_transform"
    assert pull(a)["fields"]["door"]["position"] == [1.5, 0, 0]
    assert pull(b)["fields"]["door"]["position"] == [6, 0, 0]
    call("editor.undo", both, failed["revision"], edit_id=failed["edit_id"])
    assert pull(b)["fields"]["door"]["position"] == [0, 0, 0]
    # 港城的塔已平移 1 m。世界座標 4 m 只應在門寫入局部 3 m。
    write(a, change(a, [4, 0, 0], field="transform.world.translation_m"))
    assert pull(a)["fields"]["door"]["position"] == [3, 0, 0]

    # 編譯預算失敗不可取代可用清單，來源改動也不可改寫原檔。
    call("asset.compile", a, error="RESOURCE_EXHAUSTED",
         sources=[dict(asset_id="west", revision=rev(a))], storage_bytes=1)
    assert (folder / "worlds" / assets.digest(a.encode())).read_text("ascii") == manifests[a]
    assert assets.manifest(folder, manifests[a])["sources"][0]["revision"] == initial
    assert source.read_bytes() == assets.encode(data)
    # 同名門同時存在於兩個掛載，缺明示映射不得猜測。
    refs = [dict(asset_id=scenes[w], revision=rev(w)) for w in both]
    call("asset.compile", "region", sources=refs)
    regional = rev("region")
    move = change("region", [9, 0, 0])
    call("editor.plan", "region", regional, "INVALID_ARGUMENT", changes=[move])
    move.update(scene_id="east", mount_id="east")
    proposal = plan("region", move)
    before = assets.read(folder, "east")
    next_head = assets.publish(folder, "east", before["asset"], source, {"build_id":"new"},
                               before["revision"])["revision"]
    call("editor.apply", "region", regional, "PLAN_EXPIRED", plan_id=proposal)
    assert rev(b) == next_head
    write("region", move)
    assert pull(b)["fields"]["door"]["position"] == [9, 0, 0]
    assert pull(a)["fields"]["door"]["position"] == [3, 0, 0]
    return dict(worlds=both, requests=len(trace), west=rev(a), east=rev(b), prior_manifest=manifests[a])


if __name__ == "__main__":
    trace = []
    with TemporaryDirectory() as temp:
        report = test(Path(temp) / "雙城", trace)
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x", encoding="utf-8") as stream:
            json.dump(dict(platform=platform.platform(), python=sys.version,
                           report=report, trace=trace), stream, ensure_ascii=False, indent=2)
    print(json.dumps(report))
