"""逐幀比對兩個 M12-A05 建置的串流結果、雙視圖輸出與提交成本。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import check_m12_views as audit


def summarize(path, count):
    result = audit.verify(path, count, path.parent / "artifacts")
    data = []
    signature = sha256()
    with (path / "frames.jsonl").open("rb") as log:
        for line in log:
            row = json.loads(line)
            n = row["frame"]
            payload = {k: row[k] for k in (
                "frame", "tick", "views", "cell_vertices", "active", "required", "unloaded",
                "reads", "required_reads", "missing", "fallback_lod", "ram_staging", "vram_resident")}
            signature.update(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n")
            p = row["profile"]
            for key in ("prepare_ns", "reset_ns", "build_vertices_ns", "prepare_cycles", "fence_ns",
                        "stream_cycles", "inspect_ns", "result_ns", "state_ns", "upload_bytes"):
                audit.number(p, key)
            stream = row["commit_ns"] - p["prepare_ns"]
            audit.require(p["result_ns"] + p["state_ns"] <= stream + 2 and
                          p["reset_ns"] + p["build_vertices_ns"] <= p["prepare_ns"] and
                          p["fence_ns"] <= row["render_ns"], f"timing_scope: {n}")
            if n > result["warmup"]:
                data.append(dict(**p, world_ns=stream, commit_ns=row["commit_ns"]))
    result["visual_and_stream_sha256"] = signature.hexdigest()
    result["phases"] = {k: audit.stats([row[k] for row in data]) for k in data[0]}
    result["uploaded_bytes_after_warmup"] = sum(p["upload_bytes"] for p in data)
    result["by_upload"] = {}
    for name, upload in (("steady", False), ("upload", True)):
        group = [p for p in data if bool(p["upload_bytes"]) == upload]
        if group:
            result["by_upload"][name] = {k: audit.stats([p[k] for p in group])
                                         for k in ("build_vertices_ns", "prepare_ns", "world_ns", "commit_ns")}
    slow = [p for p in data if p["commit_ns"] > audit.LIMIT_NS]
    result["over_2_ms"] = dict(count=len(slow),
                               with_upload=sum(bool(p["upload_bytes"]) for p in slow),
                               world_majority=sum(p["world_ns"] >= p["prepare_ns"] for p in slow))
    if slow:
        result["over_2_ms"]["stream_cycles"] = audit.stats([p["stream_cycles"] for p in slow])
    return result


def captures(result):
    return {k: v for k, v in result["sha256"].items() if k.endswith(".ppm")}


def compare(reference, candidates, count):
    audit.require(2 <= count <= audit.FRAMES and 1 <= len(candidates) <= 3, "route_size")
    before = summarize(reference, count)
    after = []
    for path in candidates:
        result = summarize(path, count)
        for key in ("adapter", "revision", "visual_and_stream_sha256", "uploaded_bytes_after_warmup"):
            audit.require(before[key] == result[key], f"different {key}")
        for key in ("host_sha256", "runner_sha256"):
            audit.require(before[key] != result[key], f"unchanged {key}")
            audit.require(all(r[key] == result[key] for r in after), f"mixed {key}")
        for key in ("pid", "instance_id"):
            audit.require(all(r[key] != result[key] for r in [before, *after]), f"duplicate {key}")
        audit.require(captures(before) == captures(result), "different PPM")
        after.append(result)
    return dict(case="M12-A05", g1="blocked", reference=before, candidates=after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidates", type=Path, nargs="+")
    parser.add_argument("--frames", type=int, default=9000)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.reference, args.candidates, args.frames)
    with args.out.open("x", encoding="utf-8", newline="\n") as out:
        print(json.dumps(result, indent=2), file=out)


if __name__ == "__main__":
    main()
