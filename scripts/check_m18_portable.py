"""M18-A02 以可攜編輯器、內附 Python、實際 M8 與 M10 驗證關閉後接手。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
from uuid import uuid4


def verify(dist, out):
    app = dist / "b3d-editor.exe"
    python = dist / "python/python.exe"
    game = dist / ".runtime/game/build/b3d-game.exe"
    assert not (dist / ".runtime/blender").exists()
    workspace = out / "workspace"
    world = "lighthouse"
    env = {**os.environ, "PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1",
           "PATH":os.pathsep.join((str(python.parent),str(Path(os.environ["SystemRoot"])/"System32")))}
    for key in ("PYTHONPATH","PYTHONHOME","BLENDER_PATH","B3D_BLENDER"):
        env.pop(key,None)
    report = {"executables":{str(p.relative_to(dist)):hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (app,python,game)}}
    raw = subprocess.check_output([app,"sample","--workspace",workspace,"--json"],cwd=dist,env=env)
    opened = json.loads(raw)["result"]
    report["editor_pid"] = opened["pid"]
    instance = None

    def call(op,target,base=None,**params):
        req = dict(protocol="1.0",request_id=uuid4().hex,workspace=str(workspace),branch="main",
                   operation="game."+op,targets=[target],parameters=params)
        if base:
            req["base_revision"]=base
        if op not in ("editor.scene","player.observe","play.entities","asset.verify"):
            req["options"]={"idempotency_key":uuid4().hex}
        proc = subprocess.run([python,"-m","b3d","execute","--stdin","--json"],env=env,cwd=dist,
                              input=json.dumps(req).encode(),capture_output=True)
        reply=json.loads(proc.stdout)
        with (out/"trace.jsonl").open("a",encoding="utf8") as stream:
            stream.write(json.dumps(dict(request=req,response=reply))+"\n")
        assert reply.get("success"),reply
        return reply["result"]

    try:
        try:
            scene=call("editor.scene",world)["items"][0]
            base=scene["revision"]
            xyz=[scene["nodes"]["door"]["matrix"][i] for i in (3,7,11)]
            xyz[0]+=.25
            change=dict(world_id=world,resource_id="door",field="position",layer="override",value=xyz)
            plan=call("editor.plan",world,base,changes=[change])
            after=call("editor.apply",world,base,plan_id=plan["plan_id"])["revision"]
            assert after!=base
            compiled=call("asset.compile",world,sources=[dict(asset_id=world,revision=after)])
            digest=compiled["items"][0]["manifest_digest"]
            instance=call("play.start",world,mode="headless",manifest_digest=digest)["items"][0]["instance_id"]
            report.update(instance=instance,source=after,manifest=digest)
        finally:
            os.kill(opened["pid"],signal.SIGTERM)
        observed=call("player.observe",instance,player_id="p1")["items"][0]
        assert observed["manifest_digest"]==digest and observed["tick"]==0
        report["entities"]=call("play.entities",instance,entity_ids=["door"])["items"][0]
        assert report["entities"]["entities"]["door"]["position_m"] == xyz
        final=call("play.run",instance,ticks=36000)["items"][0]
        assert final["policy"]["done"] and final["observation"]["returned"]
        report["tick"]=final["tick"]
        report["quest"]=final["policy"]
        call("asset.verify",world,manifest_digest=digest)
    finally:
        if instance:
            call("play.stop",instance)
        (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    print(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dist",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    verify(args.dist.resolve(),args.output.resolve())
