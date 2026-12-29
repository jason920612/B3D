"""M12-A01。以原生宿主逐筆記錄候選、拒絕與原子發布。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def run(executable, full):
    evidence = Path(tempfile.mkdtemp(prefix="world-", dir=executable.parent.parent))
    binary = evidence / executable.name
    shutil.copy2(executable, binary)
    print(evidence, flush=True)
    records = evidence / "requests.jsonl"
    world = "island.relight"

    def call(op, branch, expect=None, **parameters):
        path = evidence / "game" / sha256(branch.encode()).hexdigest()
        q = dict(protocol="1.0", request_id=f"world-{time.time_ns()}", operation="game.world." + op,
                 branch=branch, workspace="m12", targets=[world], parameters=parameters)
        start = time.perf_counter()
        child = subprocess.run([str(binary), "--root", str(path)], input=json.dumps(q),
                               capture_output=True, encoding="utf-8", timeout=300)
        assert child.stdout, (child.returncode, child.stderr)
        reply = json.loads(child.stdout)
        with records.open("a", encoding="utf-8") as log:
            print(json.dumps(dict(request=q, response=reply, exit_code=child.returncode,
                                  elapsed_s=time.perf_counter() - start)), file=log)
        if expect:
            assert reply["error"]["code"] == expect and child.returncode != 0, reply
            return
        assert reply["success"] and not child.returncode, str(reply)[:500]
        return reply["result"]

    def build(branch, **p):
        plan = call("plan", branch, **p)
        assert not plan["conflicts"], plan["conflicts"][:2]
        built = call("build", branch, plan_id=plan["plan_id"])
        assert built["content_digest"] == plan["content_digest"]
        return built

    two = build("two", cells=["0,0", "1,0"])
    assert two["boundary_edges"] == 1
    region = [-32, -32, 31, 31] if full else [-1, -1, 2, 1]
    first = build("main", region=region, workers=1)
    second = build("inverse", region=region, workers=8, reverse=True)
    assert first["entity_digest"] == second["entity_digest"] and first["content_digest"] == second["content_digest"]
    assert first["boundary_edges"] == (8064 if full else 17)
    print("deterministic", first["cell_count"], flush=True)
    saved = first["revision"]
    road = build("main", parameters={"road_width": 8})
    tree = world + "/0,0/vegetation/pine-0"
    overrides = {tree: dict(field="local", value=[11, 84, 2], actor="artist", owner_cell="1,0")}
    moved = build("trees", fork_revision=saved, overrides=overrides)
    assert set(moved["write_set"]) == {"0,0", "1,0"}
    pair = dict(source_branch="trees", ancestor_revision=saved)
    merge = call("merge", "main", mode="plan", **pair)
    assert not merge["conflicts"], merge["conflicts"][:1]
    merged = call("merge", "main", mode="commit", plan_id=merge["plan_id"], **pair)
    clean = build("clean", region=region, workers=8, parameters={"road_width": 8}, overrides=overrides)
    assert clean["content_digest"] == merged["content_digest"]
    blocked = call("plan", "main", parameters={"road_width": 24})
    assert any(c.get("code") == "ROAD_OVERLAP" and c["fixed"] for c in blocked["conflicts"])
    call("build", "main", "REVISION_CONFLICT", plan_id=blocked["plan_id"])
    assert call("inspect", "main", summary=True)["revision"] == merged["revision"]
    assert call("inspect", "trees", summary=True)["revision"] == moved["revision"]
    expanded = build("main", parameters={"population": 1200})
    assert list(expanded["write_set"]) == ["1,0"]
    city = call("inspect", "main", cells=["1,0"])["cells"][0]
    homes = [e for e in city["entities"] if e["kind"] == "building"]
    assert len(homes) == 12 and any(e["entity_id"] == "city/west/homes/lot-01" and e["facade"] == "blue" for e in homes)
    assert any(e["entity_id"] == tree and e["local"] == [11, 84, 2] for e in city["entities"])
    orphan = call("plan", "main", parameters={"population": 0})
    assert any(c.get("reason") == "orphan_override" for c in orphan["conflicts"])
    call("build", "main", "REVISION_CONFLICT", plan_id=orphan["plan_id"])
    assert call("inspect", "main", summary=True)["revision"] == expanded["revision"]
    assert call("inspect", "main", revision=road["revision"], summary=True)["revision"] == road["revision"]
    coord = call("inspect", "two", summary=True, positions=[[-.25, 32, 0],
                 dict(cell=["3906250", "0", "0"], local=[-512.25, 32, 0])])
    assert coord["positions"][0]["position"]["local"][0] == 255.75
    assert coord["positions"][1]["position"]["cell"][0] == "3906247"
    call("inspect", "two", "INVALID_ARGUMENT", positions=[dict(cell=[str(2**63-1), "0", "0"], local=[256, 0, 0])])
    old = json.loads((ROOT / "examples/city/world.json").read_text(encoding="utf-8"))
    legacy = build("legacy", legacy=old)
    assert legacy["cell_count"] == 2
    assert call("inspect", "legacy")["source"]["cell_size"] == 1000
    expired = call("plan", "two", parameters={"road_width": 7})
    build("two", parameters={"camera": {"x": 8}})
    call("build", "two", "PLAN_EXPIRED", plan_id=expired["plan_id"])
    pair = dict(source_branch="left", ancestor_revision=two["revision"])
    build("left", fork_revision=two["revision"], parameters={"road_width": 7})
    outdated = call("merge", "two", mode="plan", **pair)
    build("left", parameters={"road_width": 9})
    call("merge", "two", "PLAN_EXPIRED", mode="commit", plan_id=outdated["plan_id"], **pair)
    build("two", parameters={"road_width": 8})
    collision = call("merge", "two", mode="plan", **pair)
    assert any((c.get("base"), c.get("ours"), c.get("theirs")) == (6, 8, 9) for c in collision["conflicts"])
    call("merge", "two", "REVISION_CONFLICT", mode="commit", plan_id=collision["plan_id"], **pair)
    build("regrid", fork_revision=two["revision"], publish_cells=["0,0"], parameters={"cell_size": 512})
    migration = call("inspect", "regrid", summary=True)["migration"]
    assert migration["mapped"]["city/west/homes/lot-01"] == {"old_cell": "1,0", "new_cell": "0,0"}
    report = dict(case="M12-A01", region=region, cell_count=first["cell_count"], edges=first["boundary_edges"],
                  executable=sha256(binary.read_bytes()).hexdigest(), platform=platform.platform(),
                  entity_digest=first["entity_digest"], content_digest=first["content_digest"],
                  merged_content=merged["content_digest"], original_revision=saved, merged_revision=merged["revision"])
    (evidence / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--exe", type=Path, default=ROOT / ".runtime/game/build/b3d-game.exe")
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    run(args.exe.resolve(), args.full)
