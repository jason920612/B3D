"""M16 動態蒙皮日光陰影。以實際 D3D12 顯示讀回核對兩世界的相鄰姿勢及解析投影。"""
import argparse
import json
import math
from pathlib import Path
import subprocess
import uuid

from PIL import Image

from m13_skin_render import CHANNELS, WORLDS, character, check, compare_png, digest, encode, rotation
from m16_player_shadow import package_identity


TICKS = (0, 1, 2)
RASTER, DXR = "graphics_d3d12", "graphics_d3d12_dxr"
LIGHT = (-.42, -.8, .55)
TRACKS = {
    "dock": ((-.50, -12), (-.23, 19), (.15, 43)),
    "ferry": ((.42, -25), (.19, 10), (-.32, 31)),
}
SHUTTER = ((-.14, -.6, .16), (.14, -.6, .16), (.14, -.6, .34), (-.14, -.6, .34))
RECEIVER = ((-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1))


def sail():
    """白板與紅色遮光片共用一個實例，同一份 BLAS 內有四個不同圖元。"""
    vertices = [
        dict(position=p, normal=[0, -1, 0], color=[1, 1, 1], joints=["base"], weights=[1.])
        for p in RECEIVER
    ] + [
        dict(position=p, normal=[0, -1, 0], color=[1, 0, 0],
             joints=["base", "arm"], weights=[.25, .75]) for p in SHUTTER
    ]
    skeleton = dict(bones=[dict(id="base"), dict(id="arm", parent="base")], vertices=vertices,
                    indices=[0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7],
                    sockets=[dict(id="pin", bone="arm", translation=[0, -.6, .25])])
    clips = []
    for world in WORLDS:
        frames = [dict(bones=dict(arm=dict(translation=[tx, 0, 0], rotation=rotation(1, angle))))
                  for tx, angle in TRACKS[world]]
        clips.append(dict(timebase=60, samples=frames))
    return dict(skeleton_ref=skeleton, binding_ref=dict(local_translation=True), graph_ref={}, clip_refs=clips)


def verify_projection(world, tick, pose, camera, plain, traced):
    # 沿 +Y 看向 XZ 平面。相機由綁定姿勢決定，不跟著動畫平移。
    check(camera["projection"] == "orthographic" and camera["height_m"] == 3
          and camera["right"] == [1, 0, 0] and camera["up"] == [0, 0, 1]
          and camera["forward"] == [0, 1, 0] and math.dist(camera["origin_m"], (0, -6.3, 0)) < 1e-6
          and math.dist(camera["light_direction"], [l/math.hypot(*LIGHT) for l in LIGHT]) < 1e-6,
          "unexpected camera or sun")
    # 只用已知的骨骼輸入做獨立解析預測。旋轉、縮放和移動均不讀 GPU 頂點。
    shift, angle = TRACKS[world][tick]
    a = .25 + .75 * math.cos(math.radians(angle))
    b = .75 * math.sin(math.radians(angle))
    shift *= .75
    expected = list(RECEIVER) + [(a*x + b*z + shift, y, a*z - b*x) for x, y, z in SHUTTER]
    cpu_error = max(math.dist(p, q) for p, q in zip(pose["vertices"], expected, strict=True))
    check(cpu_error < 1e-8, f"unexpected CPU deformation {world} {tick} {cpu_error}")
    # 太陽在負 Y，光線傳到承影面後向 +X、-Z 偏移。反解加權形變以分類像素。
    dx, dz = .6 * LIGHT[0] / LIGHT[1], .6 * LIGHT[2] / LIGHT[1]
    scale2 = a*a + b*b

    def edge(x, z):
        px, pz = (a*(x-shift) - b*z)/scale2, (b*(x-shift) + a*z)/scale2
        return max(abs(px)-.14, abs(pz-.25)-.09)

    def srgb(y):
        return round(255 * (1.055 * y**(1/2.4) - .055))

    direct = srgb(.1 + .9 * -LIGHT[1]/math.hypot(*LIGHT))
    ambient = srgb(.1)
    counts = dict(lit=0, shadow=0, shutter=0, edge=0)
    max_error = 0
    centroid_x, centroid_y = 0, 0
    raster_pixels, ray_pixels = plain.load(), traced.load()
    for j in range(86, 426):
        z = (255.5-j)*3/512
        for i in range(86, 426):
            x = (i-255.5)*3/512
            face, cast = edge(x, z), edge(x-dx, z-dz)
            # 排除遮光片和投影外緣各 0.1 mm 的綁定空間誤差帶。
            if min(abs(face), abs(cast)) < .0001:
                counts["edge"] += 1
                continue
            kind = "shutter" if face < 0 else "shadow" if cast < 0 else "lit"
            counts[kind] += 1
            reference = (direct, 0, 0, 255) if face < 0 else (direct, direct, direct, 255)
            shaded = (ambient, ambient, ambient, 255) if kind == "shadow" else reference
            if kind == "shadow":
                centroid_x += i
                centroid_y += j
            error = max(max(abs(u-v) for u, v in zip(raster_pixels[i, j], reference)),
                        max(abs(u-v) for u, v in zip(ray_pixels[i, j], shaded)))
            if error > 2:
                raise ValueError(f"{world} tick {tick} ({i},{j}) {kind} expected {reference}/{shaded}, "
                                 f"observed {raster_pixels[i,j]}/{ray_pixels[i,j]}")
            max_error = max(max_error, error)
    check(counts["shadow"] > 800 and counts["shutter"] > 800 and counts["lit"] > 100000,
          "insufficient projected coverage")
    return dict(**counts, max_channel_error=max_error, cpu_error_m=cpu_error, direct=direct, ambient=ambient,
                shadow_center_px=[centroid_x/counts["shadow"], centroid_y/counts["shadow"]])


