"""用獨立宿主與固定基準，逐一記錄三種入口的動作及跨程序讀回。"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

REPO = Path(__file__).resolve().parents[1]
HOST = REPO / ".runtime/m20/breakwater/離線 測試/windows-x64/editor/.runtime/game/build"
SURFACES = ("cli", "standalone", "blender")
WORLD = "lighthouse"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def call(workspace, operation, targets, parameters, base=None, persistent=False, options=None):
    workspace = Path(workspace).resolve()
    root = workspace.parent / "kit"
    req = dict(protocol="1.0", branch="main", workspace=str(workspace), operation=operation,
               request_id=uuid4().hex, parameters=parameters)
    if targets:
        req.update(targets=targets)
    if base:
        req.update(base_revision=base)
    if persistent or operation == "game.net.transfer":
        req.update(options={"idempotency_key":req["request_id"]})
    if options:
        req.setdefault("options",{}).update(options)
    python = os.environ.get("B3D_M18_PYTHON", sys.executable)
    if operation in ("m18.record","m18.revoke_record"):
        group = "trial" if operation == "m18.record" else "revoke"
        script = (f"from m18_set_{group} import read_record;from pathlib import Path;import sys,json;"
                  "req=json.load(sys.stdin);print(json.dumps(dict(protocol='1.0',success=True,"
                  "request_id=req['request_id'],result=read_record(Path(req['workspace']),req['parameters']))))")
        args = ["-c",script]
    else:
        args = ["-m","b3d","execute","--stdin","--json"]
    proc = subprocess.run([python,"-B","-X","utf8",*args], cwd=root,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join(map(str,(root,root/"scripts")))),
                          input=json.dumps(req).encode(),capture_output=True,timeout=160)
    if not proc.stdout:
        raise RuntimeError(operation + " " + proc.stderr.decode(errors="replace")[-1500:])
    return dict(request=req,response=json.loads(proc.stdout))


def result(packet):
    reply = packet["response"]
    if not reply["success"]:
        raise ValueError(str(reply.get("error",reply))[:900])
    return reply["result"]


class Batch:
    world = WORLD
    repo = REPO

    def __init__(self, out, group, host, blender):
        from b3d import store
        from game.editor.actions import actions, digest
        self.root = out / "kit"
        self.path = out / "baseline"
        self.group = group
        self.blender = blender
        self.cases, self.skipped = [], {}
        store.init(self.path,self.world)
        catalog = actions()
        self.specs = {s["operation"]:s for s in catalog}
        self.lock = dict(catalog=digest(catalog),
                         runtime_sha256=hashlib.sha256((host/"b3d-game.exe").read_bytes()).hexdigest())
        write(out/"lock.json", self.lock)
        write(out/"actions.json", catalog)

    def spec(self, op):
        return self.specs[op]

    def seed(self, op, targets, parameters, base=None):
        return result(call(self.path,op,targets,parameters,base,self.spec(op).get("persistent")))

    def skip(self, op, reason):
        self.skipped[op] = reason

    def add(self, op, targets, parameters, base=None, panel=None, read=None, key=None):
        spec = self.spec(op)
        for name in spec["panels"] if panel == "*" else [panel or spec["panels"][0]]:
            if name not in spec["panels"]:
                raise ValueError((op,name))
            case = dict(case_id=f"{self.group}-{len(self.cases):03}", panel=name, operation=op,
                        targets=targets, parameters=parameters, key=key, read=read,
                        persistent=bool(spec.get("persistent")), writes=bool(spec.get("writes")))
            if base:
                case["base_revision"] = base
            self.cases.append(case)


def test_module(group):
    return importlib.import_module("m18_set_"+("watch" if group=="benchmark" else group))


def prepare(out, group, host, blender, stage=None):
    out.mkdir(parents=True,exist_ok=False)
    root = out/"kit"
    host_copy = root/".runtime/game/build"
    shutil.copytree(host,host_copy)
    for item in ("b3d","game/editor","scripts"):
        shutil.copytree(REPO/item,root/item,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    if stage:
        for item in ("game/editor/client.py","game/editor/parity.py","game/editor/blender.py"):
            shutil.copyfile(stage/item,root/item)
    sys.path[:0] = [str(root),str(REPO)]
    ctx = Batch(out,group,host_copy,blender)
    if group != "catalog":
        test_module(group).build(ctx)
    write(out/"cases.json",ctx.cases)
    write(out/"skipped.json",ctx.skipped)
    for surface in SURFACES:
        shutil.copytree(ctx.path,out/surface,ignore=shutil.ignore_patterns("*.lock"))
    config = result(call(out/"blender","game.editor.attach",[WORLD],{"panel":"level"}))["config"]
    config["blender"] = str(blender.resolve(strict=True))
    write(out/"blender.json",config)


def resolve(value, data):
    if isinstance(value,dict):
        return {k:resolve(v,data) for k,v in value.items()}
    if isinstance(value,(tuple,list)):
        return [resolve(v,data) for v in value]
    if isinstance(value,str) and value.startswith("$result."):
        for key in value.split(".")[1:]:
            data = data[int(key)] if isinstance(data,list) else data[key]
        return data
    return value


def record(workspace, case, row):
    if case.get('defer'):
        return
    data = result(row)
    if case["operation"] == "game.editor.open":
        from m18_set_open import close
        close(Path(workspace),row)
    if case["read"]:
        op, targets, params = resolve(case["read"],data)
    elif case["persistent"]:
        op, targets, params = "task.get",[],{"task_id":data["task_id"]}
    elif not case["writes"]:
        op, targets, params = case["operation"], case["targets"], case["parameters"]
    else:
        raise ValueError("缺少獨立讀回方式 " + case["operation"])
    row["reading"] = call(workspace,op,targets,params)
    result(row["reading"])


def normalize(value, workspace, ids, key=""):
    if isinstance(value,dict):
        return {k:normalize(v,workspace,ids,k) for k,v in sorted(value.items())
                if k not in ("start_us","end_us","elapsed_us","wait_ns","duration_us")}
    if isinstance(value,(list,tuple)):
        return [normalize(v,workspace,ids,key) for v in value]
    if key in ("task_id","proposal_id","plan_id","lease_id","worker_pid","transaction_id",
               "instance_id","execution_id") and value is not None:
        return ids.setdefault((key,value),f"{key}-{len(ids)}")
    if isinstance(value,str):
        value = value.replace(str(workspace),"$workspace").replace(workspace.as_posix(),"$workspace")
    return value


def states(group, workspace, case, row):
    data = result(row)
    if case.get("defer") and not row.get("reading"):
        record(workspace,dict(case,defer=False),row)
    reading = result(row["reading"])
    if row["reading"]["request"]["operation"] == "task.get":
        reading = {"status":reading["status"],**reading["result"],"task_id":reading["task_id"]}
        if data != reading:
            raise ValueError("task.get 回傳資料不同")
    module = test_module(group)
    if hasattr(module,"compare"):
        data,reading = module.compare(case,data,reading)
    ids = {}
    for target in case.get("targets",[]):
        ids["instance_id",target] = target
    return normalize(data,workspace,ids),normalize(reading,workspace,ids)


def run_cli(out, group):
    from m18_live import live
    cases = load(out/"cases.json")
    if group == "catalog":
        packet = call(out/"cli","game.editor.actions",[],{})
        write(out/"catalog-cli.json",packet)
        discovered = result(packet)
        if discovered["digest"] != load(out/"lock.json")["catalog"] or discovered["items"] != load(out/"actions.json"):
            raise ValueError("CLI 公開動作與已登錄目錄不符")
        return
    if group == "open":
        from m18_set_open import assert_desktop
        assert_desktop()
    if group == "network":
        from m18_set_network import guard
        guard(out/"cli")
    with live(out/"cli",cases) as batch:
        execute(out,group,batch)


def execute(out, group, cases):
    rows = []
    for case in cases:
        op = case["operation"]
        row = dict(case_id=case["case_id"],panel=case["panel"],operation=op,
                   interaction={"entry":"b3d execute --stdin"})
        if case.get("setup"):
            row["setup"] = case["setup"]
        try:
            row.update(call(out/"cli",op,case["targets"],case["parameters"],
                            case.get("base_revision"),case["persistent"]))
            record(out/"cli",case,row)
        except Exception as error:
            row["driver_error"] = repr(error)
        rows.append(row)
        print(row["case_id"],op,row.get("driver_error",""),flush=True)
        if group == "open" and row.get("driver_error"):
            write(out/"cli.json",rows)
            raise RuntimeError(row["driver_error"])
    write(out/"cli.json",rows)
    errors = []
    for case,row in zip(cases,rows):
        try:
            left,right = states(group,out/"cli",case,row)
            if left != right:
                raise ValueError(f"{str(left)[:300]} != {str(right)[:300]}")
        except Exception as error:
            errors.append((row["case_id"],row["operation"],repr(error)))
    write(out/"cli.json",rows)
    if errors:
        raise SystemExit(str(errors))


def main():
    if len(sys.argv)==3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1]).resolve(strict=True)
        if not out.is_relative_to(REPO/".runtime/m18"):
            raise ValueError("只可啟動私人測試工作區")
        return run_cli(out,"open")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=["cli","compare"])
    p.add_argument("group",choices=["catalog","sim","runtime","render","trial","editor","research","network",
                                    "open","transfer","watch","benchmark","stream","revoke"])
    p.add_argument("out",type=lambda name:Path(name).resolve())
    p.add_argument("--host",type=Path,default=HOST)
    p.add_argument("--stage",dest="candidate",type=Path,help="只在隔離測試套件套用指定的編輯器候選")
    p.add_argument("--blender",type=Path,default=REPO/".runtime/blender/blender.exe")
    args = p.parse_args()
    if not __debug__:
        p.error("不可關閉驗收斷言")
    if args.stage == "compare":
        from m18_verify import compare
        return compare(args.out,args.group)
    prepare(args.out,args.group,args.host,args.blender,args.candidate)
    if args.group == "open":
        from collab_demo import isolated
        return isolated(args.out,Path(__file__).resolve())
    run_cli(args.out,args.group)


if __name__ == "__main__":
    main()


