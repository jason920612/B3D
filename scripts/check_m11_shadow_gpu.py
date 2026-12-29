"""M11-A03. Verify D3D12 cascade readback and a moving occluder in the lit renderer."""
import argparse
from datetime import datetime, timezone
from time import monotonic
from hashlib import sha256
import json
from math import cos, sin, pi, hypot, isfinite
from pathlib import Path
from struct import iter_unpack
import subprocess
from uuid import uuid4


def require(ok, detail):
    if not ok:
        raise ValueError(str(detail))


def digest(data):
    return sha256(data).hexdigest()


class ClientFailure(RuntimeError):
    """Only fixed labels and process status may reach the console."""


def invoke_client(command, root, name, request, timeout=240):
    # The native CLI is a client of a detached host. These streams belong only
    # to the client. Save bytes before decoding, even on launch/timeout failures.
    folder = root / "diagnostics" / name
    folder.mkdir(parents=True, exist_ok=False)
    payload = (json.dumps(request) + "\n").encode("utf8")
    (folder / "stdin.json").write_bytes(payload)
    stdout, stderr = folder / "stdout.bin", folder / "stderr.bin"
    started = monotonic()
    report = dict(scope="native_client", stage=name, request_id=request["request_id"],
                  operation=request["operation"], timeout_seconds=timeout, pid=None, returncode=None,
                  started_utc=datetime.now(timezone.utc).isoformat(), status="launch_failed")
    reply = None
    try:
        with stdout.open("xb") as out, stderr.open("xb") as err:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err) as process:
                report["pid"] = process.pid
                try:
                    process.communicate(payload, timeout=timeout)
                    report["status"] = "completed"
                except subprocess.TimeoutExpired:
                    report["status"] = "timeout"
                    process.kill()
                    process.wait()
                report["returncode"] = process.returncode
    except OSError as exc:
        report["status"] = "launch_failed" if report["pid"] is None else "client_io_failed"
        report["os_error"] = dict(errno=exc.errno, winerror=getattr(exc, "winerror", None), detail=str(exc))
    report["elapsed_seconds"] = monotonic() - started
    if report["status"] == "completed":
        raw = stdout.read_bytes()
        try:
            reply = json.loads(raw.decode("utf8"))
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            report["status"] = "invalid_output" if raw else "empty_output"
            report["parse_error"] = str(exc)
        else:
            # Preserve the historical request/reply artifact for existing consumers.
            (root / (name + ".json")).write_text(json.dumps([request, reply], indent=2), encoding="utf8")
            if not isinstance(reply, dict) or reply.get("protocol") != request["protocol"]:
                report["status"] = "invalid_envelope"
            elif reply.get("request_id") != request["request_id"]:
                report["status"] = "request_mismatch"
            elif reply.get("success") is False:
                report["status"] = "host_rejected"
            elif reply.get("success") is not True or not isinstance(reply.get("result"), dict):
                report["status"] = "invalid_envelope"
            elif report["returncode"] != 0:
                report["status"] = "nonzero_exit"
            else:
                report["status"] = "ok"
    if report["status"] != "ok":
        try:
            report["client_sha256"] = digest(Path(command[0]).read_bytes())
        except OSError as exc:
            report["client_hash_error"] = str(exc)
        task = digest(request["request_id"].encode("utf8"))
        tasks = root / "lighting" / "tasks"
        try:
            report["lighting_observation"] = dict(task_digest=task,
                manifest_present=(tasks / task / "manifest.json").is_file(),
                staging_count=sum(1 for _ in tasks.glob(".tmp-*")))
        except OSError as exc:
            report["observation_error"] = str(exc)
    report["streams"] = {}
    for file in (folder / "stdin.json", stdout, stderr):
        if file.is_file():
            data = file.read_bytes()
            report["streams"][file.name] = dict(bytes=len(data), sha256=digest(data))
    (folder / "process.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    if report["status"] != "ok":
        raise ClientFailure(f"Shadow check failed ({name}, {report['status']}, exit={report['returncode']})")
    return reply["result"], request["request_id"]


def verify_sweep(grid):
    require(grid["passed"] and grid["directional_backend"] == "d3d12", grid)
    gpu = grid["gpu"]
    require(gpu["dispatches"] == 15 and not gpu["software"], gpu)
    require(not gpu["debug"] or gpu["validation_errors"] == 0, gpu)
    rows = grid["sweep"]
    require(len(rows) == 12, "sweep count")
    for i, row in enumerate(rows):
        split = (5, 9, 13)[i // 4]
        offset = (-.5, -.2, 0, .2)[i % 4]
        require(abs(row["depth_m"] - split - offset) < 1e-7, row)
        # All three transitions use 10% of a 4 m interval before overlap padding.
        fade = .4
        expected = 0 if offset > 0 else max(0, 1 + offset / fade)
        require(row["gpu"]["cascade"] == i // 4 + int(offset > 0), row)
        require(abs(row["gpu"]["blend"] - expected) < 1e-5, row)
        require(row["valid"] > 32768 and row["misclassified"] / row["valid"] <= .001, row)
        require(row["contact_gap_texels"] <= 2, row)
    samples = grid["invalidation"]
    require([(s["left"], s["right"]) for s in samples] == [(0, 1), (1, 0), (1, 1)], samples)
    for key in ("depth_sha256", "readback_sha256"):
        require(len({s["gpu"][key] for s in samples}) == 3, key)


def silhouette(side, y_offset, tick, shadow, control, reference):
    # A 1.5 x 1.5 x 1 m box at z=5 casts onto z=4 along (1.4,0,-1).
    # The orthogonal projection is a rotated rectangle extruded along x.
    # Its six support lines follow the three generator directions.
    angle = .32 + tick * pi / 1800
    c, s = cos(angle), sin(angle)
    span = hypot(1.4, 1)
    normals = [(c, s, .75 + .7 * abs(c)), (-s, c, .75 + .7 * abs(s)), (0, 1, .75 * (abs(s)+abs(c)))]
    pitch = shadow["pitch"]
    count = wrong = raw = stale = stale_count = dark = bright = 0
    raster = []
    for i, (a, b) in enumerate(zip(shadow["pixels"], control["pixels"])):
        if a[0] != shadow["receiver"]:
            raster.append(" ")
            continue
        require(a[0] == b[0], "control geometry changed")
        x = (i % side + .5) * 8 / side - 4 - 1.4
        y = 4 - (i // side + .5) * 8 / side - y_offset
        # Distance in the sun's projected plane, normalized by the actual pitch.
        edge = max((abs(nx*x + ny*y) - radius) / hypot(span*nx, ny) for nx, ny, radius in normals)
        blocked = a[1] < .5 * b[1]
        bad = blocked != (edge < 0)
        raw += int(bad)
        if abs(edge) <= 2 * pitch:
            raster.append("e" if bad else ".")
            continue
        count += 1
        wrong += int(bad)
        dark += int(blocked)
        bright += int(not blocked)
        raster.append("X" if bad else "#" if blocked else "-")
        if reference:
            old = reference["pixels"][i]
            if old[0] == a[0]:
                stale_count += 1
                stale += int((old[1] < .5 * b[1]) != (edge < 0))
    require(count and dark and bright and wrong / count <= .001, (count, wrong, raw, dark, bright))
    # An implementation returning the previous grid must fail at this new pose.
    if reference:
        require(stale_count and stale / stale_count > .001, (stale, stale_count))
    return dict(valid=count, wrong=wrong, raw_errors=raw, pitch_m=pitch, shadowed=dark,
                lit=bright, stale_valid=stale_count, stale_wrong=stale,
                error_map=["".join(raster[i:i+side]) for i in range(0, side*side, side)])


def run(exe, root, debug):
    root.mkdir(parents=True, exist_ok=False)

    def call(name, op, args, targets=()):
        request = dict(protocol="1.0", request_id="game_" + uuid4().hex, operation="game." + op, parameters=args)
        if targets:
            request["targets"] = targets
        return invoke_client([exe, "--root", root], root, name, request)

    calibration, _ = call("cascade", "lighting.validate", dict(fixtures=["shadow"], optics_backend="d3d12", debug=debug))
    grid = calibration["measurements"]["A03"]
    verify_sweep(grid)
    material = dict(base_color=[.6, .6, .6], roughness=.7, metallic=0)
    compiled, _ = call("material", "material.compile", dict(material_ids=["wall"], profiles=["G1"], materials={"wall": material}))
    initial, _ = call("initial", "runtime.create", dict(fixture="counter"), ["coast"])
    instance = initial["items"][0]["instance_id"]
    view = dict(instance_id=instance, world_id="coast", camera_id="quad", tick=0)
    side = 128
    sun = dict(id="sun", kind="directional", direction=[1.4, 0, -1], unit="lx", intensity=10, shadow_resolution=512)
    sky = dict(id="sky", kind="sky", unit="cd/m2", intensity=.02)
    initial_pose = {"b/mirror": [0, -1, 0]}
    moved_pose = {"b/mirror": [0, 1, 0]}
    options = dict(candidate=compiled["candidate"], bindings={"*": "wall"}, hard_shadows=True,
                   lights=[sun, sky], exposure_ev=0, offsets_m=initial_pose)
    size = dict(width=side, height=side)
    bake, bake_id = call("bake", "lighting.validate", dict(**size, fixtures=[], bake=True, lighting=options, view=view))
    baked = bake["bake"]["items"][0]
    require(baked["texels"] > 0, "empty bake")
    frames = {}

    def draw(label, **updates):
        settings = dict(options, **updates)
        result, _ = call(label, "render.capture", dict(**size, backend="d3d12", shading="lit", views=[view],
                planes=["scene_linear_f32", "instance_id"], debug=debug, lighting=settings), ["coast"])
        item = result["items"][0]
        require(result["metrics"]["backend"] == "d3d12_clustered" and item["cluster"]["dispatches"], label)
        require(item["cluster"]["adapter_id"] == grid["gpu"]["adapter_id"], "adapter drift")
        receiver = next(m["id"] for m in item["mapping"] if m["draw_key"] == "a/quad")
        def blob(plane):
            return (root / item["planes"][plane]["path"]).read_bytes()
        frame = blob("scene_linear_f32")
        colors = list(iter_unpack("<4f", frame))
        ids = list(iter_unpack("<I", blob("instance_id")))
        require(len(colors) == len(ids) == side*side and all(isfinite(v) for px in colors for v in px), label)
        shadow = item["shadow"]
        frames[label] = dict(status=item["bake_status"], tick=view["tick"], cache_key=shadow["cache_key"],
             dependency=item["dependency_digest"], state=item["snapshot_digest"], linear_sha256=digest(frame))
        pages = sorted(shadow["projections"],key=lambda p:p["split_m"])
        # Camera z=8, receiver z=4, near=1 far=8. Depth 4 is in the second cascade.
        pitch = 2*pages[1]["half_extent"]/512 if pages else 0
        if pages:
            require(pages[0]["split_m"] < 4 < pages[1]["split_m"] - pages[1]["overlap_m"], "unexpected cascade")
        return dict(receiver=receiver, pitch=pitch, pixels=[(id_[0], sum(rgb[:3])) for id_, rgb in zip(ids, colors)])

    no_shadow = [dict(sun, shadow=False), sky]
    a = draw("old_direct")
    a_control = draw("old_control", lights=no_shadow)
    draw("old_bake", bake_id=bake_id)
    require(frames["old_bake"]["status"] == "applied" and frames["old_bake"]["dependency"] == baked["dependency_digest"], frames)
    require(frames["old_direct"]["linear_sha256"] != frames["old_bake"]["linear_sha256"], "bake had no effect")
    draw("moved_same_tick", offsets_m=moved_pose, bake_id=bake_id)
    require(frames["moved_same_tick"]["status"] == "invalidated", "transform alone must invalidate")
    step, _ = call("step", "runtime.step", dict(expected_tick=0, ticks=1), [instance])
    require(step["items"][0]["tick"] == 1, step)
    view["tick"] = 1
    b = draw("moved_bake", offsets_m=moved_pose, bake_id=bake_id)
    draw("moved_direct", offsets_m=moved_pose)
    b_control = draw("moved_control", lights=no_shadow, offsets_m=moved_pose)
    require(frames["moved_bake"]["status"] == "invalidated", frames)
    require(frames["moved_bake"]["state"] != frames["old_bake"]["state"], "snapshot unchanged")
    require(frames["moved_bake"]["linear_sha256"] == frames["moved_direct"]["linear_sha256"], "stale indirect")
    require(len({frames[k]["cache_key"] for k in ("old_bake", "moved_same_tick", "moved_bake")}) == 3, "stale atlas")
    old = silhouette(side, -1, 0, a, a_control, None)
    moved = silhouette(side, 1, 1, b, b_control, a)
    report = dict(exe_sha256=digest(exe.read_bytes()), grid=grid, frames=frames, old=old, moved=moved)
    (root / "result.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    print("D3D12 visibility verified", grid["samples"], "valid cascade samples", moved["valid"], "moved pixels")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--root", type=Path, default=Path(".runtime/m11") / ("shadow-" + uuid4().hex))
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    try:
        run(args.exe.resolve(), args.root.resolve(), args.debug)
    except ClientFailure as exc:
        raise SystemExit(str(exc)) from None
