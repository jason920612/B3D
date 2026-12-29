"""M07 原生雙後端驗收。每案獨立資料目錄，保留封包、清單與原始讀回。"""

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import uuid

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
M7 = ROOT / ".runtime" / "m7"
PLANES = {"scene_linear": ("RGBA16F", 8), "color": ("RGBA8", 4), "depth_m": ("R32F", 4),
          "normal_world": ("RGBA16F", 8), "instance_id": ("R32_UINT", 4)}
CASES = ("A01", "A02", "A03", "A04", "A05")
BACKENDS = ("vulkan", "d3d12")


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Session:
    def __init__(self, args, out, backend, startup):
        self.out = out
        self.root = out / "workspace"
        self.root.mkdir(parents=True)
        self.exe = args.exe
        self.debug = not (args.no_debug or (backend == "d3d12" and args.no_d3d_debug))
        self.backend = backend
        self.startup = startup
        self.view = self.create("island", 0)

    def call(self, operation, parameters, *, error=None, **envelope):
        if not operation.startswith("game."):
            operation = "game." + operation
        views = parameters.get("views", [parameters["view"]] if "view" in parameters else [])
        request = {"protocol": "1.0", "request_id": "game_" + uuid.uuid4().hex,
                   "workspace": str(self.root), "branch": "main", "operation": operation,
                   "parameters": parameters, **envelope}
        if views:
            request.setdefault("targets", list(dict.fromkeys(v["world_id"] for v in views)))
        argv = [str(self.exe), "--root", str(self.root)]
        entry = {"argv": argv, "request": request, "start_ns": time.monotonic_ns(),
                 "expected_error": error, "create_no_window": True}
        try:
            raw = (json.dumps(request) + "\n").encode()
            if self.startup:
                from verify_m7_batch import launch
                entry["desktop"] = self.startup
                proc = launch(self.startup, argv, input=raw, timeout=600)
            else:
                proc = subprocess.run(argv, input=raw, capture_output=True,
                                      creationflags=subprocess.CREATE_NO_WINDOW, timeout=600)
            entry.update(exit=proc.returncode, stderr=proc.stderr.decode("utf-8", "replace"))
            try:
                reply = entry["reply"] = json.loads(proc.stdout)
            except ValueError:
                entry["invalid_stdout"] = proc.stdout.decode("utf-8", "replace")
                raise
        finally:
            entry["end_ns"] = time.monotonic_ns()
            with (self.out / "requests.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")
        require(reply["protocol"] == "1.0" and reply["request_id"] == request["request_id"],
                "回覆無法配對")
        require(reply["success"] is (proc.returncode == 0), "回覆與退出碼矛盾")
        require(reply["success"] is (error is None) and
                (error is None or reply["error"]["code"] == error),
                f"{operation} 預期 {error or '成功'}，得到 {str(reply)[:900]}")
        require("[Vulkan validation]" not in entry["stderr"], entry["stderr"])
        if operation == "game.render.capture" and not error:
            for item in reply["result"]["items"]:
                if item["status"] == "succeeded":
                    require(item["manifest"]["device"]["debug"] is parameters["debug"], "裝置驗證層設定不符")
                    if parameters["debug"]:
                        require(item["metrics"]["validation_errors"] == 0, item["metrics"])
        return reply["error"] if error else reply["result"]

    def create(self, world, instance):
        # instance 僅用來區分測試案例，正式識別碼由原生宿主分派。
        params = {"fixture": "counter", "seed": 17 + instance,
                  "step": {"numerator": 1, "denominator": 60}}
        item, = self.call("game.runtime.create", params, targets=[world])["items"]
        require(item["world_id"] == world and item["tick"] == 0, item)
        return {"world_id": world, "instance_id": item["instance_id"], "tick": 0,
                "snapshot_digest": item["digest"], "camera_id": "main"}

    def capture(self, camera, size, backend=None, debug=None):
        view = dict(self.view, camera_id=camera)
        params = {"views": [view], "width": size, "height": size,
                  "backend": backend or self.backend, "debug": self.debug if debug is None else debug,
                  "planes": list(PLANES)}
        result = self.call("game.render.capture", params)
        item, = result["items"]
        require(item["status"] == "succeeded", item)
        m = item["manifest"]
        require(m == json.loads((self.root / m["manifest_path"]).read_bytes()), "清單與回覆不符")
        require(m["width"] == m["height"] == size and m["snapshot_digest"] == view["snapshot_digest"],
                "視角尺寸或快照不符")
        require(m["backend"] == params["backend"] and m["scene_linear_scale"] == 1, "後端或倍率不符")
        for name, (fmt, bpp) in PLANES.items():
            desc = m["planes"][name]
            data = (self.root / desc["path"]).read_bytes()
            require(desc["format"] == fmt and desc["row_bytes"] == size * bpp
                    and desc["bytes"] == len(data) and hashlib.sha256(data).hexdigest() == desc["digest"]
                    and (name == "color" or len(data) == size * size * bpp), desc)
        return m


