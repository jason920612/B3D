"""M12-A01. Compare one native host with eight isolated reverse-order builders."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import psutil
import shutil
import subprocess
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
WORLD = "island.relight"



def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf8", newline="\n") as file:
        json.dump(value, file, indent=2)
        file.write("\n")


def fetch(store, kind, key):
    check(len(key) == 64 and all(c in "0123456789abcdef" for c in key), "invalid key")
    data = (store / kind / key).read_bytes()
    check(digest(data) == key, (kind, key))
    return json.loads(data)


class Branch:
    def __init__(self, work, name, group="single"):
        self.work = work
        self.name = name
        self.root = work / group / digest(name.encode())
        self.store = self.root.parent / "world-shared"
        self.argv = [str(work / "b3d-game.exe"), "--root", str(self.root)]
        self.log = work / (name + ".jsonl")

    def call(self, operation, error=None, **params):
        packet = dict(protocol="1.0", request_id=f"{self.name}-{time.time_ns()}",
                      operation="game.world." + operation, branch=self.name,
                      workspace="m12", targets=[WORLD], parameters=params)
        result = subprocess.run(self.argv, input=json.dumps(packet), encoding="utf8",
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=600)
        check(result.stdout, (operation, result.returncode, result.stderr))
        reply = json.loads(result.stdout)
        with self.log.open("a", encoding="utf8") as log:
            print(json.dumps(dict(request=packet, reply=reply, exit_code=result.returncode)), file=log)
        check(reply["request_id"] == packet["request_id"], "unexpected request id")
        if error:
            check(result.returncode and reply["error"]["code"] == error, reply)
            return
        check(not result.returncode and reply["success"], str(reply)[:320])
        return reply["result"]

    def build(self, **params):
        plan = self.call("plan", workers=1, **params)
        check(not plan["conflicts"], plan["conflicts"][:1])
        result = self.call("build", plan_id=plan["plan_id"])
        check(plan["content_digest"] == result["content_digest"] and result["published"], self.name)
        return result

    def manifest(self, result):
        return fetch(self.store, "versions", result["revision"])


def build_group(work, cells, n):
    # Both runs start cold. Shard order is reversed globally, and locally by the native worker.
    ordered = sorted(cells, reverse=n > 1)
    parts = [ordered[len(cells)*i//n:len(cells)*(i+1)//n] for i in range(n)]
    ready = threading.Barrier(n)
    hosts = []

    def run(i):
        group = f"reverse-{i}" if n > 1 else "single"
        b = Branch(work, f"shard-{i}" if n > 1 else "main", group)
        # Explicitly start the actual server, not just its short-lived request client.
        ready.wait(timeout=45)
        host = subprocess.Popen([*b.argv, "--host"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        hosts.append(host)
        deadline = time.monotonic() + 15
        while not b.root.is_dir():
            check(host.poll() is None and time.monotonic() < deadline, "host startup")
            time.sleep(.02)
        time.sleep(.25)
        worker = psutil.Process(host.pid)
        worker.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        ready.wait(timeout=15)
        check(host.poll() is None, "native host did not start")
        start = time.perf_counter_ns()
        r = b.build(cells=parts[i], reverse=n > 1, parameters={"seed": 42})
        end = time.perf_counter_ns()
        check(host.poll() is None, "host exited during build")
        usage = worker.cpu_times()
        check(r["cost"] == {"generated_cells":len(parts[i]), "workers":1}
              and r["cache_hits"] == 0 and not r["missing_cells"], "not a cold build")
        version = b.manifest(r)
        check(set(version["cells"]) == set(parts[i]) and version["source"]["seed"] == 42, "selection")
        return b, r, version, dict(pid=host.pid, branch=b.name, cells=len(parts[i]),
            reverse=n > 1, cpu_s=usage.user+usage.system, start_ns=start, end_ns=end, revision=r["revision"],
            local_edges=r["boundary_edges"], generated=r["cost"]["generated_cells"],
            cache_hits=r["cache_hits"])

    try:
        with ThreadPoolExecutor(max_workers=n) as pool:
            results = list(pool.map(run, range(n)))
        records = [r[3] for r in results]
        check(len({r["pid"] for r in records}) == n, "missing host")
        check(max(r["start_ns"] for r in records) < min(r["end_ns"] for r in records),
              "build request intervals did not overlap")
        return results
    finally:
        for host in hosts:
            check(host.wait(timeout=40) == 0, ("native host failure", host.returncode))


def combine(work, baseline, parts):
    # Every shard's native publish re-reads its cell blobs. Verify bytes again and
    # independently compare both sides of every edge, including inter-host edges.
    src = baseline[2]
    cells, inputs, owners, edges, shard = {}, {}, {}, {}, {}
    for b, _, v, _ in parts:
        check(v["source"] == src["source"], "source mismatch")
        check(not cells.keys() & v["cells"].keys(), "duplicate cell")
        check(not owners.keys() & v["owners"].keys(), "duplicate permanent key")
        owners.update(v["owners"])
        cells.update(v["cells"])
        inputs.update(v["inputs"])
        for k, h in v["cells"].items():
            cell = fetch(b.store, "cells", h)
            check(cell["cell_id"] == k and not cell["conflicts"], k)
            check(all(v["owners"][e["entity_id"]] == k for e in cell["entities"]), k)
            edges[k] = cell["edges"]
            shard[k] = b.name
            for edge in edges[k].values():
                road = edge["content"].get("road")
                if road is not None:
                    check(cell["portals"].count(road) == 1, ("portal", k))
    check(cells == src["cells"] and owners == src["owners"] and inputs == src["inputs"],
          "cell bytes, permanent keys or dependencies differ")
    count = shared = 0
    for k in cells:
        x, y = map(int, k.split(","))
        for a, b, target in [("east","west",f"{x+1},{y}"), ("north","south",f"{x},{y+1}")]:
            if target in cells:
                check(edges[k][a] == edges[target][b], ("seam", k, target))
                count += 1
                shared += int(shard[k] != shard[target])
    check(count == src["boundary_edges"] == shared + sum(p[1]["boundary_edges"] for p in parts)
          and shared > 0, "missing cross-host seam")
    save(work / "reduced.json", dict(cells=cells, owners=owners, inputs=inputs, boundary_edges=count))
    result = dict(cell_count=len(cells), edges=count, inter_host_edges=shared, entity_count=len(owners))
    for field, value in [("entity_digest", owners), ("content_digest", cells)]:
        result[field] = digest(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                          separators=(",", ":")).encode())
        check(result[field] == baseline[1][field], field)
    return result


def merge(work, baseline, cells):
    main, first = baseline[:2]
    old = first["revision"]
    road = main.build(parameters={"road_width":8})
    tree = WORLD + "/0,0/vegetation/pine-0"
    edits = {tree:dict(field="local", value=[11,84,2], actor="artist", owner_cell="1,0")}
    trees = Branch(work, "trees")
    moved = trees.build(fork_revision=old, overrides=edits)
    check(set(moved["write_set"]) == {"0,0","1,0"}, "tree invalidation")
    pair = dict(source_branch="trees", ancestor_revision=old)
    planned = main.call("merge", mode="plan", **pair)
    check(not planned["conflicts"], "merge failed")
    merged = main.call("merge", mode="commit", plan_id=planned["plan_id"], **pair)
    clean = Branch(work, "clean", "rebuild")
    rebuilt = clean.build(cells=cells, parameters={"seed":42,"road_width":8}, overrides=edits)
    check(rebuilt["cache_hits"] == 0 and rebuilt["cell_count"] == len(cells), "not clean")
    actual, expected = main.manifest(merged), clean.manifest(rebuilt)
    for key in ("cells","owners","inputs","source","content_digest","boundary_edges"):
        check(actual[key] == expected[key], key)
    check(actual["owners"][tree] == "1,0" and actual["source"]["road_width"] == 8, "lost edit")
    blocked = main.call("plan", parameters={"road_width":24})
    check(any(c.get("code") == "ROAD_OVERLAP" and c.get("fixed") for c in blocked["conflicts"]),
          "expected fixed-home conflict")
    main.call("build", "REVISION_CONFLICT", plan_id=blocked["plan_id"])
    for branch, head in [(main, merged), (trees, moved)]:
        check(branch.call("inspect", summary=True)["revision"] == head["revision"], "lost branch")
    check(main.manifest(first) == baseline[2], "original version changed")
    return dict(ancestor=old, road=road["revision"], trees=moved["revision"],
                merged=merged["revision"], rebuilt=rebuilt["revision"],
                merged_content=merged["content_digest"], preserved_heads=True,
                rejected="ROAD_OVERLAP", cache_hits={k:v["cache_hits"] for k,v in
                (("road",road),("trees",moved),("merge",merged),("rebuild",rebuilt))})


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--exe", type=Path, default=ROOT / ".runtime/m12/check/b3d-game.exe")
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    check(os.name == "nt", "requires the Windows native --host interface")
    base = ROOT / ".runtime/m12"
    base.mkdir(exist_ok=True, parents=True)
    work = Path(tempfile.mkdtemp(prefix="processes-", dir=base))
    print(work, flush=True)
    binary = work / "b3d-game.exe"
    shutil.copy2(args.exe, binary)
    h = digest(binary.read_bytes())
    xs, ys = (range(-32,32), range(-32,32)) if args.full else (range(-2,6), range(-1,2))
    cells = [f"{x},{y}" for x in xs for y in ys]
    single = build_group(work, cells, 1)[0]
    print("single", single[1]["cell_count"], flush=True)
    parts = build_group(work, cells, 8)
    result = combine(work, single, parts)
    check(result["edges"] == 2*len(cells)-len(xs)-len(ys), "edge count")
    print("eight", result, flush=True)
    result.update(case="M12-A01", seed=42, executable=h, platform=platform.platform(),
                  hosts=[single[3]]+[part[3] for part in parts], merge=merge(work, single, cells))
    check(h == digest(binary.read_bytes()), "executable changed")
    result["logs"] = {f.name:digest(f.read_bytes()) for f in sorted(work.glob("*.jsonl"))}
    save(work / "report.json", result)
    print("verified", result["merge"]["merged_content"])


if __name__ == "__main__":
    main()
