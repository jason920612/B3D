"""同一根版本的三份獨立副本，各面板執行一個代表動作。完整領域流程另行驗收。"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from b3d import game, store
from game.editor.actions import actions,digest
from tests.test_cli import invoke

WORLD = "lighthouse"
OPS = {a["operation"]:a for a in actions()}


def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")


def call(folder, case):
    req = {key:val for key,val in case.items() if key!="panel" and (key!="targets" or val)}
    req.update(protocol="1.0",request_id=uuid4().hex,workspace=str(folder),branch="main")
    if OPS[req["operation"]].get("persistent"):
        req.update(options=dict(idempotency_key=req["request_id"]))
    _,reply = invoke("execute","--stdin",stdin=json.dumps(req))
    return dict(panel=case.get("panel"),operation=req["operation"],request=req,response=reply,
                interaction={"entry":"b3d execute --stdin"})


def action(panel,op,target=WORLD,params=None,base=None):
    name = "game."+op
    row = dict(panel=panel,operation=name,targets=[target] if target else [],
               parameters=params if params is not None else OPS[name]["params"])
    if base:
        row["base_revision"]=base
    return row


def setup(out,blender=None):
    write(out/"lock.json",dict(catalog=digest(actions()),
          runtime_sha256=hashlib.sha256(game.runtime_binary("game.play.start").read_bytes()).hexdigest()))
    path = out/"baseline"
    store.init(path,WORLD)
    def first(op,target=WORLD,**params):
        row=call(path,action(None,op,target,params))
        assert row["response"]["success"],row
        return row["response"]["result"]["items"][0]
    base=first("asset.import",format="gltf",path=str(ROOT/"game/editor/sample.gltf"))["revision"]
    play=first("play.start",mode="headless",seed=42)["instance_id"]
    runtime=first("runtime.create",fixture="counter",seed=42)["instance_id"]
    clip={**OPS["game.animation.compile"]["params"],
          "graph_ref":dict(duration_ticks=4,markers=[dict(id="step",tick=2)])}
    seq=dict(duration_ticks=20,tracks=[dict(channel="camera",keys=[
        dict(tick=0,value="wide"),dict(tick=8,value="close")])])
    compiled=first("animation.compile",**clip,sequence_ref=seq)
    first("animation.play","shot",action="start",entity_ids=["guard"],tick=0,
          graph_digest=compiled["graph_digest"])
    first("cinematic.control","shot",action="play",tick=0,bindings={"lead":"guard"},
          sequence_digest=compiled["sequence_digest"])
    def edit(panel,key,field,value):
        return action(panel,"editor.plan",WORLD,{"changes":[dict(world_id=WORLD,resource_id=key,
                      field=field,value=value,layer="override")]},base)
    cases=[
        action("project","editor.scene"),
        action("assets","asset.inspect",WORLD,dict(revision=base)),
        edit("level","door","position",[.25,-1.9,.07]),
        action("terrain","world.plan",WORLD,dict(cells=["0,0","1,0"],parameters={"road_width":6})),
        action("procedural","world.plan",WORLD,dict(cells=["0,0"],parameters={"seed":17,"population":1200})),
        edit("prefab","handle","parent","door"),
        action("material","material.compile",None),
        action("lighting","lighting.validate",None),
        action("physics","physics.configure","physics-test"),
        action("effects","effects.configure",runtime),
        action("animation","animation.compile",WORLD,clip),
        action("cinematic","cinematic.control","shot",dict(action="seek",tick=0,time=9,
               bindings={"lead":"guard"},sequence_digest=compiled["sequence_digest"])),
        action("gameplay","graph.read","island.repair"),
        action("ui","player.observe",play,dict(player_id="p1")),
        action("audio","audio.preview"),
        action("navigation","nav.build"),
        action("play","play.step",play,dict(ticks=1)),
        action("profile","runtime.inspect",runtime)]
    write(out/"cases.json",cases)
    for surface in ("cli","standalone","blender"):
        shutil.copytree(path,out/surface,ignore=shutil.ignore_patterns("*.lock"))
    rows = []
    for case in cases:
        row = call(out/"cli",case)
        print(case["panel"],row["response"].get("error","ok"),flush=True)
        rows.append(row)
        write(out/"cli.json",rows)
    assert all(r["response"]["success"] for r in rows)
    config = call(out/"blender",action(None,"editor.attach",WORLD,{"panel":"level"}))
    data=config["response"]["result"]["config"]
    if blender:
        data["blender"]=str(blender.resolve(strict=True))
    write(out/"blender.json",data)


def gui(out,surface):
    cases = out/"cases.json"
    args = [sys.executable,"-X","utf8",str(ROOT/f"scripts/m18_{surface}_cases.py"),"--cases",str(cases)]
    if surface=="blender":
        args += ["--config",str(out/"blender.json"),"--output",str(out/"probe")]
    else:
        args += ["--workspace",str(out/"standalone"),"--world",WORLD,"--branch","main",
                 "--out",str(out/"standalone.json")]
    subprocess.run(args,cwd=ROOT,check=True)


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--blender",type=Path)
    parser.add_argument("--step",choices=["setup","desktop","blender","compare","all"],default="all")
    a=parser.parse_args()
    folder=a.output.resolve()
    if a.step in ("setup","all"):
        folder.mkdir(parents=True)
        setup(folder,a.blender)
    for name in ("desktop","blender"):
        if a.step in (name,"all"):
            gui(folder,name)
    if a.step in ("compare","all"):
        from m18_compare import compare
        compare(folder)
