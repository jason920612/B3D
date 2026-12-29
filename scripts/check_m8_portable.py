"""M08-A04 兩個固定包、兩個獨立試玩，執行期只帶 b3d-game.exe 和資產。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from b3d import cli, game, store
from b3d.m8_exchange import IDENTITY, export_asset


def main():
    out = ROOT/".runtime"/"m8"/"evidence"/uuid4().hex
    author = out/"author"
    author.mkdir(parents=True)
    print(out,flush=True)
    store.init(author,"M08")
    logs = out/"requests.jsonl"

    def record(q, reply):
        with logs.open("a",encoding="utf8") as log:
            log.write(json.dumps([q,reply],ensure_ascii=False)+"\n")

    def request(op,target,**params):
        q = dict(protocol="1.0",request_id=uuid4().hex,operation="game."+op,targets=[target],
                 workspace="portable",branch="main",parameters=params)
        return q

    def author_call(op,target,base=None,**params):
        q = request(op,target,**params)
        q["workspace"] = str(author)
        q["options"] = {"idempotency_key":uuid4().hex}
        if base:
            q["base_revision"] = base
        cli.validate(q)
        reply = game.dispatch(author,q)
        record(q,reply)
        return reply["items"][0]

    def compile_version(name,color,base=None):
        path = author/(name+".glb")
        model = dict(nodes={"Lamp":dict(name="Lamp",matrix=IDENTITY,parent=None,visible=True,
                                      mesh="plane",materials=["paint"],components={},source={})},
                     meshes={"plane":dict(positions=[[0,0,0],[2,0,0],[0,1,0]],indices=[0,1,2],
                                          normals=[[0,0,1]]*3,uv=[[0,0],[1,0],[0,1]],slots=[0])},
                     materials={"paint":dict(base_color=color,texture=None,metallic=0,roughness=.5)},
                     textures={})
        export_asset(model,path,{})
        source = author_call("asset.import","lamp",base,format="glb",path=str(path),authorized=True)
        assert sha256(path.read_bytes()).hexdigest()==source["source_digest"]
        report = author_call("asset.compile","island",release=True,package_path=str(out/name),
                             sources=[dict(asset_id="lamp",revision=source["revision"])])
        return source["revision"],report["manifest_digest"]

    rev,old = compile_version("offline",[1,0,0,1])
    _,new = compile_version("updated",[0,0,1,1],rev)
    assert old != new
    standalone = out/"offline"
    for kind in ("blocks","manifests"):
        for path in (out/"updated"/"assets"/kind).iterdir():
            dest = standalone/"assets"/kind/path.name
            if not dest.exists():
                shutil.copyfile(path,dest)
    binary = standalone/"b3d-game.exe"
    shutil.copyfile(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/".runtime/game/build/b3d-game.exe",binary)

    def play(op,target,**params):
        q = request(op,target,**params)
        proc = subprocess.run([binary,"--root",standalone],cwd=standalone,input=(json.dumps(q)+"\n").encode(),
                              capture_output=True,timeout=90,env={"SystemRoot":os.environ["SystemRoot"],
                              "PATH":os.environ["SystemRoot"]+"\\System32","TEMP":str(out),"TMP":str(out)})
        reply = json.loads(proc.stdout)
        record(q,reply)
        assert reply["success"],reply
        return reply["result"]["items"][0]

    for manifest in (old,new):
        assert play("asset.verify","island",manifest_digest=manifest)["verified"]
    runs = [play("play.start","island",mode="headless",manifest_digest=old,seed=42)["instance_id"]
            for _ in range(2)]
    assert runs[0]!=runs[1]
    for run in runs:
        play("player.bind",run,player_id="p1",controller="cli",until_tick=120)
        play("input.submit",run,player_id="p1",input_seq=1,target_tick=1,actions=[dict(action="move",value=[1,0])])
    play("play.update",runs[0],manifest_digest=new,target_tick=3)
    rows = []
    for tick,steps in [(2,2),(3,1),(6,3)]:
        items = [play("play.step",run,expected_tick=tick-steps,ticks=steps) for run in runs]
        assert [item["manifest_digest"] for item in items]==[new if tick>=3 else old,old]
        positions = [item["observation"]["position_m"] for item in items]
        assert positions[0]==positions[1]
        rows.append(dict(tick=tick,positions=positions,manifests=[item["manifest_digest"] for item in items]))
    for run in runs:
        assert not play("play.stop",run)["source_updated"]
    evidence = dict(binary=sha256(binary.read_bytes()).hexdigest(),instances=runs,results=rows,
                    requests=sha256(logs.read_bytes()).hexdigest())
    (out/"result.json").write_text(json.dumps(evidence,indent=2),encoding="utf8")
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
