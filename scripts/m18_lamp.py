"""M20-A04。透過解壓後的 Tk 編輯器操作路燈，另開 CLI 讀回並核對編譯包及試玩畫面。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

WORLD = "street_lamp"
WINDOWS = os.name == "nt"
HERE = Path(__file__).resolve()
LIGHTS = [
    dict(type="POINT",kind="point",unit="cd",intensity=120,color=[1,.5,.1]),
    dict(type="POINT",kind="point",unit="cd",intensity=320,color=[.1,.6,1]),
]
POSITIONS=[[-10,29,2.6],[-10,35,2.6]]


def write(path,value):
    with path.open("x",encoding="utf8") as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False)


def log(path,value):
    with path.open("a",encoding="utf8") as stream:
        stream.write(json.dumps(value)+"\n")


def sha(file):
    return sha256(file.read_bytes()).hexdigest()


def gui(dist,output,workspace,source,legacy):
    sys.path.insert(0,str(dist))
    from game.editor.client import Client
    from game.editor.desktop import create_window
    sys.path.insert(0,str(HERE.parent))
    from m18_desktop_cases import Recorder,run_case,wait_for_ui
    client=Client({"workspace":str(workspace),"python":sys.executable})
    write(output/"actions.json",client.actions)
    imported=client.run("game.asset.import",[WORLD],dict(format="gltf",path=str(source),allow_loss=legacy))
    write(output/"import.json",imported)
    assert imported["success"],imported
    attach=client.run("game.editor.attach",[WORLD],{"panel":"level"})
    config=attach["result"]["config"]
    config.update(surface="standalone",actions=client.actions)
    app=create_window(config,Recorder(config))
    errors=[]
    app.report_callback_exception=lambda kind,value,tb:errors.append(repr(value))
    wait_for_ui(app,errors,100)

    def run(panel,op,base=None,**params):
        case=dict(panel=panel,operation="game."+op,targets=[WORLD],parameters=params)
        if base:
            case["base_revision"]=base
        row=run_case(app,case,errors,100)
        log(output/"gui.jsonl",row)
        assert row["interaction"]["mapped"] and row["response"]["success"], row
        return row["response"]["result"]

    def edit(revision,**values):
        changes=[dict(world_id=WORLD,resource_id=WORLD,field=key,layer="override",value=value)
                 for key,value in values.items()]
        plan = run("lighting","editor.plan",revision,changes=changes)
        commit = run("lighting","editor.apply",revision,plan_id=plan["plan_id"])
        return commit["revision"]

    def preview(revision,index):
        source=client.scene(WORLD)
        node=source["nodes"][WORLD]
        assert node.get("light")== (None if legacy else LIGHTS[index]) and source["asset_revision"]==revision
        assert [node["matrix"][i] for i in (3,7,11)]==POSITIONS[index]
        mat=source["materials"][node["materials"][0]]
        assert mat["base_color"][:3]==LIGHTS[index]["color"]
        if not legacy:
            app.select(WORLD)
            for field,expected in (("light",LIGHTS[index]),("base_color",mat["base_color"]),
                                   ("position",POSITIONS[index])):
                app.prop.set(field)
                app.prop.event_generate("<<ComboboxSelected>>")
                wait_for_ui(app,errors,100)
                displayed=json.loads(app.value.get("1.0","end"))
                assert displayed==expected,(field,displayed,expected)
                log(output/"inspector.jsonl",dict(revision=revision,field=field,value=displayed))
        compiled=run("assets","asset.compile",sources=[dict(asset_id=WORLD,revision=revision)])
        digest=compiled["items"][0]["manifest_digest"]
        result=run("play","play.start",manifest_digest=digest,mode="headless",seed=42)
        return dict(revision=revision,manifest=digest,instance=result["items"][0]["instance_id"],
                    position=POSITIONS[index],light=node.get("light"),base_color=mat["base_color"])

    try:
        source=client.scene(WORLD)
        base=source["asset_revision"]
        if "light" not in source["nodes"][WORLD]:
            assert legacy, "編輯器未匯入 KHR_lights_punctual"
        initial=preview(base,0)
        revision=edit(base,position=POSITIONS[1],base_color=LIGHTS[1]["color"]+[1],
                      **({} if legacy else {"light":LIGHTS[1]}))
        assert revision!=base
        changed=preview(revision,1)
        assert changed["manifest"]!=initial["manifest"]
        write(output/"versions.json",[initial,changed])
    finally:
        app.close_window()


def materialize(folder,version,target):
    # 由已核對的不可變區塊組裝 --content 輸入，不重新匯入 glTF。
    def block(group,key):
        file=folder/group/key
        assert sha(file)==key
        return json.loads(file.read_bytes())
    manifest=block("manifests",version["manifest"])
    assert manifest["sources"][0]["revision"]==version["revision"]
    scene={}
    for group,refs in manifest["blocks"].items():
        scene[group]={k:block("blocks",v)["value"] for k,v in refs.items()}
    node=scene["nodes"][WORLD]
    assert node.get("light")==version["light"]
    assert [node["matrix"][i] for i in (3,7,11)]==version["position"]
    assert scene["materials"][node["materials"][0]]["base_color"]==version["base_color"]
    write(target,scene)


def verify(dist,out,source,legacy,backend):
    python=dist/"python/python.exe" if WINDOWS else Path(sys.executable)
    root=dist/".runtime/game/build"
    player=root/("b3d-island.exe" if WINDOWS else "b3d-island")
    host=root/"b3d-game.exe"
    report=dict(legacy=legacy,host=sha(host),player=sha(player),source=sha(source),bundled=source.is_relative_to(dist),
                backend=backend,passed=False)
    manifest = dist/"manifest.json"
    if manifest.exists():
        meta=json.loads(manifest.read_bytes())
        files={row["path"]:row["sha256"] for row in meta["files"]}
        assert meta["product"]=="editor"
        for path in (host,player,source) if report["bundled"] else (host,player):
            assert sha(path)==files[path.relative_to(dist).as_posix()],path
        report.update(manifest_sha256=sha(manifest),build_id=meta["build_id"],platform=meta["platform"])
    env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONUTF8":"1"}
    if WINDOWS:
        env["PATH"]=os.pathsep.join([str(python.parent),str(Path(os.environ["SystemRoot"])/"System32")])
        env.pop("PYTHONPATH",None)
    for key in ("PYTHONHOME","B3D_BLENDER","BLENDER_PATH"):
        env.pop(key,None)
    def execute(cmd,cwd=dist):
        proc=subprocess.run(cmd,cwd=cwd,env=env,capture_output=True,timeout=150)
        if not proc.stdout:
            raise RuntimeError((cmd,proc.returncode,proc.stderr[-1200:]))
        return json.loads(proc.stdout)
    def cli(*args,expected=True):
        reply=execute([python,"-B","-m","b3d",*args,"--json"])
        log(out/"cli.jsonl",dict(args=list(map(str,args)),reply=reply))
        assert reply.get("success")==expected,reply
        return reply["result"] if expected else reply["error"]

    write(out/"player.json",execute([player,"--capabilities"],out))
    with TemporaryDirectory(prefix="B3D-lamp-") as tmp:
        ws=Path(tmp)/"ws"
        cli("workspace","init",WORLD,"--path",ws)
        flags=["--workspace",ws]
        command=[python,"-B",HERE,dist,"--output",out,"--source",source,"--gui",ws]
        if legacy:
            command.append("--legacy")
        subprocess.run(command,cwd=dist,env=env,check=True,timeout=300)
        versions=report["versions"]=json.loads((out/"versions.json").read_bytes())
        assets=ws/".b3d/game"/sha256(b"main").hexdigest()/"assets"
        latest=cli("game","editor","scene",WORLD,*flags)["items"][0]
        assert latest["revision"]==latest["asset_revision"]==versions[-1]["revision"]
        assert latest["nodes"][WORLD].get("light")==versions[-1]["light"]
        failure=cli("game","asset","export",WORLD,"--format","blend","--revision",latest["revision"],
                    "--path",ws/"missing.blend","--blender",ws/"absent/blender.exe",*flags,expected=False)
        report["missing_blender"]=failure["code"]
        assert failure["code"]=="MISSING_DEPENDENCY",failure
        for index,v in enumerate(versions):
            instance=v["instance"]
            try:
                cli("game","asset","verify",WORLD,"--manifest-digest",v["manifest"],*flags)
                cli("game","play","step",instance,"--ticks","1",*flags)
                actual=cli("game","play","entities",instance,"--entity-ids",'["street_lamp"]',*flags)["items"][0]
                assert actual["manifest_digest"]==v["manifest"] and actual["tick"]==1
                entity=actual["entities"][WORLD]
                assert entity["position_m"]==v["position"]
                v["observed"]=entity
                dest=out/("after" if index else "before")
                materialize(assets,v,dest.with_suffix(".json"))
                capture=Path(tmp)/(dest.name+".bmp")
                rendered=execute([player,"--backend",backend,"--content",dest.with_suffix(".json"),
                                  "--frames","1","--capture",capture],out)
                write(dest.with_suffix(".player.json"),rendered)
                assert capture.read_bytes()[:2]==b"BM" and rendered["renderer"]["frames"]==1
                shutil.copyfile(capture,dest.with_suffix(".bmp"))
                v["capture_sha256"]=sha(capture)
                if not legacy:
                    light=entity["lighting"]
                    assert light["position"]==v["position"] and light["unit"]=="cd"
                    assert light["color"]==v["light"]["color"]
                    assert abs(light["ground_lux"]-v["light"]["intensity"]/2.6**2)<1e-5
                    assert any(row["id"]==WORLD and row["ground_lux"]==light["ground_lux"]
                               for row in rendered["authored_lights"])
            finally:
                cli("game","play","stop",instance,*flags)
        assert versions[0]["capture_sha256"]!=versions[1]["capture_sha256"]
    assert report["source"]==sha(source)
    report.update(passed=True,source_unchanged=True,photometry_verified=not legacy)
    write(out/"report.json",report)
    print(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--source",type=Path)
    parser.add_argument("--legacy",action="store_true")
    parser.add_argument("--backend",default="software",choices=["software","d3d12","vulkan"])
    parser.add_argument("--gui",type=Path)
    args=parser.parse_args()
    dist=args.dist.resolve()
    source=(args.source or dist/"game/editor/street_lamp.gltf").resolve(strict=True)
    out=args.output.resolve()
    if args.gui:
        gui(dist,out,args.gui,source,args.legacy)
    else:
        out.mkdir(parents=True)
        verify(dist,out,source,args.legacy,args.backend)
