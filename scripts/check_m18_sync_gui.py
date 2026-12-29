"""M18-A03 在隔離桌面使用真正的 Blender、獨立編輯器及外部 CLI。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
from uuid import uuid4

from collab_demo import isolated

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import game, m8_store, m8_exchange, store
from game.editor.client import Client
from tests.test_m8_exchange import ruler


def stroke(out):
    """僅寫入本地檢查點，再等待建立者模擬程序失聯。"""
    from game.editor.desktop import create_window
    config = json.loads((out / "stroke.json").read_text("utf8"))
    app = create_window(config)
    deadline = time.monotonic() + 100

    def drain():
        while any(d.pending for d in app.docs):
            if time.monotonic() > deadline:
                raise TimeoutError(str(app.doc.pending))
            app.update()
            time.sleep(.02)
        app.update()

    drain()
    app.select("A")
    view = app.studio
    view.focus_object(None)
    app.update()
    view.draw()
    icon = next(i for i, hit in view.hits.items() if hit[:2] == ("A", 0))
    canvas = view.canvas
    x0, y0, x1, y1 = canvas.bbox(icon)
    x, y = (x0+x1)//2, (y0+y1)//2
    dx = round(view.scale)
    canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    canvas.event_generate("<B1-Motion>", x=x+dx, y=y)
    assert not app.doc.draft and canvas.find_withtag("preview")
    canvas.event_generate("<ButtonRelease-1>", x=x+dx, y=y)
    drain()
    assert len(app.doc.draft) == 1 and app.doc.checkpoint
    receipt = dict(checkpoint_id=app.doc.checkpoint, editor_session_id=config["editor_session_ids"][0],
                   changes=list(app.doc.draft.values()), revision=app.doc.revision,
                   input=dict(x=x, y=y, dx=dx), history=app.doc.history)
    m8_store.write(out / "stroke-ready.json", m8_store.encode(receipt))
    app.mainloop()


def exercise(out):
    from game.editor.desktop import create_window, replace, POSITION
    ws = out / "workspace"
    store.init(ws, "coast")
    branch = game.data_root(ws, "main")
    folder = branch / "assets"
    asset = ruler()
    asset["nodes"]["A"]["name"] = "Door"
    asset["nodes"]["B"]["name"] = "Lamp"
    path = out / "door.gltf"
    m8_exchange.export_asset(asset, path, {})
    # 以 M8 規範化資產新增燈光，glTF 適配器目前不支援燈光匯出。
    asset["nodes"]["B"]["light"] = {"energy": 10}
    worlds = ["harbor", "orchard"]
    heads = {w: m8_store.publish(folder, w, asset, path, {"format":"gltf"}, None)["revision"] for w in worlds}
    cli = Client(dict(workspace=str(ws), branch="main", python=sys.executable, journal=str(out)))

    def run(op, targets, params, base=None):
        response = cli.run("game." + op, targets, params, base_revision=base)
        assert response["success"], response
        return response["result"]

    def config(surface):
        cfg = run("editor.attach", worlds, {"panel":"level"})["config"]
        return dict(cfg, surface=surface)

    def wait(condition, seconds=90):
        until = time.monotonic() + seconds
        while True:
            app.update()
            if condition():
                return
            if time.monotonic() > until:
                raise TimeoutError(str(app.doc.pending))
            time.sleep(.03)

    def drain():
        wait(lambda: not any(doc.pending for doc in app.docs))
        (out / "desktop-trace.json").write_text(json.dumps(app.doc.history, indent=2), encoding="utf8")

    def play(op, target, **p):
        packet = dict(operation="game." + op, protocol="1.0", request_id=uuid4().hex,
                      targets=[target], workspace=str(ws), branch="main", parameters=p)
        _, response = game._invoke(["--root", str(branch)], json.dumps(packet).encode(),
                                   binary=binary, timeout=60)
        with (out / "play.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(request=packet, response=response)) + "\n")
        assert response["success"], response
        return response["result"]["items"][0]

    manifest = run("asset.compile", ["harbor"], {"sources":[dict(asset_id="harbor", revision=heads["harbor"])]})
    digest = manifest["items"][0]["manifest_digest"]
    instances = []
    app = create_window(config("standalone"))
    try:
        drain()
        assert len(app.docs) == 2 and app.winfo_ismapped()
        app.select("A")
        app.prop.set(POSITION)
        replace(app.value, "[3,0,0]")
        app.edit()
        drain()
        app.plan()
        drain()
        assert app.doc.plan, app.doc.history
        (out / "stroke.json").write_text(json.dumps(config("standalone")), encoding="utf8")
        with (out / "stroke.log").open("wb") as log:
            child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--stroke", str(out)],
                                     cwd=ROOT, stdout=log, stderr=log)
            try:
                wait(lambda: (out / "stroke-ready.json").exists() or child.poll() is not None, 120)
                assert child.poll() is None and (out / "stroke-ready.json").exists()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(15)
        receipt = json.loads((out / "stroke-ready.json").read_text("utf8"))
        binary = next((p for p in [ROOT / ".runtime/game/build/b3d-game.exe",
                                    ROOT / ".runtime/m10/check/b3d-game.exe"] if p.exists()), None)
        if binary:
            for seed in (1, 2):
                item = play("play.start", "harbor", mode="headless", manifest_digest=digest, seed=seed)
                instances.append(item["instance_id"])
            assert len(set(instances)) == 2

        cfg = out / "config.json"
        cfg.write_text(json.dumps(config("blender")), encoding="utf8")
        cmd = [str(ROOT / ".runtime/blender/blender.exe"), "--factory-startup", "--disable-autoexec",
               "--threads", "2", "--python-exit-code", "1", "--python", str(ROOT / "game/editor/blender.py"),
               "--python", str(ROOT / "scripts/m18_sync_probe.py"), "--", str(cfg)]
        env = {k:v for k,v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
        env.update(BLENDER_USER_RESOURCES=str(out / "prefs"), TEMP=str(out), TMP=str(out))
        with (out / "blender.log").open("wb") as log:
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=log)
            try:
                change = dict(world_id="orchard", resource_id="B", field="light", layer="override",
                              value={"energy": 80})
                plan = run("editor.plan", ["orchard"], {"changes":[change]}, heads["orchard"])
                run("editor.apply", ["orchard"], {"plan_id":plan["plan_id"]}, heads["orchard"])
                wait(lambda: proc.poll() is not None, 230)
                assert proc.returncode == 0 and (out / "blender-trace.json").exists()
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(15)
        app.apply()
        drain()
        conflict = next(reply for _, op, reply in reversed(app.doc.history) if op == "game.editor.apply")
        assert conflict["error"]["code"] == "REVISION_CONFLICT", conflict
        record = conflict["error"]["details"]
        row = record["conflicts"][0]
        assert [row[k][0] for k in ("base","current","proposed")] == [2, 1.5, 3]
        assert app.doc.draft
        base = cli.scene("harbor")["revision"]
        recovered = run("editor.recover", [receipt["editor_session_id"]],
                        dict(checkpoint_id=receipt["checkpoint_id"]))["items"][0]
        assert recovered["editor_session_id"] != receipt["editor_session_id"]
        assert recovered["revision"] == heads["harbor"] and recovered["current_revision"] == base
        assert recovered["requires_revalidation"] and recovered["changes"] == receipt["changes"]
        assert cli.scene("harbor")["revision"] == base
        resolved = run("edit.resolve", ["harbor"], dict(choice="proposed",
                       conflict_id=record["conflict_id"], reviewed_revision=base), base)["items"][0]
        tx = run("edit.sync", ["harbor"], dict(action="commit", proposal_id=resolved["proposal_id"]), base)["items"][0]
        undo = run("editor.undo", ["harbor"], dict(edit_id=tx["transaction_id"]), tx["revision"])
        assert cli.scene("harbor")["nodes"]["A"]["matrix"][3] == 1.5
        run("editor.redo", ["harbor"], dict(edit_id=undo["edit_id"]), undo["revision"])
        assert cli.scene("harbor")["nodes"]["A"]["matrix"][3] == 3
        east = cli.scene("orchard")["nodes"]
        assert east["A"]["matrix"][3] == 2 and east["B"]["light"]["energy"] == 80
        for instance in instances:
            observed = play("player.observe", instance, player_id="p1")
            assert observed["manifest_digest"] == digest
        history = run("edit.sync", worlds, {"action":"pull"})
        assert [len(i["events"]) for i in history["items"]] == [4, 1]
        report = dict(history=history, instances=instances, manifest=digest, conflict=row, recovered=recovered)
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    finally:
        app.destroy()
        for instance in instances:
            play("play.stop", instance)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        parent = ROOT / ".runtime/m18"
        parent.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="sync-", dir=parent))
        print(out, flush=True)
        isolated(out, Path(__file__).resolve())
        print("GUI PASS, play instances:", json.loads((out/"report.json").read_text())["instances"])
    elif len(sys.argv) == 3 and sys.argv[1] == "--stroke":
        stroke(Path(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1])
        try:
            exercise(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
