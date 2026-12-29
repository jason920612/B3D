"""彙整同版 M18 驗收。各組使用自己的基準，不拼接不同組的入口或重讀證據。"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def fingerprints(folder):
    sources = folder / "kit/game/editor"
    return {name: hashlib.sha256((sources/name).read_bytes()).hexdigest()
            for name in ("blender.py","client.py","parity.py","desktop.py")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def catalog(folder):
    lock = read(folder / "lock.json")
    actions = read(folder / "actions.json")
    raw = json.dumps(actions, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(hashlib.sha256(raw).hexdigest() == lock["catalog"], "actions.json 與 lock.json 目錄摘要不同")
    runtime = lock["runtime_sha256"]
    require(isinstance(runtime, str) and len(runtime) == 64 and len(bytes.fromhex(runtime)) == 32,
            "runtime_sha256 格式錯誤")
    pairs = [(p, row["operation"]) for row in actions for p in row["panels"]]
    require(pairs and len(set(pairs)) == len(pairs)
            and len({op for _, op in pairs}) == len(actions)
            and all(isinstance(v, str) and v for pair in pairs for v in pair), "目錄有空白或重複登錄")
    return lock, set(pairs)


def selection(folder, surface, expected):
    if surface == "standalone":
        rows = read(folder / "standalone.json")
    else:
        trace = read(folder / "probe/trace.json")
        require(trace["background"] is False and trace["windows"] > 0, "沒有實際 Blender 視窗")
        rows = trace["cases"]
    seen, selected = set(), set()
    errors = []
    for row in rows:
        panel, op = pair = row["panel"], row["operation"]
        event = row.get("interaction") or {}
        ok = (row.get("selected") is True and "driver_error" not in row
              and event.get("panel") == panel and event.get("selected_operation") == op)
        if surface == "standalone":
            bounds = event.get("bounds") or []
            ok = (ok and event.get("mapped") is True and event.get("search_all") is False
                  and "choose_button.invoke" in event.get("events", [])
                  and len(bounds) == 4 and bounds[2] > 0 and bounds[3] > 0)
        else:
            ok = (ok and event.get("operator") == "b3d.editor" and event.get("search") == ""
                  and op in event.get("buttons", []) and event.get("actions") == [op])
        if pair in seen or pair not in expected or not ok:
            selected.discard(pair)
            reason = "duplicate" if pair in seen else row.get("driver_error", "invalid_selection")
            errors.append(dict(surface=surface, panel=panel, operation=op, reason=reason))
        else:
            selected.add(pair)
        seen.add(pair)
    return selected, errors


def group_results(folder, lock, expected):
    require(catalog(folder) == (lock, expected), "目錄或原生宿主版本不同，未合計")
    report = read(folder / "report.json")
    require(report["lock"] == lock, "report.json 版本不同，未合計")
    parity = read(folder / "parity.json")
    require(not parity.get("invalid_files"), "parity.json 有無效證據檔")
    accepted, panels = set(), set()
    worlds = set()
    for item in parity["items"]:
        require(item["catalog"] == lock["catalog"] and item["revision"] == report["revision"],
                "parity.json 目錄或基準不同，未合計")
        worlds.add(item["world_id"])
        panel = item["panel"]
        require(panel not in panels, "重複的面板查核")
        panels.add(panel)
        for op in item["passed"]:
            require((panel, op) in expected and (panel, op) not in accepted, "查核動作不在目錄或重複")
            accepted.add((panel, op))
    require(len(worlds) == 1, "各組需有唯一驗收世界")
    cases = defaultdict(list)
    ids = set()
    for case in report["cases"]:
        pair = case["panel"], case["operation"]
        key = case["case_id"]
        require(pair in expected and isinstance(key, str) and key and key not in ids,
                "測例未登錄、未命名或重複")
        ids.add(key)
        cases[pair].append(dict(case_id=key, matched=case["matched"] is True))
    require(accepted.issubset(cases), "parity.json 有未列入 report.json 的通過項")
    info = dict(group=report["group"], revision=report["revision"], sources=fingerprints(folder),
                blender=report["blender_version"],world_id=worlds.pop(), skipped=report["skipped"], cases=len(ids))
    attempts = {}
    for pair, rows in cases.items():
        passed = pair in accepted and all(row["matched"] for row in rows)
        attempts[pair] = dict(group=info["group"], revision=info["revision"], world_id=info["world_id"],
                              cases=rows, parity=pair in accepted, passed=passed)
    info["passed_pairs"] = sum(a["passed"] for a in attempts.values())
    return info, attempts


INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError)


def summarize(folder, groups):
    lock, expected = catalog(folder)
    cli = read(folder/"catalog-cli.json")
    req, reply = cli["request"], cli["response"]
    require(req["operation"] == "game.editor.actions" and req["parameters"] == {}
            and req["request_id"] == reply["request_id"] and reply["success"] is True
            and reply["result"]["digest"] == lock["catalog"]
            and reply["result"]["items"] == read(folder/"actions.json"),
            "CLI 未列出完整的登錄目錄")
    selected, errors = {}, []
    for surface in ("standalone", "blender"):
        try:
            selected[surface], problems = selection(folder, surface, expected)
            errors.extend(problems)
        except INVALID as exc:
            selected[surface] = set()
            errors.append(dict(surface=surface, reason=str(exc)))

    entries, attempts = [], defaultdict(list)
    for group in groups:
        try:
            info, records = group_results(group, lock, expected)
            require(all(info["group"] != prior["group"] for prior in entries), "重複驗收組，未合計")
            entries.append(info)
            for pair, attempt in records.items():
                attempts[pair].append(attempt)
        except INVALID as exc:
            errors.append(dict(folder=str(group), reason=str(exc)))

    pairs, gaps = [], []
    by_operation = defaultdict(list)
    for panel, op in sorted(expected):
        key = panel, op
        missing = [s for s, rows in selected.items() if key not in rows]
        records = attempts[key]
        passed = bool(records) and all(r["passed"] for r in records)
        pairs.append(dict(panel=panel, operation=op, selected=not missing, attempts=records, passed=passed))
        by_operation[op].append(passed)
        if missing or not passed:
            skipped = {g["group"]: g["skipped"][op] for g in entries if op in g["skipped"]}
            gaps.append(dict(panel=panel, operation=op, missing_selection=missing, skipped=skipped,
                             execution="unexecuted" if not records else "passed" if passed else "failed",
                             failed_groups=[r["group"] for r in records if not r["passed"]]))
    operations = [dict(operation=op, expected_pairs=len(rows), passed_pairs=sum(rows),
                       covered=any(rows), passed=all(rows)) for op, rows in sorted(by_operation.items())]
    summary = dict(registered_operations=len(operations), registered_pairs=len(expected), cli_pairs=len(expected),
                   standalone_pairs=len(selected["standalone"]), blender_pairs=len(selected["blender"]),
                   selected_pairs=sum(p["selected"] for p in pairs), passed_pairs=sum(p["passed"] for p in pairs),
                   covered_operations=sum(o["covered"] for o in operations),
                   passed_operations=sum(o["passed"] for o in operations))
    for group in entries:
        group["skipped"] = {key:reason for key,reason in group["skipped"].items()
                            if key in by_operation and not all(by_operation[key])}
    return dict(complete=not errors and not gaps, lock=lock, catalog_sources=fingerprints(folder),
                summary=summary, groups=entries,
                scope="independent_group_baselines", operations=operations, pairs=pairs, gaps=gaps, errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("groups", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        report = summarize(args.catalog, args.groups)
    except INVALID as exc:
        report = dict(complete=False, errors=[dict(folder=str(args.catalog), reason=str(exc))])
    output = args.catalog / "summary.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps({k: report[k] for k in ("complete", "summary", "errors") if k in report}))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
