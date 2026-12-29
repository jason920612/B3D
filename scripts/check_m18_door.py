"""以可攜 Python 真實 Tk 編門，結束該程序後由 CLI 以相同輸入策略比較 M10 任務。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

WORLD = "beacon"


def gui(dist, out):
    sys.path.insert(0,str(dist))
    from game.editor.client import Client
    from game.editor.desktop import create_window
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from m18_desktop_cases import Recorder, run_case, wait_for_ui
    client=Client({"workspace":str(out/"workspace"),"python":sys.executable})
    source=client.run("game.asset.import",[WORLD],dict(format="gltf",path=str(dist/"game/editor/tower_door.gltf")))
    assert source["success"],source
    base=source["result"]["items"][0]["revision"]
    config=client.run("game.editor.attach",[WORLD],{"panel":"level"})["result"]["config"]
    config.update(surface="standalone",actions=client.actions)
    app=create_window(config,Recorder(config))
    errors=[]
    app.report_callback_exception=lambda kind,value,tb: errors.append(repr(value))
    wait_for_ui(app,errors,180)

    def run(panel,op,revision=None,**params):
        case=dict(panel=panel,operation="game."+op,targets=[WORLD],parameters=params)
        if revision:
            case["base_revision"]=revision
        record=run_case(app,case,errors,180)
        with (out/"gui.jsonl").open("a",encoding="utf8") as stream:
            stream.write(json.dumps(record)+"\n")
        assert record["response"]["success"],record
        return record["response"]["result"]

    def compile_and_start(revision):
        compiled=run("assets","asset.compile",sources=[dict(asset_id=WORLD,revision=revision)])
        digest=compiled["items"][0]["manifest_digest"]
        play=run("play","play.start",manifest_digest=digest,mode="headless",seed=42)
        return dict(instance=play["items"][0]["instance_id"],manifest=digest,revision=revision)

    try:
        original=compile_and_start(base)
        change=dict(world_id=WORLD,resource_id="tower_door",field="position",layer="override",
                    value=[606,32,1.8])
        plan=run("level","editor.plan",base,changes=[change])
        revision=run("level","editor.apply",base,plan_id=plan["plan_id"])["revision"]
        assert revision!=base
        moved=compile_and_start(revision)
        (out/"instances.json").write_text(json.dumps([original,moved]),encoding="utf8")
    finally:
        app.close_window()


def verify(dist,out):
    python=dist/"python/python.exe"
    binary=dist/".runtime/game/build/b3d-game.exe"
    workspace=out/"workspace"
    assert not (dist/".runtime/blender").exists()
    env={**os.environ,"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1",
         "PATH":os.pathsep.join((str(python.parent),str(Path(os.environ["SystemRoot"])/"System32")))}
    for key in ("PYTHONPATH","PYTHONHOME","BLENDER_PATH","B3D_BLENDER"):
        env.pop(key,None)
    def cli(*args,expected=True):
        cmd=[python,"-m","b3d",*args,"--json"]
        task=subprocess.run(cmd,cwd=dist,env=env,capture_output=True)
        reply=json.loads(task.stdout)
        with (out/"cli.jsonl").open("a",encoding="utf8") as stream:
            stream.write(json.dumps({"args":list(map(str,args)),"response":reply})+"\n")
        assert reply["success"]==expected,reply
        return reply["result"] if expected else reply["error"]
    cli("workspace","init",WORLD,"--path",workspace)
    subprocess.run([python,"-I","-B",str(Path(__file__).resolve()),dist,"--output",out,"--gui"],
                   cwd=dist,env=env,check=True)
    instances=json.loads((out/"instances.json").read_text())
    result=dict(runtime_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),instances=instances)
    try:
        for i,item in enumerate(instances):
            instance=item["instance"]
            flags=["--workspace",workspace]
            data=cli("game","play","entities",instance,"--entity-ids",'["tower_door"]',*flags)["items"][0]
            pos=data["entities"]["tower_door"]["position_m"]
            item["position"]=pos
            assert pos==[605+i,32,1.8]
            final=cli("game","play","run",instance,"--ticks","36000","--trace","true",*flags)["items"][0]
            item["completed"]=final["policy"]["done"] and final["observation"]["returned"]
            item["final_tick"]=final["tick"]
            item["digest"]=final["digest"]
            item["trace"]=str(Path(final["trace"]).relative_to(out))
            item["trace_sha256"]=hashlib.sha256(Path(final["trace"]).read_bytes()).hexdigest()
            with Path(final["trace"]).open(encoding="utf8") as stream:
                next(stream)
                item["events"]=[e for frame in map(json.loads,stream) for e in frame["events"]
                    if e.get("type")=="interaction.resolved" and e.get("target")=="tower_door"
                    and e.get("result")=="success"]
        failure=cli("game","asset","export",WORLD,"--format","blend","--revision",instances[1]["revision"],
                    "--path",out/"export.blend","--blender",dist/"missing/blender.exe",*flags,expected=False)
        result["missing"]=failure
        assert failure["code"]=="MISSING_DEPENDENCY",failure
        for item in instances:
            cli("game","asset","verify",WORLD,"--manifest-digest",item["manifest"],*flags)
        assert all(item["completed"] and item["events"] for item in instances),result
        assert instances[0]["events"][0]["tick"]<instances[1]["events"][0]["tick"],result
    finally:
        (out/"report.json").write_text(json.dumps(result,indent=2),encoding="utf8")
        for item in instances:
            cli("game","play","stop",item["instance"],"--workspace",workspace)
    print(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dist",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--gui",action="store_true")
    args=parser.parse_args()
    if args.gui:
        gui(args.dist.resolve(),args.output.resolve())
    else:
        args.output.mkdir(parents=True,exist_ok=False)
        verify(args.dist.resolve(),args.output.resolve())
