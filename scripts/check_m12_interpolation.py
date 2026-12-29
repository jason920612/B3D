"""執行地形插值與舊格快取回歸驗收。只使用暫存目錄內新建的世界。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def call(exe, root, op, **params):
    row = dict(protocol="1.0", request_id=op, operation="game.world." + op,
               targets=["coastal"], parameters=params)
    raw = subprocess.check_output([exe, "--root", root], input=(json.dumps(row)+"\n").encode(), timeout=60)
    reply = json.loads(raw)
    if not reply["success"]:
        raise RuntimeError(reply["error"])
    return reply["result"]


def read(root, kind, digest):
    data = (root / "world-shared" / kind / digest).read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("stored digest mismatch")
    return json.loads(data)


def build(exe, root, op, changed=False):
    params = dict(cells=["0,0", "1,0"], workers=1, parameters=dict(graph=dict(terrain=dict(op=op))))
    plan = call(exe, root, "plan", **params)
    reason = "dependency_changed" if changed else "new_cell"
    if plan["cache_hits"] or plan["write_set"] != {k: reason for k in params["cells"]}:
        raise AssertionError(plan["write_set"])
    rev = call(exe, root, "build", plan_id=plan["plan_id"])["revision"]
    manifest = read(root, "versions", rev)
    cell = read(root, "cells", manifest["cells"]["0,0"])
    pine = "coastal/0,0/vegetation/pine-2"
    visual, collider = [[r["local"][2] for r in cell[field] if r["entity_id"] == pine]
                        for field in ("entities", "collision")]
    if visual != collider or len(visual) != 1:
        raise AssertionError("expected matching visible and collision heights")
    again = call(exe, root, "plan", **params)
    if again["cache_hits"] != 2 or again["write_set"]:
        raise AssertionError("new cache miss")
    return dict(revision=rev, cells=manifest["cells"], height_m=visual[0], cache_hits=again["cache_hits"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    results = {}
    with TemporaryDirectory() as folder:
        for op in ("island.terrain@1.0.0", "island.lowlands@1.0.0"):
            fresh = build(args.exe.resolve(), Path(folder)/op, op)
            if op == "island.terrain@1.0.0" and fresh["height_m"] != 4.824027000592792:
                raise AssertionError(fresh)
            row = dict(fresh=fresh)
            if args.previous:
                original = Path(folder)/("old-"+op)
                prior = build(args.previous.resolve(), original, op)
                updated = build(args.exe.resolve(), original, op, changed=True)
                if updated["cells"] != fresh["cells"]:
                    raise AssertionError("old cache reused")
                if read(original, "versions", updated["revision"])["parents"] != [prior["revision"]]:
                    raise AssertionError("missing prior revision")
                read(original, "versions", prior["revision"])
                for digest in prior["cells"].values():
                    read(original, "cells", digest)
                row.update(previous=prior, regenerated=updated)
            results[op] = row
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
