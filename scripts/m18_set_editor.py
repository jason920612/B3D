"""M18 三入口實測。只在獨立副本匯入、編輯及發布測試用分區。"""
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4


def _request(ctx, op, target, params, branch="main", base=None):
    # 額外分支及預期的寫入衝突無法由一般成功路徑設定。
    from tests.test_cli import invoke

    request = dict(protocol="1.0", workspace=str(ctx.path), operation=op, request_id=uuid4().hex,
                   branch=branch, targets=[target], parameters=params, options=dict(idempotency_key=uuid4().hex))
    if base:
        request["base_revision"] = base
    return invoke("execute", "--stdin", stdin=json.dumps(request))[1]


def _sessions(ctx):
    world = ["draft"]

    def session():
        return ctx.seed("game.editor.attach", world, {"panel": "level"})["items"][0]["editor_session_id"]

    draft = dict(changes=[dict(world_id=world[0], resource_id="door", field="position",
                               value=[1, 2, 3], layer="override")], selection=["door"], cursor=5)
    sid = session()
    saved = ctx.seed("game.editor.checkpoint", [sid], draft)["items"][0]
    check = ("game.editor.inspect", ["$result.items.0.editor_session_id"], {})
    for panel in ctx.spec("game.editor.attach")["panels"]:
        ctx.add("game.editor.attach", world, {"panel": panel}, panel=panel, read=check)
        ctx.add("game.editor.layout", [session()], dict(panel=panel, layout_id="doors",
                views=[dict(panel=panel)]), panel=panel, read=check)
        ctx.add("game.editor.checkpoint", [session()], draft, panel=panel, read=check)
        ctx.add("game.editor.recover", [sid], {"checkpoint_id": saved["checkpoint_id"]},
                panel=panel, read=check)
    ctx.add("game.editor.inspect", [sid], {}, panel="*")
    ctx.add("game.editor.history", world, {}, panel="*")
    ctx.add("game.editor.scene", [ctx.world], {}, panel="*")
    ctx.add("game.editor.actions", [], {"panel": "prefab"}, panel="*")
    ctx.add("game.editor.parity", [ctx.world], {"panels": ["level"]}, panel="*")
    ctx.skip("game.editor.open", "另由 open 組在獨立桌面驗證視窗開啟及關閉。")


def _edits(ctx, sample):
    for panel in ctx.spec("game.editor.plan")["panels"]:
        for step in ("plan", "apply", "undo", "redo"):
            target = [f"door-{panel}-{step}"]
            base = ctx.seed("game.asset.import", target, sample)["items"][0]["revision"]
            params = dict(changes=[dict(world_id=target[0], resource_id="door", field="position",
                                        layer="override", value=[0.25, -1.9, 0.07])])
            for action in ("plan", "apply", "undo", "redo"):
                op = "game.editor." + action
                if action == step:
                    check = None if step == "plan" else ("game.edit.sync", target, {"action": "pull"})
                    ctx.add(op, target, params, base, panel=panel, read=check)
                    break
                item = ctx.seed(op, target, params, base)
                base = item["revision"]
                ref = "plan_id" if action == "plan" else "edit_id"
                params = {ref: item[ref]}

    for panel in ctx.spec("game.edit.resolve")["panels"]:
        target = ["conflict-" + panel]
        base = ctx.seed("game.asset.import", target, sample)["items"][0]["revision"]

        def propose(x):
            params = dict(action="propose", actor="author-" + str(x),
                          changes=[dict(entity_id="door", field="position", value=[x, 0, 0])])
            return ctx.seed("game.edit.sync", target, params, base)["items"][0]["proposal_id"]

        left, right = propose(1), propose(2)
        ctx.seed("game.edit.sync", target, dict(action="commit", proposal_id=left), base)
        reply = _request(ctx, "game.edit.sync", target[0], dict(action="commit", proposal_id=right), base=base)
        assert reply["error"]["code"] == "REVISION_CONFLICT", reply
        details = reply["error"]["details"]
        ctx.add("game.edit.resolve", target, dict(conflict_id=details["conflict_id"],
                reviewed_revision=details["revision"], choice="proposed"), details["revision"], panel=panel)
    ctx.add("game.edit.sync", [ctx.world], {"action": "pull"}, panel="*")


