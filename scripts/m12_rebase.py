"""Exercise M12 per-view grid changes through the native M16 temporal renderer."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import uuid


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def route(base, offsets):
    return dict(cell_width_m=256, source_cell=[str(base), "0", "0"],
                origin_cells=[[str(base + x), "0", "0"] for x in offsets])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/m12"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    root = Path(tempfile.mkdtemp(dir=args.out, prefix="rebase-")).resolve()
    print(root, flush=True)
    log = root / "calls.jsonl"

    def call(op, params, targets=(), failure=False):
        request = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation="game." + op, parameters=params)
        if targets:
            request["targets"] = targets
        run = subprocess.run([args.exe, "--root", root], input=(json.dumps(request) + "\n").encode(),
                             capture_output=True, check=False)
        reply = json.loads(run.stdout)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(request=request, reply=reply)) + "\n")
        require(reply["success"] != failure, reply)
        if failure:
            require(reply["error"]["code"] == "INVALID_ARGUMENT", reply)
            return
        return reply["result"]

    def images(params):
        items = call("render.stream", params)["items"]
        require(len(items) == len(params.get("views", [None])), "missing view")
        result = []
        for item in items:
            require(item["status"] == "completed" and item["backend"] == "cpu_bvh", item)
            frames = []
            for frame in item["frames"]:
                data = json.loads(Path(frame["artifact"]).read_bytes())
                require(data["status"] == "ok", "incomplete frame")
                if "render_origin" in frame:
                    require(frame["render_origin"] == data["metadata"]["render_origin"]
                            and frame["history_reset"] == data["history_reset"], "frame summary")
                frames.append(data)
            require(len(frames) == len(params["camera_path"]), "missing frame")
            result.append(frames)
        return result

    worlds = ["coast", "city"]
    created = call("runtime.create", {"fixture": "counter", "seed": 7}, worlds)["items"]
    views = [dict(world_id=w, instance_id=item["instance_id"], tick=0, camera_id="main")
             for w, item in zip(worlds, created)]
    ids = [v["instance_id"] for v in views]
    before = call("runtime.inspect", {"include": ["state", "events"]}, ids)["items"]
    x = [-.25, -.125, .125, .25, .125, -.125, -.25, -.125]
    path = [dict(position=[a, -24, 16.8], target=[a, 0, 2.8]) for a in x]
    options = dict(width=32, height=24, camera_path=path, seed=7,
                   temporal=dict(jitter=False, gi=False, reflection_rays=0))
    offsets = [[-1, -1, 0, 0, 0, -1, -1, -1], [0, 0, 0, 0, 1, 1, 1, 1]]
    # Independently render each unshifted camera with the same history age
    # as the corresponding rebased view. A first-frame control would have
    # different sampling seeds, and an uninterrupted control different weights.
    controls = []
    for view, seq in zip(views, offsets):
        cuts = [dict(step, cut=i > 0 and seq[i] != seq[i-1]) for i, step in enumerate(path)]
        controls.append(images(dict(options, views=[view], camera_path=cuts))[0])
    report = dict(exe_sha256=sha(args.exe), backend="cpu_bvh", width=32, height=24,
                  camera_x_m=x, runs=[], max_rgb_delta=0., max_depth_delta_m=0.)

    for base in (0, -3906250, 3906250):
        plans = [route(base, seq) for seq in offsets]
        pair = images(dict(options, views=[dict(v, rebase=p) for v, p in zip(views, plans)]))
        for eye, frames in enumerate(pair):
            seq = offsets[eye]
            run = dict(world=worlds[eye], rebase=plans[eye], frames=[])
            report["runs"].append(run)
            for i, data in enumerate(frames):
                change = i > 0 and seq[i] != seq[i-1]
                expected = "initial" if i == 0 else "origin_changed" if change else ""
                require(data["history_reset"] == expected, (i, data["history_reset"]))
                metadata = data["metadata"]
                origin = metadata["render_origin"]
                require(origin["origin_cell"] == plans[eye]["origin_cells"][i]
                        and origin["shift_m"] == [-seq[i]*256, 0, 0], origin)
                require(metadata["render_camera"]["position"] == [x[i] - seq[i]*256, -24, 16.8]
                        and metadata["camera"]["position"] == path[i]["position"], "camera placement")
                control = controls[eye][i]
                require(metadata["source"] == control["metadata"]["source"], "changed source")
                require(data["entity_id"] == control["entity_id"] and max(data["depth"]) > 0, "visibility")
                depth = max(abs(a-b) for a, b in zip(data["depth"], control["depth"]))
                rgb = max(abs(a-b) for p, q in zip(data["rgb"], control["rgb"]) for a, b in zip(p, q))
                report["max_depth_delta_m"] = max(report["max_depth_delta_m"], depth)
                report["max_rgb_delta"] = max(report["max_rgb_delta"], rgb)
                require(depth <= .001 and rgb < 1e-6, (eye, i, depth, rgb))
                if eye == 0 and i == 1:
                    require(data["primitive_id"][460] == 2041 and min(data["rgb"][460]) > 0,
                            "coplanar lawn shadow regression")
                    run["lawn_pixel"] = dict(x=12, y=14, primitive=2041,
                                             rgb=data["rgb"][460], control=control["rgb"][460])
                if expected:
                    require(not data["reused_pixels"] and not any(data["motion_valid"])
                            and not any(data["history_weight"]), "stale history")
                else:
                    require(data["reused_pixels"] > 0 and max(data["history_weight"]) > 0, "history lost")
                if not seq[i] and not any(seq[:i]):
                    for key in ("rgb", "depth", "motion_valid", "history_weight"):
                        require(data[key] == control[key], "other view affected")
                run["frames"].append(dict(reset=expected, reused=data["reused_pixels"],
                                          valid_motion=sum(data["motion_valid"])))
    bad = route(0, [0] * len(path))
    bad["origin_cells"][-1][0] = "9223372036854775808"
    invalid = call("render.stream", dict(options, views=[dict(views[0], rebase=bad), views[1]]))["items"]
    require(invalid[0]["error"]["code"] == "INVALID_ARGUMENT" and invalid[1]["status"] == "completed",
            "invalid grid isolation")
    call("render.stream", dict(options, views=views[:1], rebase=route(0, offsets[0])), failure=True)
    call("render.stream", dict(options, views=[dict(views[0], rebase=route(0, [0]))]), failure=True)
    scene = dict(camera=dict(position=[0, 0, 2], target=[0, 0, -1], up=[0, 1, 0]),
                 triangles=[dict(a=[-8, -8, -1], b=[8, -8, -1], c=[0, 8, -1],
                                 entity_id="wall", primitive_id=1, material=dict(base_color=[.5]*3))],
                 lights=[dict(kind="point", intensity=10)])
    static = dict(scene=scene, width=8, height=6, seed=7, camera_path=[{}, {}],
                  temporal=dict(jitter=False, probe_rays=4, max_probes=16, reflection_rays=0))
    original = images(dict(static, camera_path=[{}, {"cut": True}]))[0][1]
    test = images(dict(static, rebase=dict(cell_width_m=256, source_cell=["-9223372036854775808", "0", "0"],
                                           origin_cells=[["-9223372036854775808", "0", "0"],
                                                         ["-9223372036854775807", "-1", "1"]])))[0][1]
    require(test["history_reset"] == "origin_changed" and test["probe_count"] > 0
            and max(max(c) for c in original["rgb"]) > 0, "point light or probe setup")
    light_delta = max(abs(a-b) for p, q in zip(test["rgb"], original["rgb"]) for a, b in zip(p, q))
    require(light_delta < 1e-6, "default point light origin")
    for a, b in zip(test["grids"], original["grids"]):
        require([v-w for v, w in zip(a["origin"], b["origin"])] == [-256, 256, -256], "probe movement")
    report["inline_point_light_delta"] = light_delta
    report["inline_probe_count"] = test["probe_count"]
    d = 2. ** -49
    wall = dict(a=[-1, -1, 0], b=[1, -1, 0], c=[0, 1, 0], entity_id="wall", primitive_id=1,
                material=dict(base_color=[.5]*3))
    blocker = dict(wall, a=[d/2, -1, d], b=[1, 0, d], c=[d/2, 1, d], primitive_id=2)
    light = dict(kind="directional", direction=[-1, 0, -1], intensity=10)
    near = []
    for triangles in ([wall], [wall, blocker]):
        case = dict(camera=scene["camera"], triangles=triangles, lights=[light])
        result = images(dict(options, width=1, height=1, scene=case, camera_path=[{}]))[0][0]
        require(result["primitive_id"] == [1], "blocker crossed primary ray")
        near.append(result["rgb"][0])
    require(min(near[0]) > 0 and max(near[1]) == 0, "nearby blocker ignored")
    report["near_blocker"] = dict(height_m=d, unblocked=near[0], blocked=near[1])
    after = call("runtime.inspect", {"include": ["state", "events"]}, ids)["items"]
    # Inspect uses a fresh worker lease on every call.
    for items in (before, after):
        require(len(items) == len(views), "missing snapshot")
        for state in items:
            state.pop("lease_id", None)
            state.pop("worker_pid", None)
    require(before == after, "authoritative state changed")
    report.update(snapshot_and_events_unchanged=True, invalid_origin_isolated=True,
                  rejected=["out_of_range", "global_view_rebase", "length_mismatch"])
    (root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("passed", report["max_rgb_delta"], report["max_depth_delta_m"])


if __name__ == "__main__":
    main()
