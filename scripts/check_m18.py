"""以可捨棄工作空間查核 M18 進程、跨世界草稿、檢查點與還原。"""
import argparse
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from b3d import store, game, m8_store
from b3d.game_commands_m18 import PANELS
from game.editor.client import Client


def run(workspace, launcher, report):
    store.init(workspace, "coast")
    matrix = [int(i%5==0) for i in range(16)]
    native = dict(nodes={"door":{"matrix":matrix,"materials":[]}},meshes={},textures={},materials={})
    source = workspace / "door.json"
    source.write_bytes(m8_store.encode(native))
    folder = game.data_root(workspace,"main") / "assets"
    base = m8_store.publish(folder,"harbor",native,source,{},None)["revision"]
    result = subprocess.run([*launcher,"open","--workspace",str(workspace),"--world","harbor",
                             "--world","orchard","--json"],capture_output=True,timeout=150)
    if result.returncode:
        raise RuntimeError(result.stdout.decode()+result.stderr.decode())
    opened = json.loads(result.stdout)["result"]
    report["opened"] = opened
    config = opened["config"]
    if len(launcher)==1 and (Path(launcher[0]).parent / "python").exists():
        assert Path(config["python"]).resolve() == Path(launcher[0]).parent / "python/python.exe"
    first, second = config["editor_session_ids"]
    client = Client({**config,"surface":"cli"})
    trace = report["trace"]
    def check(op, targets, params, rev=None):
        reply = client.run("game.editor."+op,targets,params,rev)
        trace.append(dict(operation=op,targets=targets,parameters=params,reply=reply))
        assert reply["success"],reply
        return reply["result"]
    try:
        assert client.scene("harbor")["revision"] == base
        restored = check("layout",[first],dict(panel="terrain",views=[{"panel":"absent"}]))
        assert restored["items"][0]["missing_panels"] == ["absent"]
        change = dict(world_id="harbor",resource_id="door",field="position",layer="override",value=[2,0,0])
        saved = check("checkpoint",[first,second],dict(changes=[change],cursor=5))
        assert saved["items"][1]["changes"] == []
        cp = saved["items"][0]["checkpoint_id"]
    finally:
        # 僅終止剛由本次驗收建立的可捨棄視窗。
        os.kill(opened["pid"],signal.SIGTERM)
    updated = check("plan",["harbor"],dict(changes=[{**change,"value":[3,0,0]}]),base)
    applied = check("apply",["harbor"],dict(plan_id=updated["plan_id"]),base)
    history = check("history",["harbor"],{})
    assert any(row["checkpoint_id"]==cp and row["change_count"]==1 for row in history["items"])
    recovered = check("recover",[first],dict(checkpoint_id=cp))["items"][0]
    assert recovered["editor_session_id"] != first and recovered["cursor"] == 5
    assert recovered["changes"] == [change] and recovered["revision"] == base
    assert recovered["current_revision"] == applied["revision"] and recovered["requires_revalidation"]
    assert client.scene("harbor")["nodes"]["door"]["matrix"][3] == 3
    assert check("inspect",[second],{})["items"][0]["changes"] == []
    coverage = check("parity",["harbor"],dict(panels=PANELS))
    assert len(coverage["items"]) == 18 and all(not r["complete"] for r in coverage["items"])
    report["actions"] = len(client.actions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--launcher",type=Path)
    parser.add_argument("--report",type=Path)
    args = parser.parse_args()
    launch = [str(args.launcher.resolve())] if args.launcher else [sys.executable,str(ROOT/"game/editor/launcher.py")]
    report = dict(platform=platform.platform(),python=sys.version,launcher=launch,trace=[])
    with TemporaryDirectory(prefix="editor-") as folder:
        run(Path(folder)/"ws",launch,report)
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True)
        with args.report.open("x",encoding="utf8") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2)
    print(json.dumps(dict(passed=True,actions=report["actions"],steps=len(report["trace"]))))
