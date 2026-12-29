"""M19 第一方原生模組研究。第一階段只準備，第二階段需外部明確核准候選摘要。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "game/physics/query.cpp"


def require(value, label):
    if not value:
        raise RuntimeError(label)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli(work, verb, target, *, trust="", error=None, **params):
    req = dict(protocol="1.0", request_id=uuid4().hex, workspace=str(work/"ws"),
               branch="main", operation="game.research."+verb, parameters=params, targets=[target])
    proc = subprocess.run([sys.executable, "-B", "-m", "b3d", "execute", "--stdin", "--json"],
                          cwd=ROOT, env={**os.environ, "B3D_RESEARCH_TRUSTED_DIGEST": trust},
                          input=json.dumps(req).encode(), capture_output=True)
    require(proc.stdout, proc.stderr)
    reply = json.loads(proc.stdout)
    with (work/"cli.jsonl").open("a", encoding="utf8") as out:
        print(json.dumps(dict(request=req, response=reply)), file=out)
    if error:
        require(not reply["success"] and reply["error"]["code"] == error, reply.get("error"))
        return
    require(reply["success"], reply.get("error"))
    return reply["result"]


def prepare(work):
    work.mkdir(parents=True)
    subprocess.run([sys.executable, "-B", "-m", "b3d", "workspace", "init", "m19query",
                    "--path", str(work/"ws"), "--json"], cwd=ROOT, check=True, capture_output=True)
    src = cli(work, "source", "baseline", modules=["physics"], paths=[SOURCE])
    row, = src["files"]
    require(row["editable"] and sha(ROOT/SOURCE) == row["digest"], SOURCE)
    old = "    J results=J::array();"
    require(row["content"].count(old) == 1, "query layout changed")
    new = old + "\n    results.get_ref<J::array_t&>().reserve(queries.size());"
    patch = cli(work, "patch", "baseline", modules=src["modules"], source_digest=src["source_digest"],
                changes=[dict(action="replace", path=SOURCE, old_digest=row["digest"],
                              content=row["content"].replace(old, new))])
    plan = cli(work, "plan", "baseline", source_digest=src["source_digest"], patch_id=patch["patch_id"],
               hypothesis="按批次大小預留查詢結果容量，維持命中排序與距離。",
               budget=dict(max_wall_seconds=3600, max_storage_bytes=2**31), gates={},
               suite_id="physics_query_v1")
    require("M09-A06" in plan["affected_tests"] and plan["module_impact"]["qualification"]
            == "exploration_only", "missing query gate")
    cli(work, "build", plan["research_plan_id"], error="CAPABILITY_UNAVAILABLE")
    record = dict(plan=plan["research_plan_id"], original=src["source_digest"],
                  expected=plan["candidate_source_digest"], patch=patch["diff"])
    (work/"request.json").write_text(json.dumps(record, indent=2), encoding="utf8")
    print(json.dumps(record, indent=2))


def probe(exe, root):
    root.mkdir()

    def invoke(verb, **params):
        packet = dict(protocol="1.0", request_id=uuid4().hex, operation="game.physics."+verb,
                      targets=["harbor"], parameters=params)
        out = subprocess.run([exe, "--root", str(root)], input=json.dumps(packet).encode()+b"\n",
                             capture_output=True, timeout=90)
        reply = json.loads(out.stdout)
        require(reply["success"], reply.get("error"))
        return reply["result"]["items"][0]

    invoke("configure", bodies=[dict(entity_id="marker", position_m=[3,0,0],
                                    shape=dict(kind="sphere", radius_m=1), response="query")],
           gravity_mps2=[0,0,0])
    report = {}
    for count in (1, 1024):
        rays = [dict(query_id=f"ray-{i}", kind="ray", mode="all", origin_m=[0,0,0],
                     direction=[1 if i%2 == 0 else -1,0,0], t_min_m=0, t_max_m=10) for i in range(count)]
        results = invoke("query", queries=rays)["results"]
        require(len(results) == count, "incomplete batch")
        for i, result in enumerate(results):
            require(result["query_id"] == rays[i]["query_id"], "query order")
            require([h["t_m"] for h in result["hits"]] == ([2,4] if i%2 == 0 else []), "ray distance")
        report[str(count)] = hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    return report


def build(work, trust):
    record = json.loads((work/"request.json").read_bytes())
    require(trust and trust == record["expected"], "candidate digest mismatch")
    result = cli(work, "build", record["plan"], trust=trust)
    keys = ["baseline", result["build_id"]]
    reports = [cli(work, "inspect", k) for k in keys]
    require(all(not r["missing"] for r in reports), "missing build output")
    a, b = [r["manifest"] for r in reports]
    require(a["source_digest"] == record["original"] and b["source_digest"] == trust and
            b["changed_paths"] == [SOURCE] and a["sha256"] != b["sha256"], "wrong builds")
    require({k:sha(ROOT/k) for k in a["source_files"]} == a["source_files"], "original changed")
    require({k for k in a["source_files"] if a["source_files"][k] != b["source_files"][k]} == {SOURCE},
            "unexpected modified sources")
    queries = []
    for label, manifest in (("base", a), ("candidate", b)):
        require(sha(Path(manifest["executable"])) == manifest["sha256"], "binary digest mismatch")
        queries.append(probe(manifest["executable"], work/label))
    require(queries[0] == queries[1], "query output diverged")
    report = cli(work, "validate", result["build_id"], trust=trust, research_plan_id=record["plan"])
    require(not report["eligible"] and "M09-A06" in report["gates"]["missing_domain_tests"], "gate")
    summary = dict(source=SOURCE, platform=sys.platform, original=a["source_digest"],
                   candidate=b["source_digest"], baseline_exe=a["sha256"], candidate_exe=b["sha256"],
                   baseline_queries=queries[0], candidate_queries=queries[1], eligible=report["eligible"],
                   missing_domain_tests=report["gates"]["missing_domain_tests"],
                   cli_sha256=sha(work/"cli.jsonl"))
    (work/"report.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf8", newline="\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--trusted-digest", help="核對候選後才執行此步")
    args = parser.parse_args()
    if args.trusted_digest is None:
        prepare(args.work.resolve())
    else:
        build(args.work.resolve(), args.trusted_digest)
