"""逐案核實原始 GUI、CLI 請求，獨立重讀後交由產品 parity 檢查。"""
import hashlib
import sys
from pathlib import Path

from m18_matrix import REPO, WORLD, SURFACES, load, write, states, result, call
from m18_live import bind


def compare(out, group):
    root = out/"kit"
    sys.path[:0] = [str(root),str(REPO)]
    from b3d import game
    from b3d.game_commands_m18 import PANELS
    from b3d.game_editor_sync import revision
    from game.editor.actions import actions, digest
    lock = load(out/"lock.json")
    if lock["catalog"] != digest(actions()) or digest(load(out/"actions.json")) != lock["catalog"]:
        raise ValueError("驗收期間目錄已變更")
    if lock["runtime_sha256"] != hashlib.sha256(game.BINARY.read_bytes()).hexdigest():
        raise ValueError("宿主版本已變更")
    blender = load(out/"probe/trace.json")
    cases = load(out/"cases.json")
    traces = [load(out/"cli.json"), load(out/"standalone.json"), blender["cases"]]
    if not cases or any(len(rows) != len(cases) for rows in traces):
        raise ValueError("三方案例數量不符")
    baseline = out/"baseline"
    base = revision(baseline,"main",WORLD)
    evidence = game.data_root(baseline,"main")/"editor/evidence"
    evidence.mkdir(exist_ok=True,parents=True)
    report = dict(lock=lock,group=group,revision=base,blender_version=blender["version"],
                  skipped=load(out/"skipped.json"),cases=[])
    for index,case in enumerate(cases):
        summary = dict(case_id=case["case_id"],panel=case["panel"],operation=case["operation"],
                       errors={},semantics={})
        for surface,rows in zip(SURFACES,traces):
            row = rows[index]
            if any(row.get(k) != case[k] for k in ("case_id","panel","operation")):
                raise ValueError((surface,index,"案例身分不符"))
            trace = dict(row,surface=surface,world_id=WORLD,revision=base,catalog=lock["catalog"])
            try:
                bound = bind(case,row.get("setup",{}))
                if "driver_error" in row:
                    raise ValueError(row["driver_error"])
                if case["operation"] == "game.editor.open":
                    if row["close"]["exit_code"] != 0 or row["close"]["pid"] != result(row)["pid"]:
                        raise ValueError("視窗未正常關閉")
                req = row["request"]
                if (Path(req["workspace"]).resolve() != out/surface or
                    req.get("targets",[]) != case["targets"] or req["parameters"] != bound["parameters"]
                    or req.get("base_revision") != case.get("base_revision")):
                    raise ValueError("實際請求與排定案例不符")
                left,right = states(group,out/surface,bound,trace)
                trace.update(semantic=left,reopened=right)
                summary["semantics"][surface] = digest(left)
                if digest(left) != digest(right):
                    raise ValueError("重讀不符")
            except Exception as exc:
                summary["errors"][surface] = repr(exc)
            write(evidence/(surface+"-"+case["case_id"]+".json"),trace)
        report["cases"].append(summary)
    parity = result(call(baseline,"game.editor.parity",[WORLD],{"panels":PANELS}))
    write(out/"parity.json",parity)
    passed = {(item["panel"],op) for item in parity["items"] for op in item["passed"]}
    for summary in report["cases"]:
        summary["matched"] = not summary["errors"] and (summary["panel"],summary["operation"]) in passed
        if not summary["matched"]:
            print(summary["case_id"],summary["operation"],str(summary["errors"])[:400])
    report["matched"] = sum(row["matched"] for row in report["cases"])
    write(out/"report.json",report)
    print(group,report["matched"],"/",len(cases))
    if report["matched"] != len(cases) or parity["invalid_files"]:
        raise SystemExit(1)
