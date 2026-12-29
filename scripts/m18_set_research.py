"""以固定的有序牆面補丁驗收 M18 三入口的研究流程，限制在私人 preview。"""
from hashlib import sha256
import json
import os
from pathlib import Path


BASE = "c81be7b69c3476e3dd701aa303d3093a140dc31865d643763165ee9254336fb5"
CANDIDATE = "a8600087a1d8a425119df4836d1b70188a7dbf8ad7de5b41836a9bc8026911fa"
QUERY = "game/trial/query.hpp"
SOURCES = (QUERY, "game/trial/benchmark.cpp", "scripts/build_m6.ps1")


def _digest(tree):
    data = dict(modules=["trial"], files={p: sha256(b).hexdigest() for p, b in tree.items()})
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _patch(tree):
    start, end = tree[QUERY].decode().split("    for (double left : walls)")
    fast = """    const double a = std::min(x,x+speed)-0.125;
    const double b = std::max(x,x+speed);
    for (auto it=std::lower_bound(walls.begin(),walls.end(),a);it!=walls.end() && *it<=b;++it)"""
    return start + fast + end.replace("{", "{\n        const double left = *it;", 1)


def authorize(root: Path):
    repo = Path(__file__).resolve().parents[1]
    private = repo / ".runtime/m18"
    if (os.environ.get("B3D_M18_RESEARCH") != "1" or root.name != "kit"
            or root.resolve(strict=True) != root or not root.is_relative_to(private)):
        raise PermissionError("需明示 B3D_M18_RESEARCH=1，限 .runtime/m18 下的新測試套件。")
    tree = {p: (repo / p).read_bytes() for p in SOURCES}
    if _digest(tree) != BASE or _digest({**tree, QUERY: _patch(tree).encode()}) != CANDIDATE:
        raise PermissionError("來源或補丁不符已審核的 Windows 試驗摘要。")
    for name, content in tree.items():
        path = root / name
        if path.resolve() != path:
            raise PermissionError("測試來源不可改指。")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                file.write(content)
        if path.read_bytes() != content:
            raise PermissionError("私人套件含不同的試驗來源。")
    os.environ["B3D_RESEARCH_TRUSTED_DIGEST"] = CANDIDATE
    os.environ["B3D_RESEARCH_GRANTS"] = "promote,rollback"


def build(ctx):
    authorize(ctx.root)
    base = ["baseline"]
    src = ctx.seed("game.research.source", base, dict(paths=[QUERY], modules=["trial"]))
    if src["source_digest"] != BASE:
        raise PermissionError("工作空間基準與授權基準不同。")
    file = src["files"][0]
    change = dict(action="replace", path=QUERY, old_digest=file["digest"],
                  content=_patch({QUERY: file["content"].encode()}))
    patch = ctx.seed("game.research.patch", base, dict(source_digest=BASE, modules=["trial"],
                                                      changes=[change]))
    if patch["candidate_source_digest"] != CANDIDATE:
        raise PermissionError("未授權此候選。")
    plan = ctx.seed("game.research.plan", base, dict(
        source_digest=BASE, patch_id=patch["patch_id"], suite_id="collision_v1",
        hypothesis="先限縮有序牆面的碰撞查詢範圍，保留首次撞擊時間。",
        budget=dict(max_candidates=2, max_wall_seconds=120, max_ticks_per_case=1000,
                    max_instances=1, max_storage_bytes=128 * 1024**2),
        gates={"pairs": 10}, counterexamples=["thin_wall", "moving", "unloaded"]))
    pid = plan["research_plan_id"]
    seeded = ctx.seed("game.research.build", [pid], {})
    candidate = [seeded["build_id"]]
    check = {"research_plan_id": pid}
    report = ctx.seed("game.research.validate", candidate, check)
    # 同一個計畫在每個副本再建置一次。固定種子候選供其他入口參照相同 build_id。
    ctx.add("game.research.build", [pid], {}, key=seeded["sha256"])
    ctx.add("game.research.inspect", candidate, {"fields": ["manifest", "missing", "history"]})
    if report["eligible"] and report["verdict"] == "pass":
        read = ("game.research.inspect", candidate, {"fields": ["channels"]})
        ctx.add("game.research.promote", candidate,
                dict(channel="preview", expected="baseline", validation_id=report["validation_id"]), read=read)
        ctx.add("game.research.rollback", base, dict(channel="preview", expected=candidate[0]), read=read)
    else:
        for operation in ("game.research.promote", "game.research.rollback"):
            ctx.skip(operation, "種子候選未通過碰撞驗證，保留原通道。")
    # 重新驗證使舊報告過期，因此安排在回退之後。
    ctx.add("game.research.validate", candidate, check)


def _manifest(data):
    if data["source_digest"] != CANDIDATE or data["changed_paths"] != [QUERY]:
        raise ValueError("建置的候選來源或補丁路徑不符。")
    for path, expected in data["artifacts"].items():
        if sha256(Path(path).read_bytes()).hexdigest() != expected:
            raise ValueError("建置產物摘要不符。")
    if data["artifacts"][data["executable"]] != data["sha256"]:
        raise ValueError("執行檔摘要不符。")
    return {key: data[key] for key in ("sha256", "source_digest", "source_files", "modules",
                                      "toolchain_digest", "dependencies", "patch_id", "research_plan_id")}


def _verdict(data):
    gates = data["gates"]
    if not (data["eligible"] and data["verdict"] == gates["verdict"] == "pass"
            and gates["pairs"] == 10 and gates["wrong_hits"] == 0
            and gates["interval"][1] < gates["max_p95_ratio"]
            and max(gates["peak_ratios"]) <= gates["max_peak_ratio"]):
        raise ValueError("候選本次未通過成對碰撞基準。")
    keys = ("version", "pairs", "wrong_hits", "max_p95_ratio", "max_peak_ratio", "seed", "resamples")
    return {**{key: data[key] for key in ("build_id", "source_digest", "suite_id", "research_plan_id",
                                          "scope", "eligible", "verdict", "baseline")},
            "gates": {k: gates[k] for k in keys}}


def compare(case, result, reading):
    op = case["operation"]
    if op == "game.research.build":
        if result["sha256"] != case["key"]:
            raise ValueError("候選與同來源的種子建置不一致。")
        return _manifest(result), _manifest(reading)
    if op == "game.research.inspect":
        if result["missing"] or reading["missing"]:
            raise ValueError("候選產物缺失。")
        _manifest(result["manifest"])
        return result, reading
    if op == "game.research.validate":
        return _verdict(result), _verdict(reading)
    channels = reading["channels"]
    event = channels["history"][-1]
    if not (event == result and result["build_id"] == channels["preview"] == case["targets"][0]
            and event["previous"] == case["parameters"]["expected"] and event["channel"] == "preview"
            and event["action"] == op.split(".")[-1] and "stable" not in channels):
        raise ValueError("私人預覽通道與切換事件不一致。")
    return tuple({k: v for k, v in row.items() if k != "time"} for row in (result, event))
