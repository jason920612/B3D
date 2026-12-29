"""Join the two release plans and the frozen-metadata archive replay without equating their IDs."""
import argparse
import json
from pathlib import Path
from m20_rebuild import fields, m20


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load_plan(root, inputs):
    path = root/"packages/index.json"
    require(m20.file_digest(path)==inputs["index_sha256"], "index identity")
    index = json.loads(path.read_bytes())
    rid = inputs["release_id"]
    m20.read_lock(path, "release_id", rid, index["targets"])
    pid = index["plan_id"]
    path, = (root/"workspace/.b3d/game").glob("*/release/"+pid+".json")
    plan = m20.read_lock(path, "plan_id", pid, index["targets"])
    require(plan["worlds"]==index["worlds"] and plan["can_build"], "plan identity")
    for row in index["packages"]:
        name = row["filename"]
        require(Path(name).name==name and m20.file_digest(root/"packages"/name)==row["artifact_id"],
                "archive identity")
    return index,plan


def summarize(original, rebuilt, pair_path, replay_path):
    pair = json.loads(pair_path.read_bytes())
    replay = json.loads(replay_path.read_bytes())
    left, a = load_plan(original,pair["inputs"]["A"])
    right, b = load_plan(rebuilt,pair["inputs"]["B"])
    require(left["release_id"]==pair["release_id"]==replay["release_id"] and
            right["release_id"]==pair["rebuilt_release_id"], "mismatched reports")
    require(replay["scope"]=="two-stages" and pair["matches_reference_payload"], "stages")
    original_packages = {p["filename"]:p for p in left["packages"]}
    cells = {(p["product"],p["platform"]):p for p in pair["packages"]}
    require(set(cells)==set(m20.MATRIX) and len(replay["packages"])==len(cells)==8, "coverage")
    scope = {"original":left["release_id"],"rebuilt":right["release_id"],
             "reports":{"comparison":m20.file_digest(pair_path), "repack":m20.file_digest(replay_path)},
             "same_product_files":pair["same_payload"], "same_fresh_archives":pair["same_archives"],
             "same_index":pair["same_index"],"plan_differences":[r["path"] for r in fields(a,b)],
             "same_packager":a["packaging"]==b["packaging"], "packages":[],
             "limitations":["Local build trees share the source tree and toolchains",
                            "The archive replay uses the original plan and world metadata",
                            "No external signature or stable channel approval"]}
    for item in replay["packages"]:
        row = original_packages.pop(item["filename"])
        require(row==item["input"], "archive record")
        for key in ("missing_license","modified_member"):
            fault = item["faults"][key]
            require(fault["outer"] and fault["inner"],key)
        cell = cells.pop((row["product"],row["platform"]))
        diff = cell["between_packages"]
        require(not any(cell["against_reference"].values()), "input not reflected in package")
        match = (len(item["rebuilds"])==2 and
                 all(c["artifact_id"]==row["artifact_id"] for c in item["rebuilds"]))
        require(match==item["same_bytes"], "inconsistent replay")
        scope["packages"].append(dict(name=row["filename"],product_files=cell["reference_count"],
            changed_files=[v["path"] for v in diff["payload"]],
            changed_attachments=[v["path"] for v in diff["attachments"]],
            metadata_changes=[r["path"] for group in diff["manifest_metadata"].values() for r in group],
            same_with_original_metadata=match))
    require(not cells and not original_packages, "missing package")
    scope["product_files"] = sum(p["product_files"] for p in scope["packages"])
    scope["same_with_original_metadata"] = all(p["same_with_original_metadata"] for p in scope["packages"])
    require(scope["same_product_files"]==all(not p["changed_files"] for p in scope["packages"]),
            "payload comparison")
    return scope


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ("original","rebuilt","comparison","repack","output"):
        parser.add_argument(field,type=Path)
    args=parser.parse_args()
    report=summarize(args.original,args.rebuilt,args.comparison,args.repack)
    with args.output.open("x",encoding="utf8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print({k:v for k,v in report.items() if k.startswith("same_")})
    raise SystemExit(0 if report["same_product_files"] and report["same_with_original_metadata"]
                     and report["same_packager"] else 1)
