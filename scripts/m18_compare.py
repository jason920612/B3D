"""重讀先前實測的固定資料與任務，排除新識別和量測時間，保留引用關係。"""
import hashlib
import json
import platform
from uuid import uuid4
from b3d import game
from b3d.game_commands_m18 import PANELS
from game.editor.actions import actions,digest
from tests.test_cli import invoke


def normalized(panel,data):
    ids={}
    def norm(value,key=""):
        if isinstance(value,dict):
            return {k:norm(v,k) for k,v in sorted(value.items())
                    if k not in ("elapsed_us","start_us","end_us","wait_ns")}
        if isinstance(value,list):
            return [norm(v) for v in value]
        if key in ("task_id","proposal_id","plan_id","lease_id","worker_pid","transaction_id"):
            return ids.setdefault((key,value),f"{key}-{len(ids)}")
        return value
    if panel=="ui":
        data=data["items"][0]["ui"]
    if panel=="effects":
        data={k:data["items"][0][k] for k in ("instance_id","revision")}
    if panel=="cinematic":
        data={k:data["items"][0][k] for k in ("time","channels","sequence_digest","bindings","active")}
    return norm(data)


def reread(row,workspace):
    q=dict(row["request"],request_id=uuid4().hex,workspace=str(workspace))
    task=row["response"]["result"].get("task_id")
    if task:
        q=dict(protocol="1.0",workspace=str(workspace),branch="main",operation="task.get",
               request_id=uuid4().hex,parameters={"task_id":task})
    elif row["panel"]=="effects":
        q.update(operation="game.effects.inspect",parameters={"tick":0},options={})
    elif row["panel"]=="cinematic":
        q.update(operation="game.animation.inspect",parameters={"entity_ids":["guard"],"tick":0},options={})
    elif q["operation"] not in ("game.editor.scene","game.asset.inspect","game.graph.read",
                                 "game.player.observe","game.runtime.inspect"):
        raise ValueError(q["operation"])
    _,reply=invoke("execute","--stdin",stdin=json.dumps(q))
    assert reply["success"],reply
    result=reply["result"]
    if task:
        result={"status":result["status"],**result["result"],"task_id":task}
    if row["panel"]=="cinematic":
        result={"items":[result["items"][0]["cinematic"]]}
    return normalized(row["panel"],result), dict(request=q,response=reply)


def compare(folder):
    def read(file):
        return json.loads((folder/file).read_text(encoding="utf8"))
    blender=read("probe/trace.json")
    traces={"cli":read("cli.json"),"standalone":read("standalone.json"),"blender":blender["cases"]}
    cases=read("cases.json")
    assert [c["panel"] for c in cases]==PANELS
    with (folder/"probe/blender.jsonl").open(encoding="utf8") as journal:
        assert json.loads(next(journal))["request"]["operation"]=="game.editor.actions"
        catalog=json.loads(next(journal))["response"]["result"]["digest"]
    assert digest(actions())==catalog, "CLI 目錄已變更，請重跑驗收"
    lock=read("lock.json")
    assert lock["catalog"]==catalog
    assert lock["runtime_sha256"]==hashlib.sha256(game.runtime_binary("game.play.start").read_bytes()).hexdigest()
    base=traces["cli"][0]["response"]["result"]["revision"]
    world=cases[0]["targets"][0]
    evidence=game.data_root(folder/"baseline","main")/"editor/evidence"
    evidence.mkdir(exist_ok=True,parents=True)
    report=dict(world=world,revision=base,catalog=catalog,platform=platform.platform(),lock=lock,
                blender_version=blender["version"],cases=[])
    for index,case in enumerate(cases):
        panel=case["panel"]
        summary=dict(panel=panel,operation=case["operation"],surfaces={})
        for surface,rows in traces.items():
            row=rows[index]
            req=row["request"]
            assert row["panel"]==panel and req["operation"]==case["operation"]
            assert req.get("targets",[])==case.get("targets",[]) and req["parameters"]==case["parameters"]
            assert req.get("base_revision")==case.get("base_revision")
            assert req["request_id"]==row["response"]["request_id"] and row["response"]["success"]
            state=normalized(panel,row["response"]["result"])
            reopened,reading=reread(row,folder/surface)
            assert state==reopened,(surface,panel,"reopen",str(reopened)[:160])
            trace=dict(row,surface=surface,world_id=world,revision=base,catalog=catalog,
                       case_id=digest(case),semantic=state,reopened=reopened,reading=reading)
            (evidence/f"{surface}-{panel}.json").write_text(json.dumps(trace),encoding="utf8")
            summary["surfaces"][surface]=dict(request_id=req["request_id"],semantic=digest(state),
                                               reopened=digest(reopened))
        summary["matched"]=len({v["semantic"] for v in summary["surfaces"].values()})==1
        print(panel,summary["matched"],flush=True)
        report["cases"].append(summary)
    query=dict(protocol="1.0",request_id=uuid4().hex,workspace=str(folder/"baseline"),branch="main",
               operation="game.editor.parity",targets=[world],parameters={"panels":PANELS})
    _,reply=invoke("execute","--stdin",stdin=json.dumps(query))
    assert reply["success"],reply
    (folder/"parity.json").write_text(json.dumps(reply,indent=2),encoding="utf8")
    report.update(matched=sum(bool(r["matched"]) for r in report["cases"]),surface_count=len(traces))
    (folder/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    assert report["matched"]==18
    assert all(c["operation"] in item["passed"] for c,item in zip(cases,reply["result"]["items"]))
