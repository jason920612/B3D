"""從原生雙視圖逐幀記錄與 PPM 獨立核對 M12-A05。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re

WIDTH, HEIGHT = 1920, 1080
RAM, VRAM = 4 << 30, 3 << 30
LIMIT_NS = 2_000_000
FRAMES, WARMUP = 9000, 1800
HEX = re.compile("[0-9a-f]{64}")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def number(row, field, minimum=0):
    x = row[field]
    require(type(x) is int and x >= minimum, field)
    return x


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cells(origins, radius):
    return {f"{o + dx},{y}" for o in origins
            for dx in range(-radius, radius + 1) for y in range(-radius, radius + 1)}


def unique(row, key):
    items = row[key]
    require(isinstance(items, list) and len(items) == len(set(items)), key)
    return set(items)


def stats(values, threshold=None):
    ordered = sorted(values)
    n = len(ordered)
    require(n > 0, "no_samples")
    result = dict(n=n, maximum=ordered[-1])
    for p in (50, 95, 99):
        result[f"p{p}"] = ordered[(p*n+99)//100-1]
    if threshold is not None:
        run = longest = total = 0
        for x in values:
            run = run+1 if x > threshold else 0
            longest = max(longest, run)
            total += x > threshold
        result.update(over=total, longest_consecutive=longest, threshold=threshold)
    return result


def ppm(path, view):
    raw = path.read_bytes()
    header = re.match(rb"P6\s+1920\s+1080\s+255(?:\r\n|\n)", raw)
    require(header and len(raw) == header.end() + WIDTH*HEIGHT*3, f"ppm_format: {path.name}")
    # P6 是 RGB 列序。不依靠執行程式回報的圖元數或摘要判斷是否有畫面。
    pixels = memoryview(raw)[header.end():]
    rgb = bytearray()
    for y in range(0, HEIGHT, 4):
        line = pixels[y*WIDTH*3:(y+1)*WIDTH*3]
        for x in range(0, len(line), 12):
            rgb.extend(line[x:x+3])
    covered = sum(bool(rgb[i] or rgb[i+1] or rgb[i+2]) for i in range(0, len(rgb), 3))
    require(sha(rgb) == view["hash"] and covered == view["covered"], f"ppm_samples: {path.name}")
    require(rgb != rgb[:3] * (len(rgb)//3), f"ppm_flat: {path.name}")
    return sha(raw)


def frame_data(row, tick, previous, old_ns):
    require(number(row, "frame") == number(row, "tick") == tick, "frame_or_tick")
    ns = number(row, "elapsed_ns", 1)
    require(ns > old_ns, "clock")
    for field in ("commit_ns", "step_ns", "render_ns"):
        require(number(row, field, 1) <= ns-old_ns, f"time_bounds: {field}")
    origins, expected = [], []
    require(len(row["views"]) == 2, "view_count")
    for i, view in enumerate(row["views"]):
        # 以半公尺為整數單位，負位置向下取整。與受測實作無共用換格邏輯。
        half_m = -4400 + tick-1 + i*300
        origin = half_m // 512
        require(math.isclose(view["x"], half_m/2, rel_tol=0., abs_tol=.001)
                and view["origin"] == origin, f"trajectory: {i}")
        require(HEX.fullmatch(view["hash"]) and 0 < number(view, "covered") <= WIDTH*HEIGHT//16,
                f"image: {i}")
        origins.append(origin)
        expected.append(cells([origin], 2))
    require(row["views"][0]["hash"] != row["views"][1]["hash"], "duplicate_views")
    active = unique(row, "active")
    near = expected[0] | expected[1]
    wanted = cells(origins, 4)
    require(unique(row, "required") == near, "near_set")
    require(not unique(row, "missing") and near <= active, "required_missing")
    require(wanted <= active, "prefetch_gap")
    require(unique(row, "unloaded") == previous-active, "unloaded")
    require(unique(row, "required_reads") == near-previous, "required_reads")
    require(number(row, "reads") == len(active-previous), "reads")
    require(unique(row, "fallback_lod") <= active, "fallback_lod")
    geom = row["cell_vertices"]
    require(set(geom) == active and all(type(v) is int and v >= 0 and v % 3 == 0
                                        for v in geom.values()), "cell_vertices")
    for i, view in enumerate(row["views"]):
        require(number(view, "vertices", 1) == sum(geom[key] for key in expected[i]),
                f"draw_vertices: {i}")
    for field in ("ram_private", "ram_peak", "ram_staging", "vram_resident", "vram_usage"):
        number(row, field, 1)
    return active, origins, ns


def deficit_check(row, count, active, required):
    require(row["committed"] is False and row["tick"] == count
            and row["requested_tick"] == row["retry_tick"] == count + 1, "budget_commit")
    require(unique(row, "active") == active and row["reads"] == 0, "budget_state")
    require(number(row["deficit"], "ram_bytes", 1) == number(row["estimated"], "ram_bytes", 2)-1,
            "budget_shortfall")
    require(unique(row, "missing") == required
            and all(row["failures"][c]["reason"] == "RESOURCE_EXHAUSTED" for c in required), "budget_missing")
    return row["deficit"]

def load_events(workspace, meta, count):
    directory = sha(meta["deficit"]["instance_id"].encode())
    log = workspace/"world-stream"/directory/"logs"/(meta["log_id"] + ".json")
    raw = log.read_bytes()
    require(sha(raw) == meta["log_id"], "log_digest")
    events = json.loads(raw)
    require(len(events) == count, "log_count")
    return events


def check_event(event, tick, revision, active, previous):
    inputs = event["input"]
    require(event["tick"] == inputs["tick"] == tick and event["revision"] == revision,
            "log_tick_or_revision")
    require(inputs["budget"] == dict(ram_bytes=RAM, vram_bytes=VRAM), "log_budget")
    require(unique(event, "activated") == active-previous and
            unique(event, "unloaded") == previous-active, "log_transition")
    require(len(inputs["sources"]) == 2, "log_source_count")
    max_error = 0.
    for i, src in enumerate(inputs["sources"]):
        x, half = divmod(-4400 + tick-1 + i*300, 512)
        # 30 * (tick / 60.) 可能與以半公尺計算的精確目標相差末位。格索引仍必須精確。
        actual = src["position"]["local"][0]
        error = abs(actual-half/2)
        require(error <= 1e-9, f"log_local_x: {i}")
        max_error = max(max_error, error)
        require(src == dict(source_id=f"view{i}", radius=2, prefetch=4, velocity_mps=[30, 0, 0],
                            position=dict(cell=[str(x), "0", "0"], local=[actual, 32., 2.])),
                f"log_source: {i}")
    return max_error


def verify(root, count, workspace):
    raw = (root/"result.json").read_bytes()
    meta = json.loads(raw)
    provenance = (root/"provenance.json").read_bytes()
    capture = json.loads(provenance)
    require(capture["world"] == "coastal-full" and capture["revision"] == meta["revision"]
            and capture["instance"] == meta["deficit"]["instance_id"]
            and HEX.fullmatch(capture["host"]) and HEX.fullmatch(capture["runner"]), "capture_identity")
    warm = WARMUP if count == FRAMES else 0
    require(meta["frames"] == count and meta["warmup"] == warm and meta["seed"] == 42
            and meta["timing"] == "paced_60hz", "route_profile")
    require(meta["ram_budget"] == RAM and meta["vram_budget"] == VRAM, "budget_profile")
    require(meta["adapter"] and meta["revision"], "missing_identity")
    require(meta["backend"] == "d3d12" and meta["resolution"] == [WIDTH, HEIGHT], "image_profile")
    require(HEX.fullmatch(meta["log_id"]) and meta["deficit"]["revision"] == meta["revision"],
            "stream_identity")
    pid = number(meta, "pid", 1)
    events = load_events(workspace, meta, count) if workspace else None
    max_error = 0.
    frames_sha = hashlib.sha256()
    views = [set(), set()]
    low = [WIDTH*HEIGHT//16]*2
    high = [0, 0]
    timings = {key: [] for key in ("commit_ns", "step_ns", "render_ns", "frame_ns")}
    by_activity = {"unchanged": [], "load_or_unload": []}
    wall = {key: [] for key in timings}
    wall_waits, wall_fallback = [], []
    wall_begin = wall_end = wall_elapsed = 0
    memory = dict.fromkeys(("ram_private", "ram_peak", "ram_staging", "vram_resident", "vram_usage"), 0)
    captures, waits, degraded = {}, [], []
    previous, prior_origins = set(), None
    ticks = ns = cold = start = end = reads = unloads = 0
    changes = [0, 0]
    with (root/"frames.jsonl").open("rb") as rows:
        for tick, line in enumerate(rows, 1):
            try:
                require(tick <= count, "unexpected_frame")
                frames_sha.update(line)
                row = json.loads(line)
                old_ns = ns
                active, origins, ns = frame_data(row, tick, previous, old_ns)
                if events:
                    max_error = max(max_error, check_event(events[tick-1], tick, meta["revision"],
                                                           active, previous))
                # 第一幀跨過 30 秒者仍是暖機幀。從該次完成起取樣，保留橫跨 120 秒的末幀。
                if not wall_begin and ns >= 30_000_000_000:
                    wall_begin = ns
                elif wall_begin and not wall_end:
                    for name in wall:
                        wall[name].append(ns-old_ns if name == "frame_ns" else row[name])
                    if row["required_reads"]:
                        wall_waits.append(tick)
                    if row["fallback_lod"]:
                        wall_fallback.append(tick)
                    wall_elapsed = ns-wall_begin
                    if wall_elapsed >= 120_000_000_000:
                        wall_end = tick
                if tick == 1:
                    cold = number(row, "cold_ns", ns)
                if tick == warm:
                    start = ns
                if tick > warm:
                    by_activity["unchanged" if active == previous else "load_or_unload"].append(row["commit_ns"])
                    for name in timings:
                        timings[name].append(ns-old_ns if name == "frame_ns" else row[name])
                    if row["required_reads"] and tick != 1:
                        waits.append(tick)
                    if row["fallback_lod"]:
                        degraded.append(tick)
                for name in memory:
                    memory[name] = max(memory[name], row[name])
                for i, view in enumerate(row["views"]):
                    views[i].add(view["hash"])
                    low[i] = min(low[i], view["covered"])
                    high[i] = max(high[i], view["covered"])
                    if tick in (1, warm+1, count):
                        name = f"view-{i}-{tick}.ppm"
                        captures[name] = ppm(root/name, view)
                    if prior_origins and origins[i] != prior_origins[i]:
                        changes[i] += 1
                previous, prior_origins = active, origins
                reads += row["reads"]
                unloads += len(row["unloaded"])
                ticks = tick
                if tick > warm and not end and ns-start >= 120_000_000_000:
                    end = tick
            except (KeyError, TypeError, OSError, ValueError) as exc:
                raise ValueError(f"frame {tick}: {exc}") from exc
    require(ticks == count, f"truncated: {ticks}/{count}")
    require(all(len(v) > 1 for v in views), "static_camera")
    if count == FRAMES:
        require(changes == [17, 18], "route_incomplete")
    shortfall = deficit_check(meta["deficit"], count, previous, cells(prior_origins, 2))
    measured = {key: stats(values, LIMIT_NS if key == "commit_ns" else None)
                for key, values in timings.items()}
    checks = dict(commit=measured["commit_ns"]["p95"] <= LIMIT_NS,
                  no_required_wait=not waits, full_detail=not degraded,
                  ram=max(memory["ram_private"], memory["ram_peak"], memory["ram_staging"]) <= RAM,
                  vram=max(memory["vram_resident"], memory["vram_usage"]) <= VRAM)
    if count == FRAMES:
        require(wall_end, "incomplete_wall_time")
        checks["timed_intervals"] = start >= 30_000_000_000 and end > 0
        checks["wall_commit"] = stats(wall["commit_ns"])["p95"] <= LIMIT_NS
        checks["wall_no_required_wait"] = not wall_waits
        checks["wall_full_detail"] = not wall_fallback
    window = None
    if wall_end:
        window = dict(first_frame=wall_end-len(wall["commit_ns"])+1, last_frame=wall_end,
                      start_ns=wall_begin, elapsed_ns=wall_elapsed,
                      required_read_frames=wall_waits, fallback_frames=wall_fallback,
                      statistics={key: stats(values, LIMIT_NS if key == "commit_ns" else None)
                                  for key, values in wall.items()})
    return dict(pid=pid, adapter=meta["adapter"], revision=meta["revision"],
                host_sha256=capture["host"], runner_sha256=capture["runner"],
                instance_id=meta["deficit"]["instance_id"], log_id=meta["log_id"],
                event_log_checked=events is not None, wall_window=window,
                max_log_error_m=max_error if events else None,
                frames=ticks, warmup=warm, first_frame_ns=cold, warmup_ns=start, measured_ns=ns-start,
                crossed_120s_at_frame=end or None, elapsed_ns=ns,
                frame_rate_hz=(ticks-warm)*1e9/(ns-start), statistics=measured, peak_bytes=memory,
                commit_by_activity_ns={k: stats(v, LIMIT_NS) for k, v in by_activity.items() if v},
                required_read_frames=waits, fallback_frames=degraded, reads=reads, unloads=unloads,
                origin_changes=changes, distinct_images=[len(v) for v in views],
                min_coverage=low, max_coverage=high, deficit=shortfall, checks=checks,
                sha256={"frames.jsonl": frames_sha.hexdigest(), "result.json": sha(raw),
                        "provenance.json": sha(provenance), **captures})


def report(paths, frames, workspace=None):
    require(2 <= frames <= FRAMES, "frame_count")
    require(1 <= len(paths) <= 3, "round_count")
    results = []
    for index, root in enumerate(paths, 1):
        try:
            checked = verify(root, frames, workspace)
            for prev in results:
                require(prev["pid"] != checked["pid"], "duplicate_pid")
                require(prev["instance_id"] != checked["instance_id"], "duplicate_instance")
                require(prev["host_sha256"] == checked["host_sha256"]
                        and prev["runner_sha256"] == checked["runner_sha256"], "mixed_binaries")
                require(prev["revision"] == checked["revision"]
                        and prev["adapter"] == checked["adapter"], "mixed_revision_or_device")
                require(prev["sha256"]["frames.jsonl"] != checked["sha256"]["frames.jsonl"],
                        "duplicate_recording")
            results.append(checked)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise ValueError(f"round {index}: {exc}") from exc
    # 驅動、處理器及儲存環境需獨立驗證。即使逐幀核對成功，也不授予 G1。
    return dict(case="M12-A05", rounds=results, g1="blocked",
                three_full_routes=frames == FRAMES and len(results) == 3,
                local_limits=all(all(r["checks"].values()) for r in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--frames", type=int, default=FRAMES)
    parser.add_argument("--workspace", type=Path, help="另行核對已提交事件與來源")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = report(args.runs, args.frames, args.workspace)
        result["evidence"] = "verified"
        code = 0 if not result["three_full_routes"] or result["local_limits"] else 1
    except (KeyError, OSError, TypeError, ValueError) as exc:
        result = dict(case="M12-A05", evidence="failed", error=str(exc))
        code = 2
    with args.out.open("x", encoding="utf8", newline="\n") as out:
        print(json.dumps(result, ensure_ascii=False, indent=2), file=out)
    print(json.dumps({k: v for k, v in result.items() if k != "rounds"}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