def _blender(ctx):
    if not ctx.blender:
        for op in ("game.blender.attach", "game.blender.detach"):
            ctx.skip(op, "需要私人 Blender 原生場景")
        return
    target = ["native"]
    script = ("import bpy, os; bpy.ops.wm.read_factory_settings(use_empty=True); "
              "bpy.ops.mesh.primitive_cube_add(); bpy.ops.wm.save_as_mainfile("
              "filepath=os.path.abspath('native.blend'),copy=True)")
    subprocess.run([ctx.blender, "--background", "--factory-startup", "--disable-autoexec",
                    "--threads", "2", "--python-exit-code", "1", "--python-expr", script],
                   cwd=ctx.path, check=True, capture_output=True, timeout=240,
                   env=dict(os.environ, BLENDER_USER_RESOURCES=str(ctx.path / "resources"),
                            TEMP=str(ctx.path), TMP=str(ctx.path)))
    ctx.seed("game.asset.import", target, dict(format="blend", blender=str(ctx.blender), path="native.blend"))
    for panel in ctx.spec("game.blender.attach")["panels"]:
        params = dict(mode="background", actor="panel-" + panel)
        session = ctx.seed("game.blender.attach", target, params)["items"][0]
        ctx.add("game.blender.attach", target, params, panel=panel)
        ctx.add("game.blender.detach", target, {"connection_id": session["connection_id"]}, panel=panel)


def _graphs(ctx):
    target = ["island.repair"]
    source = ctx.seed("game.graph.read", target, {})["items"][0]
    params = ctx.spec("game.graph.plan")["params"]
    plan = ctx.seed("game.graph.plan", target, params, source["revision"])["items"][0]
    for panel in ctx.spec("game.graph.plan")["panels"]:
        # 以新圖實際載入該入口產生的計畫，核對編譯摘要和依賴。
        new = ["repair-" + panel]
        graph = dict(source["source"], graph_id=new[0])
        ctx.add("game.graph.plan", new, {"changes": [{"op": "import", "source": graph}]}, "new",
                panel=panel, read=("game.graph.apply", new, {"plan_id": "$result.items.0.plan_id"}))
    ctx.add("game.graph.apply", target, {"plan_id": plan["plan_id"]}, panel="*",
            read=("game.graph.read", target, {}))
    ctx.add("game.graph.read", target, {"preview": {"has_fuse": True}}, panel="*")


def _worlds(ctx):
    cells = ["0,0", "1,0"]
    world = ["terrain-test"]
    plan = ctx.seed("game.world.plan", world, {"cells": cells})
    base = ctx.seed("game.world.build", world, {"plan_id": plan["plan_id"]})["revision"]
    fork = _request(ctx, "game.world.plan", world[0], dict(fork_revision=base,
                    parameters={"road_width": 7}), branch="harbor")
    assert fork["success"], fork
    built = _request(ctx, "game.world.build", world[0], {"plan_id": fork["result"]["plan_id"]}, branch="harbor")
    assert built["success"], built
    ctx.add("game.world.merge", world, dict(source_branch="harbor", ancestor_revision=base,
            mode="plan"), panel="*")
    ctx.add("game.world.inspect", world, {"cells": cells}, panel="*")
    ctx.add("game.world.plan", world, dict(cells=cells, parameters={"population": 1200}), panel="*")
    for panel in ctx.spec("game.world.build")["panels"]:
        other = ["build-" + panel]
        plan = ctx.seed("game.world.plan", other, {"cells": cells})
        ctx.add("game.world.build", other, {"plan_id": plan["plan_id"]}, panel=panel)
        runtime = ctx.seed("game.runtime.create", world, {"fixture": "counter", "seed": 7})
        instance = [runtime["items"][0]["instance_id"]]
        ctx.add("game.world.stream", instance, dict(tick=1, sources=[dict(source_id="camera", cells=["0,0"])]),
                panel=panel, read=("game.world.inspect", instance, {"residency": True}))
        sample = dict(tick=1, positions=[[128, 128, 0]], fields=["climate"])
        ctx.add("game.world.sample", instance, sample, panel=panel, read=("game.world.sample", instance, sample))


