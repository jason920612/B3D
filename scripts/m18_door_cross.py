"""在 Windows 將兩個已解壓 GUI 產生的追蹤檔交由另一平台的 player 重播。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def wsl(path):
    if len(path.drive)!=2:
        raise ValueError("請指定 WSL 預設 /mnt 掛載的磁碟路徑。")
    return "/mnt/"+path.drive[0].lower()+path.as_posix()[2:]


def difference(a,b,tick,changes,path="observation"):
    if a==b:
        return
    if isinstance(a,dict) and isinstance(b,dict):
        for k in sorted(a.keys()|b.keys()):
            difference(a.get(k),b.get(k),tick,changes,path+"."+k)
    elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
        for x,y in zip(a,b):
            difference(x,y,tick,changes,path+"[]")
    else:
        v=changes.setdefault(path,dict(count=0,tick=tick,windows=a,linux=b))
        v["count"]+=1
        if type(a) in (int,float) and type(b) in (int,float):
            v["abs_max"]=max(v.get("abs_max",0),abs(a-b))


def compare(root):
    folders={"windows":root/"door-edit","linux":root/"door-linux-wslg"}
    dist=root/"離線 測試"
    players={s:dist/(s+"-x64")/"player"/("b3d-player"+(".exe" if s=="windows" else "")) for s in folders}
    data={s:read(path/"report.json") for s,path in folders.items()}
    out=root/"door-cross"
    out.mkdir(exist_ok=False)
    report={"directions":{},"autonomous":[]}
    for source,target in [("windows","linux"),("linux","windows")]:
        folder=folders[source]
        host=dist/(source+"-x64")/"editor/.runtime/game/build/b3d-game.exe"
        assert data[source]["runtime_sha256"]==sha(host)
        controls=[json.loads(line) for line in (folder/"gui.jsonl").read_bytes().splitlines()]
        assert len(controls)==6 and all(x["interaction"]["mapped"] and x["response"]["success"] for x in controls)
        rows=report["directions"][source+"-to-"+target]=[]
        for i,item in enumerate(data[source]["instances"]):
            path=folder/item["trace"]
            assert sha(path)==item["trace_sha256"]
            player=players[target]
            args=([player,"--headless","--replay",path] if target=="windows" else
                  ["wsl.exe","-d","Ubuntu","--",wsl(player),"--headless","--replay",wsl(path)])
            proc=subprocess.run(args,capture_output=True,timeout=180,cwd=out)
            reply=json.loads(proc.stdout)
            name=f"{source}-to-{target}-{605+i}.json"
            (out/name).write_text(json.dumps(reply,indent=2),encoding="utf8")
            ok=bool(not proc.returncode and reply.get("replayed") and reply.get("tick")==item["final_tick"]==[5207,5205][i]
                    and item["events"][0]["tick"]==[2530,2543][i] and item["completed"]
                    and item["digest"]==reply.get("digest") and reply["observation"]["returned"] and reply["observation"]["rewards"]==1)
            rows.append(dict(x=605+i,passed=ok,input_sha256=sha(path),player_sha256=sha(player),host_sha256=sha(host),
                             tick=item["final_tick"],open_tick=item["events"][0]["tick"],source_digest=item["digest"],
                             replay_digest=reply.get("digest"),output=name,error=reply.get("error")))
            print(name,ok,reply.get("error"),flush=True)
    for i in range(2):
        paths=[folders[s]/data[s]["instances"][i]["trace"] for s in ("windows","linux")]
        with paths[0].open("rb") as a, paths[1].open("rb") as b:
            wa=json.loads(next(a))["initial"]
            lb=json.loads(next(b))["initial"]
            initial_diff=[k for k in sorted(set(wa)|set(lb)) if wa.get(k)!=lb.get(k)]
            first_diff={}
            differences={}
            for count,(one,two) in enumerate(zip(a,b,strict=True),1):
                x,y=json.loads(one),json.loads(two)
                for k in ("tick","actions","events","observation"):
                    if k=="observation":
                        for obs in [x[k],y[k]]:
                            obs.pop("instance_id",None)
                            obs.pop("manifest_digest",None)
                        difference(x[k],y[k],count,differences)
                    if x[k]!=y[k] and k not in first_diff:
                        first_diff[k]=count
            (out/f"differences-{605+i}.json").write_text(json.dumps(differences,indent=2),encoding="utf8")
            report["autonomous"].append(dict(x=i+605,initial_differences=initial_diff,ticks=count,
                                              first_differences=first_diff,observations=differences))
    report["passed"]=all(r["passed"] for records in report["directions"].values() for r in records)
    (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    print(report["autonomous"])
    assert report["passed"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    compare(parser.parse_args().folder.resolve())
