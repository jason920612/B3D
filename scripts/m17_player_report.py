"""核對 M17 碼頭驗收與指定的兩個玩家包，保留每個平台的獨立摘要。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_archive


def require(ok, case):
    if not ok:
        raise ValueError(case)


def sha(file):
    with file.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def read(file):
    return json.loads(file.read_bytes())


def movie(folder, r):
    m = read(folder / "rainy.json")
    end = r["baseline"]["ticks"]
    require(m["audio"] is False and m["tick_hz"] == 60 and m["first_tick"] == 1 and
            m["last_tick"] == m["decoded_frames"] == end and
            m["sha256"] == sha(folder / "rainy.mp4"), "MP4 duration and checksum")
    rows = m["frames"]
    require(len(rows) == m["source_frames"] == r["recorded_frames"] == r["film"]["count"],
            "recorded frame count")
    tick = 1
    for row in rows:
        file = f"{tick}.bmp"
        require(row["tick"] == tick and row["file"] == file and row["hold_ticks"] > 0 and
                sha(folder / "film" / file) == row["sha256"], file)
        tick += row["hold_ticks"]
    require(tick == end+1 and rows[-1]["tick"] == end, "last gameplay tick")
    return {**{k: v for k, v in m.items() if k != "frames"},
            "inventory_sha256": sha(folder / "rainy.json"),
            "missing_buckets": r["film"]["missing_buckets"]}


def linux_vulkan(base, expected_binary):
    folder = base / "dock-linux-vulkan"
    report = folder / "report.json"
    r = read(report)
    require(r["passed"] and r["short"] and r["sha256"] == expected_binary, "Vulkan binary")
    require(r["baseline"]["ticks"] == r["split"]["steps"] == 120 and
            r["baseline"]["digest"] == r["split"]["digest"] == r["off"]["digest"] and
            r["split"]["backend"] == "vulkan" and
            r["split"]["frames"] == r["split"]["secondary_frames"] > 0 and
            r["inset"]["checked"] > 0 and not r["inset"]["mismatch"], "Vulkan opening")
    for op in r["commands"]:
        require(sha(folder / (op["name"]+".json")) == op["sha256"], op["name"])
    require(sha(folder / "split.bmp") == r["split"]["capture"]["sha256"], "Vulkan capture")
    return dict(report_sha256=sha(report), ticks=120, digest=r["split"]["digest"],
                frames=r["split"]["frames"], inset=r["inset"], capture_sha256=sha(folder / "split.bmp"))


def verify(base, index, os):
    folder = base / ("dock-" + os)
    win = os == "windows"
    row, = (p for p in index["packages"] if p["product"] == "player" and p["platform"] == os+"-x64")
    manifest = m20_archive.verify(base / "packages" / row["filename"], row)
    exe = "b3d-player" + (".exe" if win else "")
    binary, = (p for p in manifest["files"] if p["path"] == exe)
    report = folder / "report.json"
    r = read(report)
    require(r["passed"] is True and r["short"] is False and r["sha256"] == binary["sha256"], os)
    commands = {op["name"]: op for op in r["commands"]}
    require(len(commands) == len(r["commands"]) == 13, "incomplete checks")
    for name, op in commands.items():
        require(sha(folder / (name+".json")) == op["sha256"], name)
    for name, checksum in (("original.jsonl", r["trace_sha256"]),
                           ("decorations-off.jsonl", r["off"]["trace_sha256"]),
                           ("resume.jsonl", r["restore"]["trace_sha256"]),
                           ("after-break.save", r["restore"]["save_sha256"]),
                           ("split.bmp", r["split"]["capture"]["sha256"])):
        require(sha(folder / name) == checksum, name)
    a = r["baseline"]
    require([s["stage"] for s in a["stages"]] == list(range(6)), "dock stages")
    require(a["digest"] == r["off"]["digest"] == r["restore"]["digest"] == r["split"]["digest"] and
            a["ticks"] == r["off"]["steps"] == r["restore"]["steps"] + r["restore"]["tick"] ==
            r["split"]["steps"] and r["restore"]["audit"], "authority")
    require(r["split"]["frames"] == r["split"]["secondary_frames"] > 0 and
            r["split"]["dust"]["live"] == 0 and r["split"]["dust"]["culled_total"] > 0 and
            r["inset"]["checked"] > 0 and r["inset"]["mismatch"] == 0, "split or culling")
    require(r["rejected"]["code"] == "RESOURCE_EXHAUSTED" and not (folder/"rejected.save").exists(),
            "authority budget refusal")
    result = dict(report_sha256=sha(report), archive_sha256=row["artifact_id"],
                  executable_sha256=r["sha256"], platform=r["platform"], commands=len(commands),
                  baseline=a, restore=r["restore"], split={k: v for k, v in r["split"].items() if k!="capture"},
                  capture_sha256=r["split"]["capture"]["sha256"], opening=r["opening_changed_pixels"],
                  inset=r["inset"], rejected=r["rejected"]["code"],
                  peak_resident_bytes=max(c["peak_working_set_bytes" if win else "peak_rss_bytes"]
                                          for c in commands.values()))
    if win:
        result["recording"] = movie(folder, r)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    path = args.candidate / "packages/index.json"
    require(sha(path) == args.index_sha256, "index")
    index = read(path)
    require(index["external_distribution"] is False, "local only")
    result = dict(release_id=index["release_id"], index_sha256=args.index_sha256,
                  scope="Windows and WSL local dock player checks")
    for name in ("windows","linux"):
        result[name] = verify(args.candidate, index, name)
    result["linux_vulkan_opening"] = linux_vulkan(args.candidate, result["linux"]["executable_sha256"])
    win, linux = (result[name]["baseline"] for name in ("windows","linux"))
    result["same_final_digest"] = win["digest"] == linux["digest"]
    result["same_stage_ticks"] = [s["tick"] for s in win["stages"]] == [s["tick"] for s in linux["stages"]]
    if args.write:
        with args.output.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
    require(read(args.output) == result, "summary changed")
    print(sha(args.output), result["same_final_digest"], result["same_stage_ticks"])


if __name__ == "__main__":
    main()
