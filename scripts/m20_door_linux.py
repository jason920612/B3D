"""從已解壓 Linux 編輯器驗證互動門。需要系統 Python 3、Tk 和顯示服務。"""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile


def verify(dist, output):
    with tempfile.TemporaryDirectory(prefix="B3D 門 ") as tmp:
        out = Path(tmp)
        ws = out/"workspace"
        env = {**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONUTF8":"1"}
        for name in ("PYTHONHOME","BLENDER_PATH","B3D_BLENDER"):
            env.pop(name,None)

        def cli(*args):
            cmd = [sys.executable,"-B","-m","b3d",*map(str,args),"--json"]
            task = subprocess.run(cmd,cwd=dist,env=env,capture_output=True)
            reply = json.loads(task.stdout)
            with (output/"cli.jsonl").open("a",encoding="utf8") as stream:
                stream.write(json.dumps(dict(argv=cmd,reply=reply))+"\n")
            assert task.returncode==0 and reply["success"],reply
            return reply["result"]

        source = dist/"game/editor/tower_door.gltf"
        initial = hashlib.sha256(source.read_bytes()).hexdigest()
        cli("workspace","init","beacon","--path",ws)
        test = Path(__file__).with_name("check_m18_door.py").resolve()
        try:
            subprocess.run([sys.executable,"-B",test,dist,"--output",out,"--gui"],
                           cwd=dist,env=env,check=True,timeout=240)
        finally:
            if (out/"gui.jsonl").exists():
                (output/"gui.jsonl").write_bytes((out/"gui.jsonl").read_bytes())
        instances = json.loads((out/"instances.json").read_bytes())
        for i,item in enumerate(instances):
            flags = ["--workspace",ws]
            instance = item["instance"]
            try:
                data = cli("game","play","entities",instance,"--entity-ids",'["tower_door"]',*flags)["items"][0]
                item["position"] = data["entities"]["tower_door"]["position_m"]
                assert item["position"]==[605+i,32,1.8]
                final = cli("game","play","run",instance,"--ticks",36000,"--trace","true",*flags)["items"][0]
                item["completed"] = final["policy"]["done"] and final["observation"]["returned"]
                item["final_tick"] = final["tick"]
                item["digest"] = final["digest"]
                item["trace"] = f"tower-{605+i}.jsonl"
                shutil.copyfile(final["trace"],output/item["trace"])
                item["trace_sha256"] = hashlib.sha256((output/item["trace"]).read_bytes()).hexdigest()
                with Path(final["trace"]).open(encoding="utf8") as trace:
                    next(trace)
                    item["events"]=[e for frame in map(json.loads,trace) for e in frame["events"]
                                    if e.get("type")=="interaction.resolved" and e.get("target")=="tower_door"
                                    and e.get("result")=="success"]
                cli("game","asset","verify","beacon","--manifest-digest",item["manifest"],*flags)
            finally:
                cli("game","play","stop",instance,*flags)
        assert all(item["completed"] for item in instances)
        assert instances[0]["events"][0]["tick"]<instances[1]["events"][0]["tick"]
        assert hashlib.sha256(source.read_bytes()).hexdigest()==initial
        host = dist/".runtime/game/build/b3d-game.exe"
        report = dict(instances=instances,source_digest=initial,runtime_sha256=hashlib.sha256(host.read_bytes()).hexdigest())
        (output/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
        print([item["events"][0]["tick"] for item in instances])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    verify(args.dist.resolve(),args.output.resolve())
