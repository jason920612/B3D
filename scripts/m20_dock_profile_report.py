"""比對同一發行候選的碼頭隔離測試、燈塔追蹤及圖形擷取，輸出不帶本機路徑的摘要。"""
import argparse
import json
from pathlib import Path

from m20_dock_profile import digest, require


def read(folder, row, release, names):
    path = folder / "report.json"
    data = json.loads(path.read_bytes())
    require(data["passed"] is True and data["release_id"] == release, path)
    summary = dict(report_sha256=digest(path), runs={})
    for name in names:
        record = data["runs"][name]
        require(record["log"] == name + ".log" and digest(folder / record["log"]) == record["log_sha256"],
                f"{path} {name} 追蹤日誌摘要不符")
        require(record["files"] and record["modules"] and not record["errors"], name)
        result = record["result"]
        item = dict(modules=len(record["modules"]), paths=len(record["files"]),
                    log_sha256=record["log_sha256"], tick=result["tick"], digest=result["digest"])
        if name in ("d3d12", "vulkan"):
            renderer = result["renderer"]
            require(renderer["requested"] == renderer["backend"] == name and not renderer["fallbacks"]
                    and renderer["frames"] > 0 and result["replayed"] and result["tick"] == 120
                    and item["digest"] == data["runs"]["save"]["result"]["digest"], name)
            item.update(frames=renderer["frames"], capture_sha256=digest(folder / (name + ".bmp")),
                        device=renderer["device"]["name"],
                        software_adapter=renderer["device"]["software" if name == "d3d12" else "software_adapter"])
            require(item["capture_sha256"] == renderer["capture"]["sha256"], name)
        if "base" in names or name == "exchange":
            item.update(module_origins=record["modules_counts"], file_origins=record["files_counts"],
                        physics_digest=result["observation"]["effects"]["digest"])
        summary["runs"][name] = item
    if "exchange" in names:
        require(data["package"] == row and data["runs"]["exchange"]["result"]["loaded"], path)
        require(digest(folder / "使用者 exchange/dock.save") == data["save_sha256"], path)
        summary.update(origin_platform=data["origin_platform"], save_sha256=data["save_sha256"])
    elif "base" in names:
        require(data["package"] == row and data["clean_host_verified"] is False, path)
        for slot in ["save", "resume"]:
            require(digest(folder / ("使用者 " + slot) / "dock.save") == data["save_sha256"], slot)
        summary.update(save_sha256=data["save_sha256"], profile_checkpoint="equipped_driving")
        save = data["runs"]["save"]["result"]
        require(save["saved"] and save["tick"] == 2800 and save["observation"]["driving"]
                and save["observation"]["stage"] == "equipped", "駕車存檔檢查點")
        base = data["runs"]["base"]["result"]
        resume = data["runs"]["resume"]["result"]
        require(resume["loaded"] and base["digest"] == resume["digest"] and base["tick"] == resume["tick"]
                and base["observation"]["rewards"] == resume["observation"]["rewards"] == 1
                and base["observation"]["returned"] and resume["observation"]["returned"], "返港檢查點")
        if row["platform"] == "linux-x64":
            m = data["minimal"]
            require(not m["mapped_outside_ldd"] and m["result"]["digest"] == base["digest"]
                    and m["result"]["loaded"] and m["uid"] != 0, "Linux 最小執行環境")
            summary.update(minimal_libs=len(m["player"]["libraries"]), unmapped_libs=len(m["ldd_not_mapped"]))
    else:
        require(data["player"]["manifest_digest"] == row["manifest_digest"] and all(data["checks"].values()),
                "圖形追蹤不符")
    return data, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--windows", type=Path, required=True)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--exchange-windows", type=Path, required=True)
    parser.add_argument("--exchange-linux", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    index = args.candidate / "packages/index.json"
    require(digest(index) == args.index_sha256, "發行索引摘要不符")
    data = json.loads(index.read_bytes())
    release = data["release_id"]
    summary = dict(release_id=release, index_sha256=args.index_sha256,
                   clean_host_verified=False, platforms={})
    for system in ("windows", "linux"):
        row, = [r for r in data["packages"] if r["product"] == "player" and r["platform"] == system + "-x64"]
        dock, ds = read(getattr(args, system), row, release, ["base", "save", "resume"])
        trace, ts = read(args.candidate / ("trace-" + system), row, release,
                         ["save", "resume", "vulkan"] + (["d3d12"] if system == "windows" else []))
        exchange, xs = read(getattr(args, "exchange_" + system), row, release, ["exchange"])
        require(dock["index_sha256"] == args.index_sha256 and dock["platform"] == row["platform"]
                and exchange["index_sha256"] == args.index_sha256 and exchange["platform"] == row["platform"]
                and exchange["executable_sha256"] == dock["executable_sha256"]
                and trace["player"]["sha256"] == dock["executable_sha256"], system)
        summary["platforms"][system] = dict(executable_sha256=dock["executable_sha256"], dock=ds,
                                            lighthouse=ts, transfer=xs)
    win, linux = summary["platforms"].values()
    for source, target, origin in ((win, linux, "windows-x64"), (linux, win, "linux-x64")):
        transfer = target["transfer"]
        require(transfer["origin_platform"] == origin and transfer["save_sha256"] == source["dock"]["save_sha256"],
                "跨平台來源不符")
        for key in ("tick", "digest", "physics_digest"):
            require(transfer["runs"]["exchange"][key] == source["dock"]["runs"]["base"][key], key)
    for scenario in ("dock", "lighthouse"):
        for name in ("save", "resume"):
            a, b = win[scenario]["runs"][name], linux[scenario]["runs"][name]
            require(a["digest"] == b["digest"] and a["tick"] == b["tick"], f"{scenario} {name} 跨平台差異")
            if scenario == "dock":
                require(a["physics_digest"] == b["physics_digest"], f"{name} 物理摘要不同")
    with args.output.open("x", encoding="utf8", newline="\n") as target:
        json.dump(summary, target, ensure_ascii=False, indent=2)
        target.write("\n")


if __name__ == "__main__":
    main()
