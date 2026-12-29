"""獨立解開本機候選的玩家，錄製碼頭任務並回放另一平台的原始記錄。"""
import argparse
import json
from pathlib import Path
import shutil

from m17_player import Run, analyse, compare, read_capture, read_trace
from m20_dock_profile import SYSTEM, WINDOWS, digest, require, stage
from m20_island_route import capabilities, journey, samples


def summarize(paths, dest, pin, release, profile, island=None):
    by_platform = json.loads(profile.read_bytes())
    require(by_platform["release_id"] == release and by_platform["index_sha256"] == pin, "隔離測試版本不符")
    runs = {}
    reference = None
    for folder in paths:
        row = json.loads((folder / "result.json").read_bytes())
        mode = row["mode"]
        require(mode in ("record", "exchange", "split"), mode)
        system = row["platform"].removesuffix("-x64")
        product = by_platform["platforms"][system]
        base = product["dock"]["runs"]["base"]
        key = system + "_" + mode
        require(key not in runs and row["release_id"] == release and row["index_sha256"] == pin
                and row["executable_sha256"] == product["executable_sha256"], key)
        raw = folder / "logs" / (mode + ".json")
        trace = folder / "rainy.jsonl"
        require(row["result_sha256"] == digest(raw) and row["trace_sha256"] == digest(trace), key)
        payload = json.loads(raw.read_bytes())
        if island:
            caps = folder / "logs" / "capabilities.json"
            require(row["capabilities_sha256"] == digest(caps) and
                    row["island_sha256"] == capabilities(json.loads(caps.read_bytes()), island), key)
        require(row["tick"] == base["tick"] == payload["tick"]
                and row["digest"] == base["digest"] == payload["digest"]
                and row["physics_digest"] == base["physics_digest"] == payload["observation"]["effects"]["digest"]
                and payload["observation"]["rewards"] == 1 and payload["observation"]["returned"], key)
        if mode == "record":
            _, frames = read_trace(trace)
            require(len(frames) == row["tick"] and frames[-1]["digest"] == row["digest"], key)
            if island:
                require(row["journey"] == journey(frames), key + " 海島路線")
            if reference is not None:
                compare(reference, frames, key, 0)
            reference = frames
        else:
            require(payload["replayed"], key)
        if mode == "split":
            require(row["capture_sha256"] == digest(folder / "split.bmp")
                    and row["frames"] == payload["renderer"]["frames"] == row["secondary_frames"] > 0, key)
            read_capture(payload, folder / "split.bmp", row["backend"], "split")
            if island:
                require(row["island_frames"] == samples(folder / "film", payload["renderer"], 3500), key)
        runs[key] = row
    require(set(runs) == {"windows_record", "linux_record", "windows_exchange", "linux_exchange", "windows_split"},
            "缺少雙向錄製、互換或 Windows 雙鏡頭回放")
    for key in ("windows_exchange", "linux_exchange", "windows_split"):
        peer = runs["windows_record" if key.startswith("linux") else "linux_record"]
        require(runs[key]["origin_platform"] == peer["platform"]
                and runs[key]["trace_sha256"] == peer["trace_sha256"], key)
    with dest.open("x", encoding="utf8", newline="\n") as out:
        json.dump(dict(release_id=release, index_sha256=pin, profile_sha256=digest(profile),
                       compared_ticks=len(reference), runs=runs), out, indent=2)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--peer", type=Path, help="另一平台的錄製目錄")
    parser.add_argument("--backend", choices=["d3d12", "vulkan"], help="另行啟動視窗雙鏡頭回放")
    parser.add_argument("--summarize", type=Path, nargs=5, help="核對兩份錄製、兩份互換和 Windows 視窗回放")
    parser.add_argument("--profile", type=Path, help="雙平台隔離驗收摘要")
    parser.add_argument("--island", type=Path, help="核對凍結地圖編譯器 --check 的 JSON，視窗另記錄至第 3500 步")
    args = parser.parse_args()
    index = args.index.resolve(strict=True)
    require(digest(index) == args.index_sha256, "發行索引摘要不符")
    data = json.loads(index.read_bytes())
    if args.summarize:
        if not args.profile:
            parser.error("--summarize 需要 --profile")
        return summarize(args.summarize, args.output, args.index_sha256, data["release_id"], args.profile, args.island)
    row, = [r for r in data["packages"] if r["platform"] == SYSTEM and r["product"] == "player"]
    out = args.output.resolve()
    require(not out.is_relative_to(index.parent), "輸出位置必須在封裝目錄外")
    require(not args.backend or args.peer, "視窗驗收需要另一平台的原始回放")
    out.mkdir(parents=True, mode=0o700, exist_ok=False)
    folder = out / "碼頭 玩家"
    archive = index.parent / row["filename"]
    stage(index, args.index_sha256, row, archive, folder)
    exe = folder / ("b3d-player.exe" if WINDOWS else "b3d-player")
    test = Run(exe, out / "logs", False)
    name = "split" if args.backend else "exchange" if args.peer else "record"
    evidence = dict(release_id=data["release_id"], index_sha256=args.index_sha256, platform=SYSTEM,
                    executable_sha256=digest(exe), mode=name)
    if args.island:
        caps = test.call("capabilities", "--capabilities")
        evidence.update(island_sha256=capabilities(caps, args.island),
                        capabilities_sha256=digest(test.out / "capabilities.json"))
    if not args.peer:
        trace = out / "rainy.jsonl"
        result = test.call(name, "--headless", "--dock", "--dock-measure", "--trace", trace)
        _, rows = read_trace(trace)
        baseline = analyse(rows, False)
        require(baseline["digest"] == result["digest"], "錄製終態")
        evidence.update(stages=baseline["stages"], route=baseline["route"])
        if args.island:
            evidence["journey"] = journey(rows)
    else:
        peer = json.loads((args.peer / "result.json").read_bytes())
        other = "linux-x64" if WINDOWS else "windows-x64"
        require(peer["mode"] == "record" and peer["platform"] == other and
                peer["index_sha256"] == args.index_sha256 and peer["release_id"] == data["release_id"],
                "需使用同一版另一平台的錄製")
        trace = out / "rainy.jsonl"
        shutil.copyfile(args.peer / "rainy.jsonl", trace)
        require(digest(trace) == peer["trace_sha256"], "回放檔案摘要不符")
        flags = ["--headless"]
        if args.backend:
            image = out / "split.bmp"
            flags = ["--backend", args.backend, "--dock-view", "split", "--particles", "0",
                     "--capture", image, "--capture-tick", "2600" if args.island else "270"]
            if args.island:
                flags.extend(["--dock-record", out / "film", "--dock-record-through", "3500"])
        result = test.call(name, "--replay", trace, *flags)
        require(result["replayed"] and result["tick"] == peer["tick"] and result["digest"] == peer["digest"]
                and result["observation"]["effects"]["digest"] == peer["physics_digest"], "跨平台回放不符")
        if args.backend:
            read_capture(result, image, args.backend, "split")
            r = result["renderer"]
            require(r["secondary_frames"] == r["frames"] > 0 and not r["fallbacks"]
                    and r["capture"]["tick"] >= 270 and result["dock"]["dust"]["live"] == 0, "雙鏡頭未完成")
            evidence.update(backend=r["backend"], device=r["device"]["name"], frames=r["frames"],
                            secondary_frames=r["secondary_frames"], capture_tick=r["capture"]["tick"],
                            capture_sha256=digest(image))
            if args.island:
                require(r["capture"]["tick"] >= 2600, "缺少燈塔擷取")
                evidence["island_frames"] = samples(out / "film", r, 3500)
        evidence.update(origin_platform=other)
        require(digest(trace) == peer["trace_sha256"], "回放期間檔案變更")
    obs = result["observation"]
    require(obs["rewards"] == 1 and obs["returned"] and obs["stage"] == "completed", "未完成任務")
    stage(index, args.index_sha256, row, archive, folder)
    evidence.update(tick=result["tick"], digest=result["digest"], physics_digest=obs["effects"]["digest"],
                    trace_sha256=digest(trace), result_sha256=digest(test.out / (name + ".json")))
    test.report["passed"] = True
    test.save()
    (out / "result.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    print(SYSTEM, name, result["tick"], result["digest"])


if __name__ == "__main__":
    main()
