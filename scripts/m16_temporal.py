"""以原生宿主重播 M16 雙室、鏡面與時域量測，證據保留於獨立工作目錄。"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import tempfile
import uuid


def camera(position, target, fov=60):
    return dict(position=position, target=target, up=[0, 0, 1], fov_y_deg=fov)


def quad(scene, name, p, u, v, base=.6, **mat):
    def point(i, j):
        return [x+i*y+j*z for x, y, z in zip(p, u, v)]
    a, b, c, d = point(0, 0), point(1, 0), point(1, 1), point(0, 1)
    tris = scene["triangles"]
    for verts in ((a, b, c), (a, c, d)):
        tris.append(dict(a=verts[0], b=verts[1], c=verts[2], entity_id=name,
                         primitive_id=len(tris), material=dict(base_color=[base]*3, **mat)))


def target():
    scene = dict(camera=camera([0, 0, 0], [1, 0, 0]), triangles=[])
    quad(scene, "wall", [4, -7, -5], [0, 0, 10], [0, 14, 0],
         base=0, emission=[.25]*3)
    quad(scene, "target", [2, -.45, -.45], [0, 0, .9], [0, .9, 0],
         base=0, emission=[2.25]*3)
    return scene


def room(opened, bright=False):
    # x=±0.05 的兩面、中間門框和門，共用一個 1 × 2 m 開口。
    side = -1 if bright else 1
    scene = dict(camera=camera([2.05*side, 0, 1.5], [4.05*side, 0, 1.5], 60), triangles=[])
    for s in (-1, 1):
        x = .05*s
        quad(scene, "west" if s < 0 else "east", [4.05*s, -2, 0], [0, 0, 3], [0, 4, 0])
        for y in (-2, 2):
            quad(scene, "side", [x, y, 0], [4*s, 0, 0], [0, 0, 3])
        for z in (0, 3):
            quad(scene, "slab", [x, -2, z], [4*s, 0, 0], [0, 4, 0])
        for y in (-2, .5):
            quad(scene, "divider", [x, y, 0], [0, 1.5, 0], [0, 0, 3])
        quad(scene, "header", [x, -.5, 2], [0, 1, 0], [0, 0, 1])
        if not opened:
            quad(scene, "door", [x, -.5, 0], [0, 1, 0], [0, 0, 2])
    for y in (-.5, .5):
        quad(scene, "jamb", [-.05, y, 0], [.1, 0, 0], [0, 0, 2])
    for z in (0, 2):
        quad(scene, "sill", [-.05, -.5, z], [.1, 0, 0], [0, 1, 0])
    quad(scene, "lamp", [-1.5, -1, .5], [0, 0, 2], [0, 2, 0],
         base=0, emission=[100]*3, double_sided=False)
    return scene


def Y(c):
    return .212639*c[0]+.715169*c[1]+.072192*c[2]


def p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1]


def seam_peak(values):
    # 東牆兩個三角形的共邊為 z = .75 * (y + 2)。取垂直距離半個像素內的樣本。
    peak, index = max((v, i) for i, v in enumerate(values)
                      if abs(i//8-3.5-.75*(i%8-3.5)) <= .5)
    return dict(seam_peak=peak, seam_xy=[index % 8, index//8])


def disocclusion(old, move):
    count = 0
    for i, name in enumerate(move["entity_id"]):
        if name != "wall":
            continue
        x, y = (coord+.5+move["motion_px"][i][k]+move["jitter_px"][k]-old["jitter_px"][k]
                for k, coord in enumerate((i % 32, i//32)))
        if 0 <= x < 32 and 0 <= y < 24 and old["entity_id"][int(y)*32+int(x)] == "target":
            assert move["history_weight"][i] == 0
            count += 1
    assert count > 0
    return count


class Run:
    def __init__(self, exe, root):
        self.exe = exe.resolve()
        self.root = root

    def frames(self, scene, size, path=None, **options):
        op = "stream" if path is not None else "reference"
        if path is not None:
            options["camera_path"] = path
        req = dict(operation=f"game.render.{op}", protocol="1.0", request_id=uuid.uuid4().hex,
                   parameters=dict(scene=scene, width=size[0], height=size[1], **options))
        (self.root / f"{req['request_id']}.json").write_text(json.dumps(req), encoding="utf-8")
        proc = subprocess.run([self.exe, "--root", self.root], input=json.dumps(req)+"\n",
                              capture_output=True, encoding="utf-8")
        if proc.returncode:
            raise RuntimeError((proc.stdout+proc.stderr)[:1500])
        item = json.loads(proc.stdout)["result"]["items"][0]
        if "frames" not in item:
            raise RuntimeError(str(item)[:500])
        frames = []
        for row in item["frames"]:
            img = json.loads(Path(row["artifact"]).read_bytes())
            assert img["status"] == "ok", img["status"]
            img["artifact"] = row["artifact"]
            img["elapsed_ms"] = row["elapsed_ms"]
            frames.append(img)
        return frames

    def movement(self, low=False):
        cam = camera([0, 1.1, 0], [1, 1.1, 0])
        path = [{}, {}, cam, {}, {}, {"cut": True}, {}, {"page_generation": 44},
                {"page_generation": 44}, {"dev_generation": 2}]
        cfg = dict(gi=False, jitter=True, reflection_rays=0)
        if low:
            cfg.update(input_width=16, input_height=12)
        frames = self.frames(target(), (32, 24), path, seed=7, temporal=cfg)
        old, move, after = frames[1:4]
        revealed = [i for i, name in enumerate(old["entity_id"])
                    if name == "target" and move["entity_id"][i] == "wall"
                    and after["entity_id"][i] == "wall"]
        assert len(revealed) > 10
        assert old["reused_pixels"] and move["reused_pixels"]
        assert all(frames[i]["reused_pixels"] == 0 for i in (0, 5, 7, 9))
        residual = p95([abs(Y(after["rgb"][i])-.25)/2 for i in revealed])
        assert residual <= .05
        assert not any(any(abs(k) > 1e-7 for k in move["history_difference"][i]) for i in revealed)
        assert max(abs(v[0]) for v in move["motion_px"]) > 1
        return dict(input_size=[old["input_width"], old["input_height"]], revealed=len(revealed),
                    disoccluded=disocclusion(old, move),
                    residual_p95=residual, artifacts=[f["artifact"] for f in frames],
                    reused=[f["reused_pixels"] for f in frames],
                    reset=[f["history_reset"] for f in frames])

    def mirror(self):
        scene = dict(camera=camera([0, 0, 0], [1, 0, 0]), triangles=[])
        quad(scene, "mirror", [2, -3, -3], [0, 0, 6], [0, 6, 0],
             base=1, metallic=1, roughness=0)
        quad(scene, "marker", [-2, -1, -1], [0, 2, 0], [0, 0, 2],
             base=0, emission=[3, 1, 0])
        img, = self.frames(scene, (9, 9), [{}], temporal=dict(gi=False, jitter=False))
        assert img["entity_id"][40] == "mirror" and img["reflection_entity"][40] == "marker"
        assert img["rgb"][40][0] > 0
        return img["artifact"]

    def double_room(self, full):
        size = (8, 8)
        closed, opened = room(False), room(True)
        bright, = self.frames(room(False, True), size, spp=128, seed=4, max_depth=8)
        B = statistics.mean(map(Y, bright["rgb"]))
        assert B > 0
        refs = []
        for scene in (closed, opened):
            pilot, = self.frames(scene, size, spp=128, seed=1, max_depth=8)
            budget = .01*B if scene is closed else .15*statistics.mean(map(Y, pilot["rgb"]))
            if full:
                pilot, = self.frames(scene, size, convergence=True, spp=1024, seed=21,
                                     max_depth=8 if scene is closed else 16,
                                     error_budget=max(budget, 1e-9))
            refs.append(pilot)
        assert sum(map(Y, refs[1]["rgb"])) > 0
        path = [{} for _ in range(360)]
        path[120]["scene"] = opened
        path[240]["scene"] = closed
        results = []
        for grid, enabled in (("fixed", True), ("fixed", False), ("follow", True)):
            cfg = dict(gi=True, enabled=enabled, grid=grid, jitter=False, probe_rays=32,
                       max_probes=432, spacing_m=.75, reflection_rays=1, origin=[0, 0, 1.5])
            frames = self.frames(closed, size, path, temporal=cfg, seed=42)
            rows = []
            for index, frame in enumerate(frames):
                is_open = 120 <= index < 240
                ref = refs[int(is_open)]
                assert ref["metadata"]["source"] == frame["metadata"]["source"]
                values, truth = list(map(Y, frame["rgb"])), list(map(Y, ref["rgb"]))
                assert set(frame["entity_id"]) == {"east"}
                assert frame["probe_count"] > 0 and frame["probe_lookups"] > 0
                error = [abs(a-b) for a, b in zip(values, truth)]
                mae = [statistics.mean(abs(a[k]-b[k]) for a, b in zip(frame["rgb"], ref["rgb"]))
                       for k in range(3)]
                edge = max((v, i) for i, v in enumerate(values) if i % 8 in (0, 7))
                normalized = sum(error)/sum(truth) if is_open else p95(values)/B
                rows.append(dict(frame=index, artifact=frame["artifact"], reference=ref["artifact"],
                                 y_p95=p95(values), region_mean_8x8=statistics.mean(values),
                                 edge_peak=edge[0], edge_xy=[edge[1] % 8, edge[1]//8],
                                 **seam_peak(values),
                                 excess_area=sum(v > .01*B for v in values)/len(values), mae_rgb=mae,
                                 normalized=normalized, within=normalized <= (.15 if is_open else .01),
                                 elapsed_ms=frame["elapsed_ms"], probe_rays=frame["probe_rays"]))
            phases = []
            for start in (0, 120, 240):
                first = next((i for i in range(111)
                              if all(row["within"] for row in rows[start+i:start+i+10])), None)
                worst = max(row["normalized"] for row in rows[start+90:start+120])
                phases.append(dict(first_frame=first, first_ms=None if first is None else first*1000/60,
                                   worst_last30=worst, within=worst <= (.15 if start == 120 else .01)))
            results.append(dict(grid=grid, history=enabled, phases=phases, frames=rows))
        ok = all(img["convergence"]["converged"] for img in refs)
        for i, ref in enumerate(refs):
            conv = ref["convergence"]
            if conv["eligible"]:
                final_budget = .15*statistics.mean(map(Y, ref["rgb"])) if i else .01*B
                ok &= max(conv["ci95_half"], conv["sample_delta"], conv["depth_delta"]) < final_budget*.1
        status = "indeterminate"
        if ok:
            status = "passed" if all(p["within"] for p in results[0]["phases"]) else "failed"
        return dict(status=status, B=B, bright=bright["artifact"], measurements=results,
                    convergence=[r["convergence"] for r in refs])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--full", action="store_true", help="執行八種子加倍參考")
    parser.add_argument("--movement-only", action="store_true")
    args = parser.parse_args()
    output = Path(".runtime/m16")
    output.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=output, prefix="temporal-")).resolve()
    print(root, flush=True)
    exe = Path(shutil.copy2(args.exe, root / args.exe.name))
    run = Run(exe, root)
    report = dict(platform=platform.platform(), exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest())
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        report["A05"] = list(pool.map(run.movement, [False, True]))
    report["mirror"] = run.mirror()
    path = root / "results.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("A05", [row["residual_p95"] for row in report["A05"]], "mirror", report["mirror"], flush=True)
    if not args.movement_only:
        report["A04"] = run.double_room(args.full)
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("A04", report["A04"]["status"], "B", report["A04"]["B"])
        for row in report["A04"]["measurements"]:
            print(row["grid"], row["history"], row["phases"])
        if report["A04"]["status"] == "failed":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
