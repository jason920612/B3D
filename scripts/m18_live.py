"""把同一次準備呼叫的真實回覆帶進該入口表單，並在離開案例後清理測試程序。"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys

GROUPS = {"transfer","watch","benchmark","stream","revoke"}


def bind(case, packets):
    def resolve(value):
        if isinstance(value,dict):
            return {k:resolve(v) for k,v in value.items()}
        if isinstance(value,list):
            return [resolve(v) for v in value]
        if not isinstance(value,str) or not value.startswith("$setup."):
            return value
        _, source, *path = value.split(".")
        item = packets[source]["response"]["result"]
        for k in path:
            item = item[int(k)] if isinstance(item,list) else item[k]
        if not isinstance(item,str) or not item:
            raise ValueError("動態識別缺失")
        return item
    params = resolve(case["parameters"])
    if params == case["parameters"]:
        return case
    return dict(case,parameters=params,setup=packets)


@contextmanager
def live(workspace, cases):
    if not cases or cases[0].get("case_id","").split("-")[0] not in GROUPS:
        yield cases
        return
    group = cases[0]["case_id"].split("-")[0]
    workspace = Path(workspace).resolve(strict=True)
    root = workspace.parent.parent.parent.parent
    script_root = Path(__file__).resolve().parents[1]
    if (script_root not in (root, workspace.parent/"kit") or workspace.parent.parent != root/".runtime/m18"
            or workspace.name not in ("cli","standalone","blender")):
        raise ValueError("即時案例僅限本機私人副本")
    python = os.environ.get("B3D_M18_PYTHON",sys.executable)
    with (workspace.parent/(workspace.name+"-setup.log")).open("xb") as log:
        with subprocess.Popen([python,"-B","-X","utf8",str(root/"scripts/m18_live.py"),group,str(workspace)],
                              stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=log,cwd=root,
                              env=dict(os.environ,PYTHONPATH=str(root)),
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as child:
            try:
                line = child.stdout.readline()
                if not line:
                    raise RuntimeError("準備失敗，請查閱該入口的 setup.log")
                packets = json.loads(line)
                yield [bind(case, packets) for case in cases]
            finally:
                child.stdin.close()
                if child.wait(timeout=180):
                    raise RuntimeError("即時案例準備或清理失敗")


def serve(group, workspace):
    from m18_matrix import test_module
    root = Path(__file__).resolve().parents[1]
    if (group not in GROUPS or workspace.parent.parent != root/".runtime/m18"
            or workspace.name not in ("cli","standalone","blender")):
        raise ValueError("即時案例僅限本機私人副本")
    module = test_module(group)
    if hasattr(module, "session"):
        with module.session(workspace) as packets:
            print(json.dumps(packets), flush=True)
            sys.stdin.read(1)
        return
    try:
        packets = module.prepare(workspace)
        print(json.dumps(packets),flush=True)
        sys.stdin.read(1)
    finally:
        if hasattr(module,"cleanup"):
            module.cleanup(workspace)


if __name__ == "__main__":
    serve(sys.argv[1],Path(sys.argv[2]).resolve(strict=True))
