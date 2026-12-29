"""檢查 M16 雙室各設定的誤差及正負方向的探針網格滾動。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from m16_temporal import Run, camera, target


def verify_scroll(exe, root):
    run = Run(exe, root)
    # Camera stays in front of a stationary target. Only its y coordinate moves.
    path = (0., 2.05, 2.25, 2.26, 3.75, 3.76, -2.25, -2.26, -3.76, 0.)
    track = [camera([0, y, 0], [1, y, 0]) for y in path]
    report = {}
    for grid in ("fixed", "follow"):
        cfg = dict(gi=True, grid=grid, spacing_m=.75, max_probes=432,
                   origin=[0, 0, 0], jitter=False, probe_rays=4)
        frames = run.frames(target(), (8, 8), track, seed=42, temporal=cfg)
        assert len(frames) == len(path)
        fine, coarse = [], []
        for frame in frames:
            assert frame["probe_count"] == 432 and frame["probe_rays"] == 1728
            for points, layer in zip((fine, coarse), frame["grids"], strict=True):
                points.append(layer["origin"][1]+(layer["side"]-1)*layer["spacing_m"]/2)
        if grid == "follow":
            assert fine == [0., 1.5, 2.25, 2.25, 3.75, 3.75, -2.25, -3., -4.5, 0.]
            assert coarse == [0., 0., 0., 1.5, 1.5, 3., 0., -1.5, -3., 0.]
        else:
            assert fine == coarse == [0.] * len(path)
        report[grid] = dict(eye_y=path, fine_y=fine, coarse_y=coarse)
    return report


def verify_probes(source):
    data = json.loads(source.read_bytes())
    task = data["A04"]
    assert task["status"] == "passed"
    assert len(task["convergence"]) == 2
    assert all(c["converged"] and c["eligible"] for c in task["convergence"])
    settings = [(row["grid"], row["history"]) for row in task["measurements"]]
    assert settings == [("fixed", True), ("fixed", False), ("follow", True)]
    cases = []
    for row in task["measurements"]:
        frames = row["frames"]
        assert [f["frame"] for f in frames] == list(range(360))
        assert all(f["probe_rays"] == 432*32 for f in frames)
        worst = []
        for start, limit in [(0, .01), (120, .15), (240, .01)]:
            tail = frames[start+90:start+120]
            peak = max(f["normalized"] for f in tail)
            assert all(f["within"] and 0 <= f["normalized"] <= limit for f in tail), (settings, start, peak)
            worst.append(peak)
        opening = frames[210:240]
        peak = max(opening, key=lambda f: f["seam_peak"])
        first = next(i for i in range(111) if all(
            f["normalized"] <= .15 for f in frames[120+i:130+i]))
        assert first == row["phases"][1]["first_frame"]
        cases.append(dict(grid=row["grid"], history=row["history"], worst=worst,
                          first_open_run=first,
                          peak_mean_8x8=max(f["region_mean_8x8"] for f in opening),
                          peak_seam=peak["seam_peak"], seam_xy=peak["seam_xy"],
                          peak_mae_rgb=[max(f["mae_rgb"][k] for f in opening) for k in range(3)],
                          peak_closed_excess_area=max(f["excess_area"] for f in frames[90:120]+frames[330:])))
    assert [f["input_size"] for f in data["A05"]] == [[32, 24], [16, 12]]
    assert all(f["residual_p95"] <= .05 and f["disoccluded"] > 0 for f in data["A05"])
    return dict(exe_sha256=data["exe_sha256"], results_sha256=sha256(source.read_bytes()).hexdigest(),
                cases=cases, bright_reference=task["B"],
                convergence=[{k: v for k, v in row.items() if k not in {"series", "checkpoint"}}
                             for row in task["convergence"]],
                residual_p95=[v["residual_p95"] for v in data["A05"]])


def main():
    if not __debug__:
        raise SystemExit("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="results.json from m16_temporal.py --full")
    parser.add_argument("--exe", type=Path, required=True)
    args = parser.parse_args()
    summary = verify_probes(args.results)
    assert sha256(args.exe.read_bytes()).hexdigest() == summary["exe_sha256"]
    with tempfile.TemporaryDirectory(dir=args.results.parent) as tmp:
        summary["scroll"] = verify_scroll(args.exe, Path(tmp).resolve())
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