def build(ctx):
    world = [ctx.world]
    sample = dict(format="gltf", path=str(ctx.repo / "game/editor/sample.gltf"))
    base = ctx.seed("game.asset.import", world, sample)["items"][0]["revision"]
    sources = dict(sources=[dict(asset_id=ctx.world, revision=base)])
    manifest = ctx.seed("game.asset.compile", world, sources)["items"][0]["manifest_digest"]
    for panel in ctx.spec("game.asset.import")["panels"]:
        target = ["import-" + panel]
        ctx.add("game.asset.import", target, sample, panel=panel, read=("game.asset.inspect", target, {}))
        ctx.add("game.asset.export", world, dict(format="glb", path=panel + ".glb", revision=base), panel=panel)
        ctx.add("game.asset.compile", ["compiled-" + panel], sources, panel=panel)
    ctx.add("game.asset.verify", world, {"manifest_digest": manifest}, panel="*")
    ctx.add("game.asset.inspect", world, {"revision": base}, panel="*")
    _sessions(ctx)
    _edits(ctx, sample)
    _blender(ctx)
    _graphs(ctx)
    _worlds(ctx)


def compare(case, result, reading):
    op = case["operation"]
    if op in ("game.editor.attach", "game.editor.checkpoint", "game.editor.recover", "game.editor.layout"):
        saved, loaded = result["items"][0], reading["items"][0]
        assert all(value == loaded[key] for key, value in saved.items())
        def session(item):
            return {k: item[k] for k in saved
                    if k not in ("editor_session_id", "checkpoint_id", "saved_at", "working_copy")}
        return session(saved), session(loaded)
    if op == "game.editor.history":
        assert result == reading
        def history(data):
            return [{k: v for k, v in row.items() if k not in (
                "editor_session_id", "checkpoint_id", "saved_at", "working_copy")} for row in data["items"]]
        return history(result), history(reading)
    if op in ("game.editor.apply", "game.editor.undo", "game.editor.redo"):
        # 版本包含本機副本路徑與交易識別。先在原副本核對，再以改動和實際欄位跨入口比對。
        event, pulled = result["items"][0], reading["items"][0]
        assert event["revision"] == result["revision"] == pulled["revision"]
        last = pulled["events"][-1]
        assert event["transaction_id"] == last["transaction_id"]
        assert event["changes"] == last["changes"] and event["changes"]
        actual = [dict(c, value=pulled["fields"][c["entity_id"]][c["field"]]) for c in last["changes"]]
        return (dict(scene=event["scene_id"], changes=event["changes"]),
                dict(scene=pulled["scene_id"], changes=actual))
    if op == "game.asset.import":
        first, second = result["items"][0], reading["items"][0]
        assert first["revision"] == second["revision"]
        assert set(first["entities"]) == set(second["source_map"])
        fields = ("asset_id", "source_digest", "dependencies", "metadata", "losses")
    elif op in ("game.graph.plan", "game.graph.apply"):
        first, second = result["items"][0], reading["items"][0]
        fields = ("graph_id", "semantic_digest", "layout_digest", "source_map", "dependencies")
        if op == "game.graph.apply":
            fields += ("revision",)
    elif op == "game.world.stream":
        assert result["committed"] and result["active"] == ["0,0"]
        first, second = result, reading
        fields = ("tick", "revision", "active", "ready")
    elif op == "game.asset.compile":
        def compiled(data):
            if isinstance(data, list):
                return [compiled(item) for item in data]
            if isinstance(data, dict):
                return {k: compiled(v) for k, v in data.items() if k not in ("elapsed_ms", "peak_python_bytes")}
            return data
        return compiled(result), compiled(reading)
    elif op in ("game.blender.attach", "game.blender.detach"):
        def connection(data):
            item = data["items"][0]
            assert item["status"] == ("connected" if op.endswith(".attach") else "offline")
            assert Path(item["working_copy"]).parent.name == item["connection_id"]
            return {k: v for k, v in item.items() if k not in ("connection_id", "working_copy")}
        return connection(result), connection(reading)
    else:
        return result, reading
    return {k: first[k] for k in fields}, {k: second[k] for k in fields}

