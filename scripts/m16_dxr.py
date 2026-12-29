"""M16-A02 逐射線 DXR 1.1 硬體候選和局部雙精度對照。"""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import tempfile
import uuid

from m16_trace import quad, replay_a02, require


def extra_cases(invoke):
    # 遠處三軸先以 double 平移，斜射方向不依靠中央共邊。
    for shift in (0, 2**20):
        origin = [shift, -shift, shift]
        triangles = quad(1, "cutout", 10, opacity=.5, cutoff=.5, double_sided=False)
        for tri in triangles:
            for vertex in ("a", "b", "c"):
                tri[vertex] = [x + y for x, y in zip(tri[vertex], origin)]
        def ray(name, direction, **fields):
            return dict(ray_id=name, origin=origin, direction=direction, t_max_m=2, **fields)
        rays = [ray("oblique", [4, 1, 0]), ray("miss", [1, 2, 0]), ray("back", [-1, 0, 0]),
                ray("start_closed", [1, 0, 0], t_min_m=1),
                ray("start_open", [1, 0, 0], t_min_m=1, open=True),
                ray("end_closed", [1, 0, 0]), ray("end_open", [1, 0, 0], open=True)]
        rays[2]["origin"] = [shift + 2, -shift, shift]
        rays[5]["t_max_m"] = rays[6]["t_max_m"] = 1
        result = invoke(dict(triangles=triangles), rays)
        hits = result["rays"]
        require([r["blocked"] for r in hits] == [True, False, False, True, False, True, False], hits)
        require(all(not h["front_face"] and not h["covered"] for h in hits[2]["events"])
                and hits[2]["events"], hits[2])
        truth = math.sqrt(17) / 4
        event = hits[0]["events"][0]
        lo, hi = event["t_interval_m"]
        require(lo <= truth <= hi, event)
        raw = result["comparison"][0]["raw_checks"][0]
        lo, hi = raw["raw_t_interval_m"]
        require(lo <= truth <= hi, raw)


def run(exe, root, settings, report, editor=None):
    totals = Counter()
    failures = []
    command = [exe, "--root", root]
    if editor:
        launcher = editor / "b3d-editor.exe"
        package_python = editor / "python/python.exe"
        cli = [package_python, "-B", "-m", "b3d"]
        schema = subprocess.run([launcher, "schema", "game.render.trace", "--json"],
                                cwd=editor, capture_output=True, check=True, timeout=120)
        report["editor"] = dict(launcher_sha256=hashlib.sha256(launcher.read_bytes()).hexdigest(),
                                schema=json.loads(schema.stdout), path=str(editor))
        require(report["editor"]["schema"]["items"][0]["operation"] == "game.render.trace", report["editor"])
        workspace = Path(root) / "射線 驗證"
        subprocess.run([*cli, "workspace", "init", "dxr", "--path", workspace, "--json"],
                       cwd=editor, capture_output=True, check=True, timeout=120)
        command = [*cli, "execute", "--stdin", "--json"]

    def invoke(scene, rays, *, overflow=False):
        config = dict(settings)
        if overflow:
            config["capacity"] = 1
        request = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation="game.render.trace",
                       parameters=dict(scene={**scene, "dxr": config}, rays=rays))
        if editor:
            request.update(workspace=str(workspace), branch="main")
        proc = subprocess.run(command, cwd=editor, input=(json.dumps(request) + "\n").encode(),
                              capture_output=True, timeout=120)
        answer = json.loads(proc.stdout)
        report["queries"].append(dict(request=deepcopy(request), response=answer))
        if not answer["success"]:
            if answer["error"]["code"] == "CAPABILITY_UNAVAILABLE":
                report["status"] = "unavailable"
            raise RuntimeError(answer["error"])
        result = answer["result"]
        device = result["hardware"]
        require(result["backend"] == "dxr_1_1_cpu_f64" and device["tier"] == "1.1", device)
        require(device["dispatches"] == int(bool(scene["triangles"])), device)
        if device["dispatches"] and settings["debug"]:
            require(device["validation_errors"] == 0, device)
        if overflow:
            require(not result["match"] and result["comparison"][0]["overflow"], result)
            report["overflow_rejected"] = True
            return result
        totals["rays"] += len(rays)
        totals["gpu_rays" if device["dispatches"] else "empty_scene_rays"] += len(rays)
        require(len(rays) == len(result["comparison"]) == len(result["raw"]), result)
        for row, reference, ray in zip(result["comparison"], result["reference_rays"], rays, strict=True):
            for field in ("raw_count", "supplemental_count", "missing_count", "duplicate_count"):
                totals[field] += row[field]
            if not (row["match"] and row["raw_blocked_match"] and row["raw_status"] == reference["status"]
                    and not row["unverified"]):
                failures.append({"query": len(report["queries"])-1, "ray_id": row["ray_id"]})
            # 本組所有幾何均位於 x 常數平面，對原始硬體距離做獨立解析查核。
            # 去除 2²⁰ m 位移後，以原測例的微米格還原設計座標。
            for check in row["raw_checks"]:
                x = scene["triangles"][check["triangle_index"]]["a"][0]
                dx = round(x - ray["origin"][0], 6)
                expected = dx * math.hypot(*ray["direction"]) / ray["direction"][0]
                lo, hi = check.get("raw_t_interval_m", (1, 0))
                if not lo <= expected <= hi:
                    failures.append({"query": len(report["queries"])-1, "ray_id": row["ray_id"],
                                     "expected_m": expected, "triangle_index": check["triangle_index"]})
                totals["analytic_checks"] += 1
        if not result["match"]:
            failures.append({"query": len(report["queries"])-1, "reason": "batch_mismatch"})
        # 失敗也先收集所有測例。解析值另外核對完整雙精度分支，避免把補查當成真值。
        return {**result, "rays": result["reference_rays"]} if not result["match"] else result

    report["failures"] = failures
    report["totals"] = totals
    replay_a02(invoke)
    require(totals["rays"] == 56 and totals["gpu_rays"] == 48, totals)
    report["baseline"] = dict(totals)
    extra_cases(invoke)
    invoke(dict(triangles=quad(1, "front", 0)+quad(1.5, "back", 2)),
           [dict(ray_id="overflow", origin=[0, .25, 0], direction=[1, 0, 0], t_max_m=2)], overflow=True)
    require(not failures and totals["analytic_checks"] == totals["raw_count"] > 0, failures)
    report["status"] = "pass"


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--exe", type=Path, default=Path(".runtime/m16/dxr/b3d-game.exe"))
    source.add_argument("--editor", type=Path, help="解壓後的 Windows editor 資料夾，改用隨附 CLI 執行")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--adapter-id", default="")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    if args.editor:
        args.editor = args.editor.resolve()
        args.exe = args.editor / ".runtime/game/build/b3d-game.exe"
    destination = args.out or Path(".runtime/m16")/("dxr-"+uuid.uuid4().hex+".json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    report = dict(platform=platform.platform(), status="failed", queries=[],
                  exe_sha256=hashlib.sha256(args.exe.read_bytes()).hexdigest())
    try:
        with tempfile.TemporaryDirectory(prefix="m16-dxr-") as root:
            run(args.exe.resolve(), root, dict(adapter_id=args.adapter_id, debug=args.debug), report, args.editor)
    finally:
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
        print(destination, report["status"], report.get("totals"))


if __name__ == "__main__":
    main()