def pixel(session, m, x, y):
    def read(name, fmt):
        path = session.root / m["planes"][name]["path"]
        with path.open("rb") as stream:
            stream.seek((y * m["width"] + x) * struct.calcsize(fmt))
            return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))
    return {"xy": [x, y], "id": read("instance_id", "<I")[0], "depth_m": read("depth_m", "<f")[0],
            "normal": read("normal_world", "<4e"), "linear": read("scene_linear", "<4e")}


def check_geometry(session, m):
    """獨立以正交像素中心求交。鏡像方塊輪廓內外一像素由視窗逐點比對涵蓋。"""
    ids = memoryview((session.root / m["planes"]["instance_id"]["path"]).read_bytes()).cast("I")
    depth = memoryview((session.root / m["planes"]["depth_m"]["path"]).read_bytes()).cast("f")
    c, s = math.cos(.32), math.sin(.32)
    excluded = 0
    for i, actual in enumerate(ids):
        x, y = (i % 256 - 127.5) / 32, (127.5 - i // 256) / 32
        radius = max(abs(x * c + y * s), abs(y * c - x * s))
        if abs(radius - .75) <= 1 / 32:
            excluded += 1
            continue
        if radius < .75:
            expected, d = 2, 2.5
        elif max(abs(x), abs(y)) < 3:
            expected, d = 1, 4
        elif 3.25 < x < 3.75 and abs(y) < 1:
            expected, d = 3, 8
        else:
            expected, d = 0, 0
        require(actual == expected and abs(depth[i] - d) <= .001, (i, actual, expected, depth[i], d))
    return {"checked": len(ids) - excluded, "excluded_mirror_contour": excluded}


def quad(session, compare, d3d_debug):
    m = session.capture("quad", 256)
    samples = []
    with Image.open(session.root / m["planes"]["color"]["path"]) as img:
        require(img.size == (256, 256) and img.mode == "RGBA", "PNG 尺寸或通道不符")
        for x, y, expected, depth, rgb in [
            (80, 80, 1, 4, (255, 0, 0)), (176, 80, 1, 4, (0, 255, 0)),
            (80, 176, 1, 4, (0, 0, 255)), (176, 176, 1, 4, (255, 255, 0)),
            (128, 128, 2, None, None), (240, 128, 3, 8, None), (1, 1, 0, 0, (0, 0, 0))]:
            p = pixel(session, m, x, y)
            p["rgba"] = img.getpixel((x, y))
            require(p["id"] == expected and p["rgba"][3] == 255 * bool(expected), p)
            require((abs(p["depth_m"] - depth) <= 0.001 if depth is not None else 0 < p["depth_m"] < 4), p)
            if rgb is not None:
                require(all(abs(a - b) <= 2 for a, b in zip(p["rgba"], rgb)), p)
            samples.append(p)
        report = {"manifest": m["manifest_path"], "samples": samples, "geometry": check_geometry(session, m)}
        if compare:
            other = session.capture("quad", 256, "d3d12", d3d_debug)
            require(m["mapping"] == other["mapping"], "跨後端實例映射不同")
            ids = [(session.root / a["planes"]["instance_id"]["path"]).read_bytes() for a in (m, other)]
            with Image.open(session.root / other["planes"]["color"]["path"]) as second:
                diff = ImageChops.difference(img, second)
                diff.convert("RGB").save(session.out / "backend-difference.png")
                peak = [hi for _, hi in diff.getextrema()]
            report["comparison"] = {"manifest": other["manifest_path"], "excluded_pixels": 0,
                                    "max_rgba": peak, "same_ids": ids[0] == ids[1]}
            require(max(peak[:3]) <= 2 and peak[3] == 0 and ids[0] == ids[1], report["comparison"])
    save(session.out / "quad.json", report)
    return m, report


def rays(session):
    report = {}
    for camera, size, x, y, slopes in (("ray8", 8, 6, 5, (5/8, -3/8)),
                                        ("ray9", 9, 7, 4, (3/4, 0)), ("ortho", 8, 6, 5, (0, 0))):
        m = session.capture(camera, size)
        c = m["camera"]
        u, v = 2 * (x + .5) / size - 1, 1 - 2 * (y + .5) / size
        if camera == "ortho":
            require(c["projection"] == "orthographic" and c["height_m"] > 0, c)
            sx = sy = 0
        else:
            require(c["projection"] == "perspective", c)
            t = math.tan(c["fov_y_rad"] / 2)
            sx, sy = u * t, v * t
        require(math.dist((sx, sy), slopes) <= 1e-6, c)
        p = pixel(session, m, x, y)
        nx, ny, nz, w = p["normal"]
        require(p["id"] and w == 1 and abs(math.hypot(nx, ny, nz) - 1) < .001, p)
        angle = math.degrees(math.atan2(math.hypot(nx, ny), nz))
        expected = 4 * math.hypot(1, *slopes)
        distance = p["depth_m"] * math.hypot(1, sx, sy)
        report[camera] = dict(p, manifest=m["manifest_path"], slopes=[sx, sy],
                              expected_distance_m=expected, derived_distance_m=distance,
                              normal_error_deg=angle)
        require(abs(p["depth_m"] - 4) <= .001 and abs(distance - expected) <= .001
                and angle <= .1, report[camera])
    return report


def run_case(args, case, backend, out):
    context = nullcontext()
    if case == "A03":
        import verify_m7_batch
        if not args.interactive_batch:
            context = verify_m7_batch.headless()
    with context as desktop:
        session = Session(args, out, backend, desktop)
        probe = session.call("game.render.probe", {"backend": backend})
        require(probe["available"] and probe["backend"] == backend, probe)
        if case == "A01":
            manifest, report = quad(session, backend == "vulkan" and "d3d12" in args.backend,
                                    session.debug and not args.no_d3d_debug)
            if not args.offscreen:
                import verify_m7_window
                report["window"] = verify_m7_window.run(session, manifest)
        elif case == "A02":
            report = rays(session)
        elif case == "A03":
            report = verify_m7_batch.run(session)
            report["noninteractive_station"] = desktop is not None
        elif case == "A04":
            import verify_m7_shader
            report = verify_m7_shader.run(session)
        elif case == "A05":
            import verify_m7_loss
            report = verify_m7_loss.run(session)
        item, = session.call("game.runtime.inspect", {}, targets=[session.view["instance_id"]])["items"]
        require(item["digest"] == session.view["snapshot_digest"] and item["tick"] == 0,
                "唯讀操作改變原始世界")
        save(out / "result.json", report)
        return str(out / "result.json")


def graph_test(exe, out):
    test = exe.with_name("graph7_test.exe")
    proc = subprocess.run([str(test)], capture_output=True, text=True, timeout=60)
    save(out / "graph.json", {"argv": proc.args, "exit": proc.returncode,
                               "stdout": proc.stdout, "stderr": proc.stderr})
    require(proc.returncode == 0, "無效圖與控制代碼檢查未通過")
    return str(out / "graph.json")


def stage(exe, directory):
    """固定同一組原生產物，使各次呼叫不受並行增量建置影響。"""
    directory.mkdir()
    for path in [exe, *exe.parent.glob("*.dll"), exe.with_name("graph7_test.exe"),
                 exe.with_name("build-manifest.json")]:
        if path.is_file():
            shutil.copy2(path, directory / path.name)
    for name in ("D3D12", "shaders"):
        if (exe.parent / name).is_dir():
            shutil.copytree(exe.parent / name, directory / name)
    return directory / exe.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=M7 / "build" / "b3d-game.exe")
    parser.add_argument("--out", type=Path, help="新建證據目錄")
    parser.add_argument("--case", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--backend", choices=BACKENDS, nargs="+", default=BACKENDS)
    parser.add_argument("--no-debug", action="store_true", help="僅做功能檢查，未驗證偵錯層")
    parser.add_argument("--no-d3d-debug", action="store_true", help="僅 D3D12 停用偵錯層")
    parser.add_argument("--interactive-batch", action="store_true", help="A03 使用目前桌面")
    parser.add_argument("--offscreen", action="store_true", help="A01 僅檢查離屏結果")
    args = parser.parse_args()
    args.exe = args.exe.resolve(strict=True)
    if args.out:
        out = args.out.resolve()
        out.mkdir(parents=True)
    else:
        base = M7 / "verification"
        base.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(dir=base))
    print(out, flush=True)
    args.exe = stage(args.exe, out / "native")
    report = {"started_utc": datetime.now(timezone.utc).isoformat(), "os": platform.platform(),
              "machine": platform.machine(), "python": sys.version, "cwd": os.getcwd(),
              "command": [sys.executable, *sys.argv[:1]], "exe": str(args.exe),
              "sha256": hashlib.sha256(args.exe.read_bytes()).hexdigest(),
              "debug": {b: not (args.no_debug or (b == "d3d12" and args.no_d3d_debug))
                        for b in args.backend}, "offscreen_only": args.offscreen,
              "interactive_batch": args.interactive_batch,
              "vk_layer_path": os.getenv("VK_LAYER_PATH"), "checks": {}}
    report["command"] += ["--exe", str(args.exe), "--backend", *args.backend, "--case", *args.case]
    for option in ("no_debug", "no_d3d_debug", "interactive_batch", "offscreen"):
        if getattr(args, option):
            report["command"].append("--" + option.replace("_", "-"))

    def attempt(name, function, *params):
        print(name, flush=True)
        try:
            path = function(*params)
            record = {"passed": True, "result": path}
        except Exception:
            record = {"passed": False, "traceback": traceback.format_exc()}
            print(record["traceback"], file=sys.stderr, flush=True)
        report["checks"][name] = record
        save(out / "report.json", report)

    if {"A04", "A05"}.intersection(args.case):
        attempt("graph7", graph_test, args.exe, out)
    for case in dict.fromkeys(args.case):
        for backend in dict.fromkeys(args.backend):
            attempt(f"{case}-{backend}", run_case, args, case, backend, out / case / backend)
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    report["selected_checks_passed"] = all(c["passed"] for c in report["checks"].values())
    report["unchanged_binary"] = report["sha256"] == hashlib.sha256(args.exe.read_bytes()).hexdigest()
    save(out / "report.json", report)
    return int(not (report["selected_checks_passed"] and report["unchanged_binary"]))


if __name__ == "__main__":
    raise SystemExit(main())