def check_sun(sun, frames, triangles):
    check(sun["tier"] == "1.1" and sun["shader_model"] == "6.5" and sun["frames"] == frames
          and sun["vertex_source"] == "skin_gpu" and sun["blas_count"] == sun["rebuilt_blas"] == 1
          and sun["triangles"] == triangles and sun["casters"] == sun["instances"] == 1 and sun["bytes"] > 0,
          f"missing or stale skinned acceleration structure {sun}")


def inspect_graph(exe, out, spec, graphics, headless=False):
    out.mkdir()
    root = out / "workspace"
    root.mkdir()
    receipts, samples = [], {}
    paths = set()

    def call(op, params, targets=WORLDS, expect_error=None):
        request = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game.animation."+op,
                       targets=list(targets), parameters=params)
        prefix = out / f"{len(receipts):02}-{op}"
        raw = encode(request)
        prefix.with_suffix(".request.json").write_bytes(raw)
        result = subprocess.run([exe, "--root", root], input=raw, capture_output=True, timeout=120)
        prefix.with_suffix(".reply.json").write_bytes(result.stdout)
        if result.stderr:
            prefix.with_suffix(".stderr").write_bytes(result.stderr)
        receipts.append(dict(operation=op, targets=list(targets), exit=result.returncode,
                             request_sha256=digest(raw), reply_sha256=digest(result.stdout)))
        reply = json.loads(result.stdout)
        if expect_error:
            check(result.returncode != 0 and not reply["success"] and reply["error"]["code"] == expect_error,
                  f"{prefix} wanted {expect_error}")
            receipts[-1]["expected_error"] = expect_error
            return
        check(result.returncode == 0 and reply["success"], f"{prefix} {str(reply)[:700]}")
        items = reply["result"]["items"]
        check([row["target"] for row in items] == list(targets)
              and all(row["status"] != "failed" for row in items), str(prefix))
        return items

    graph = call("compile", spec, ["rig"])[0]["graph_digest"]
    for clip, world in enumerate(WORLDS):
        call("play", dict(tick=0, action="start", graph_digest=graph, entity_ids=["actor"],
                          inputs=dict(loop=False, clip_index=clip)), [world])
    count = len(spec["skeleton_ref"]["vertices"])
    triangles = len(spec["skeleton_ref"]["indices"]) // 3
    for tick in TICKS:
        params = dict(tick=tick, entity_ids=["actor"], channels=CHANNELS)
        if graphics:
            params.update(channels=CHANNELS+[RASTER, DXR], graphics_debug=True)
        for item in call("inspect", params):
            world = item["target"]
            key = f"{world}-{tick}"
            actor = item["actors"]["actor"]
            pose = actor["pose"]
            check(item["tick"] == tick and actor["graph_digest"] == graph and len(pose["vertices"]) == count, key)
            shot = samples[key] = dict(pose_sha256=digest(encode({k: pose[k] for k in CHANNELS})),
                                       sockets=pose["sockets"], playback=actor["playback_id"])
            if not graphics:
                continue
            frames = {}
            for channel in (RASTER, DXR):
                gpu = pose[channel]
                metrics = gpu["metrics"]
                check(gpu["hardware"] and gpu["backend"] == "d3d12" and metrics["presented"]
                      and metrics["debug"] and metrics["validation_errors"] == 0
                      and metrics["skin_vertices"] == gpu["vertex_count"] == count, key+" hardware")
                errors = [math.dist(p, q) for p, q in zip(pose["vertices"], gpu["vertices"], strict=True)]
                check(all(e <= .001 for e in errors)
                      and math.isclose(max(errors), gpu["max_error_m"], abs_tol=1e-12), key+" vertex mismatch")
                image = Path(gpu["image_path"])
                check(image.is_file() and image not in paths and digest(image.read_bytes()) == gpu["image_sha256"],
                      key+" missing or overwritten PNG")
                paths.add(image)
                with Image.open(image) as png:
                    check(png.size == (512, 512), key+" dimensions")
                    frames[channel] = png.convert("RGBA")
                rgba = digest(frames[channel].tobytes())
                shot[channel] = dict(path=str(image), png_sha256=gpu["image_sha256"], rgba_sha256=rgba,
                                     max_error_m=max(errors))
                if channel == RASTER:
                    check("sun_dxr" not in metrics["device"], key+" reference has DXR")
                    continue
                check(metrics["display_sha256"] == rgba, key+" GPU readback does not match PNG")
                sun = metrics["device"]["sun_dxr"]
                check_sun(sun, 2 if tick else 1, triangles)
                shot.update(sun=sun, mesh=metrics["skin_mesh_digest"])
                if tick:
                    previous = samples[f"{world}-{tick-1}"]
                    check_sun(metrics["previous_sun_dxr"], 1, triangles)
                    check(previous["playback"] == shot["playback"] and
                          metrics["previous_display_sha256"] == previous[DXR]["rgba_sha256"] != rgba,
                          key+" stale or mismatched adjacent display")
                    shot["previous_display_sha256"] = metrics["previous_display_sha256"]
                else:
                    check(not metrics.get("previous_sun_dxr") and not metrics.get("previous_display_sha256"),
                          key+" unexpected previous frame")
            check(pose[RASTER]["camera"] == pose[DXR]["camera"], key+" camera mismatch")
            difference = compare_png(Path(shot[RASTER]["path"]), Path(shot[DXR]["path"]))
            check(difference["beyond_two_levels"] > 100, key+" no material change from tracing")
            shot["difference"] = difference
            if count == 8:
                shot["projection"] = verify_projection(world, tick, pose, pose[DXR]["camera"],
                                                        frames[RASTER], frames[DXR])
    check(len({row["pose_sha256"] for row in samples.values()}) == len(samples), "repeated poses")
    if graphics:
        check(len({row["mesh"] for row in samples.values()}) == 1, "bind mesh changed")
        check(len({row[DXR]["rgba_sha256"] for row in samples.values()}) == len(samples), "repeated frames")
        # 相同網格及世界，重開新動作時不能繼承先前動作的姿勢。
        call("play", dict(tick=2, action="start", graph_digest=graph, entity_ids=["actor"],
                          inputs=dict(loop=False, clip_index=1)), ["dock"])
        restarted = call("inspect", dict(tick=2, entity_ids=["actor"], channels=[DXR],
                                          graphics_debug=True), ["dock"])[0]["actors"]["actor"]
        metrics = restarted["pose"][DXR]["metrics"]
        check_sun(metrics["device"]["sun_dxr"], 1, triangles)
        check(restarted["playback_id"] != samples["dock-2"]["playback"] and
              not metrics.get("previous_sun_dxr") and not metrics.get("previous_display_sha256") and
              metrics["display_sha256"] == samples["ferry-0"][DXR]["rgba_sha256"], "playback isolation")
    elif headless:
        call("inspect", dict(tick=2, entity_ids=["actor"], channels=[DXR]), ["dock"], "CAPABILITY_UNAVAILABLE")
    return dict(executable=str(exe), sha256=digest(exe.read_bytes()), graph_digest=graph, receipts=receipts,
                vertices=count, triangles=triangles, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", type=Path, help="另行建置的無視窗宿主，省略時使用同宿主的 CPU 通道")
    parser.add_argument("--graphics", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--index", type=Path, help="M20 本機預覽的 packages/index.json")
    parser.add_argument("--index-sha256", help="從獨立可信管道取得的索引摘要")
    args = parser.parse_args()
    if (args.index is None) != (args.index_sha256 is None):
        parser.error("--index and --index-sha256 must be provided together")
    exe = args.graphics.resolve()
    identity = package_identity(exe, args.index, args.index_sha256, "editor") if args.index else {}
    out = args.output.resolve()
    check(not identity or not out.is_relative_to(exe.parents[3]), "keep evidence outside the editor package")
    out.mkdir(parents=True)
    report = dict(case="M16-P02", passed=False, separate_headless=args.headless is not None, runs={}, **identity)
    for name, spec in (("sail", sail()), ("signalman", character())):
        print(name, flush=True)
        (out / (name+".json")).write_bytes(encode(spec))
        cpu = inspect_graph((args.headless or args.graphics).resolve(), out / (name+"-cpu"), spec, False,
                            headless=args.headless is not None)
        gpu = inspect_graph(args.graphics.resolve(), out / (name+"-graphics"), spec, True)
        check(cpu["graph_digest"] == gpu["graph_digest"], name+" graph mismatch")
        if args.headless:
            check(cpu["sha256"] != gpu["sha256"], "expected a distinct headless build")
        for key, sample in cpu["samples"].items():
            check(sample["pose_sha256"] == gpu["samples"][key]["pose_sha256"], key+" authority diverged")
        report["runs"][name] = dict(cpu=cpu, graphics=gpu)
    check(report["runs"]["sail"]["graphics"]["samples"]["dock-0"]["mesh"] !=
          report["runs"]["signalman"]["graphics"]["samples"]["dock-0"]["mesh"], "mesh key collision")
    if identity:
        check(identity == package_identity(exe, args.index, args.index_sha256, "editor"),
              "editor package changed during tests")
        report["package_unchanged"] = True
    report["passed"] = True
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(out / "report.json")


if __name__ == "__main__":
    main()
