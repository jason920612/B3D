"""以多個獨立 CLI 驗收 M19 模組影響計畫與未授權建置阻擋。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
MODULES = ["assets", "physics", "play", "trial", "network"]
CHANGED = ["game/physics/solver.cpp", "game/play/quest.cpp", "game/network/live.cpp"]
READ_ONLY = ["game/play/island_cooked.hpp", "game/play/bot.cpp", "game/network/module.cmake",
             "game/trial/benchmark.cpp", "game/network/transport.cpp"]


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def run(workspace):
    def cli(*args, payload=None):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("B3D_RESEARCH_TRUSTED_DIGEST", None)
        env.pop("B3D_RESEARCH_GRANTS", None)
        p = subprocess.run([sys.executable, "-B", "-m", "b3d", *args, "--json"], cwd=ROOT, env=env,
                           input=json.dumps(payload).encode() if payload else None, capture_output=True, timeout=90)
        if not p.stdout:
            raise RuntimeError(p.stderr.decode(errors="replace")[-800:])
        return json.loads(p.stdout)

    def call(op, target="baseline", error=None, **params):
        payload = dict(protocol="1.0", request_id=uuid4().hex, operation="game.research." + op,
                       workspace=str(workspace), branch="main", targets=[target], parameters=params)
        response = cli("execute", "--stdin", payload=payload)
        if error:
            require(not response["success"] and response["error"]["code"] == error, response.get("error", op))
            return error
        require(response["success"], response.get("error", op))
        return response["result"]

    require(cli("workspace", "init", "impact", "--path", str(workspace))["success"], "init")
    source = call("source", modules=MODULES, paths=CHANGED + READ_ONLY)
    records = {r["path"]: r for r in source["files"]}
    require(set(records) == set(CHANGED + READ_ONLY), "inventory")
    require(all(row["editable"] == (path in CHANGED) for path, row in records.items()), "permissions")
    patch_args = dict(source_digest=source["source_digest"], modules=MODULES)
    def change(name):
        row = records[name]
        return dict(path=name, action="replace", old_digest=row["digest"],
                    content=row["content"] + "\n// M19 impact plan check\n")
    rejected = {name: call("patch", error="PERMISSION_DENIED", changes=[change(name)], **patch_args)
                for name in READ_ONLY}
    patch = call("patch", changes=[change(name) for name in CHANGED], **patch_args)
    plan = call("plan", patch_id=patch["patch_id"], source_digest=source["source_digest"],
                hypothesis="檢查三種世界模組的影響範圍", suite_id="lighthouse_route_v1",
                budget={"max_cases": 3}, gates={}, worlds=["harbor"], seeds=[7])
    impact = plan["module_impact"]
    require(impact["version"] == "module_impact_v1" and impact["qualification"] == "exploration_only", "profile")
    require(set(impact["modules"]) == {"physics", "play", "network"}, "module selection")
    require({"M09-A01", "M10-A02", "M15-A03", "M19-A04", "M20-A02"} <= set(plan["affected_tests"]), "coverage")
    denied = call("build", target=plan["research_plan_id"], error="CAPABILITY_UNAVAILABLE")
    after = call("source", modules=MODULES, paths=[])
    require(after["source_digest"] == source["source_digest"], "changed original sources")
    return dict(source_digest=source["source_digest"], candidate_source_digest=patch["candidate_source_digest"],
                modules=MODULES, protected=rejected, module_impact=impact, affected_tests=plan["affected_tests"],
                build_error=denied, original_unchanged=True, compiled=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "choose a new output")
    with TemporaryDirectory(prefix="m19-impact-") as tmp:
        report = run(Path(tmp) / "workspace")
    with args.output.open("x", encoding="utf8", newline="\n") as out:
        print(json.dumps(report, indent=2), file=out)
    print(hashlib.sha256(args.output.read_bytes()).hexdigest(), args.output)
