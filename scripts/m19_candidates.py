"""M19-A06–08。每次執行在新工作空間編譯，只授權本檔的固定查詢補丁。"""
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import store
from b3d.game import dispatch
from b3d.cli import validate


def call(ws, op, targets, **params):
    request = dict(operation="game." + op, protocol="1.0", parameters=params, request_id=uuid4().hex,
                   workspace=str(ws), branch="main", targets=targets if isinstance(targets, list) else [targets])
    validate(request)
    try:
        return dispatch(ws, request)
    except Exception as exc:
        if hasattr(exc, "details") and "log" in exc.details:
            print(exc.details["log"], file=sys.stderr)
        raise


def build(ws, variant):
    path = "game/trial/query.hpp"
    src = call(ws, "research.source", "baseline", paths=[path], modules=["trial"])
    file = src["files"][0]
    start, end = file["content"].split("    for (double left : walls)")
    fast = """    const double a = std::min(x,x+speed)-0.125;
    const double b = std::max(x,x+speed);
    for (auto it=std::lower_bound(walls.begin(),walls.end(),a);it!=walls.end() && *it<=b;++it)"""
    if variant == "miss":
        fast = fast.replace("std::max(x,x+speed)", "x")
    change = dict(path=path, action="replace", old_digest=file["digest"],
                  content=start + fast + end.replace("{", "{\n        const double left = *it;", 1))
    patch = call(ws, "research.patch", "baseline", source_digest=src["source_digest"], modules=["trial"],
                 changes=[change])
    plan = call(ws, "research.plan", "baseline", patch_id=patch["patch_id"], source_digest=src["source_digest"],
                hypothesis="以有序牆面縮短掃掠查詢，保留第一次碰撞時間", suite_id="collision_v1",
                budget={"max_wall_seconds": 600, "max_ticks_per_case": 1000, "max_instances": 1},
                gates={"pairs": 2 if variant == "short" else 10},
                counterexamples=["thin_wall", "moving", "unloaded"])
    os.environ["B3D_RESEARCH_TRUSTED_DIGEST"] = patch["candidate_source_digest"]
    result = call(ws, "research.build", plan["research_plan_id"])
    print(variant, result["build_id"], flush=True)
    return result


def create():
    d = ROOT / ".runtime" / "m19"
    d.mkdir(parents=True, exist_ok=True)
    base = Path(mkdtemp(dir=d, prefix="candidate-"))
    print(base, flush=True)
    for name in ("primary", "replica"):
        ws = base / name
        store.init(ws, name)
        for variant in (("miss", "short", "good") if name == "primary" else ("good",)):
            result = build(ws, variant)
            (base / (name + "-" + variant + ".json")).write_text(json.dumps(result))
    return base


if __name__ == "__main__":
    create()
