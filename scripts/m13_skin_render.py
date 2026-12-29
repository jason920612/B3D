"""M13-A05. Compare two animated targets on the CPU and two real M7 swapchains."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import subprocess
import uuid

WORLDS = ("dock", "ferry")
TICKS = (0, 1, 4)
BACKENDS = ("d3d12", "vulkan")
CHANNELS = ["bones", "sockets", "vertices", "curves"]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def rotation(axis, degrees):
    t = math.radians(degrees) / 2
    q = [0., 0., 0., math.cos(t)]
    q[axis] = math.sin(t)
    return q


def character():
    """Articulated harbour signalman. All distances are metres in the bind pose."""
    vertices, indices = [], []
    navy, iron, white, sun = "193040", "486880", "FFF1D1", "FFB22D"
    red, screen, aqua = "E85034", "0F1A2C", "61FFFF"

    def badge(joint, rgb, x, y, z, w, h, depth=.045, bevel=.02, blink=False):
        # Counterclockwise chamfered front, bevel, side and rear rings.
        w, h = w / 2, h / 2
        cut = min(w, h) * .48
        b = min(bevel, w*.36, h*.36, depth*.65)
        colour = [(int(rgb[i:i+2], 16)/255)**2.2 for i in (0, 2, 4)]
        joints, weights = ([joint], [1.]) if isinstance(joint, str) else joint
        offset = len(vertices)
        for ring in range(3):
            u, v = w, h
            if ring == 0:
                u, v = w-b, h-b
            t = (0, b, depth)[ring]
            for dx, dz in ((-u+cut,-v), (u-cut,-v), (u,-v+cut), (u,v-cut),
                           (u-cut,v), (-u+cut,v), (-u,v-cut), (-u,-v+cut)):
                nx, ny, nz = ((0.,-1.,0.) if ring == 0 else
                              (dx/u, -.55 if ring == 1 else .55, dz/v))
                length = math.hypot(nx, ny, nz)
                vertex = dict(position=[x+dx, y+t, z+dz], joints=joints, weights=weights,
                              normal=[c/length for c in (nx, ny, nz)], color=colour)
                if blink:
                    vertex["morphs"] = {"blink": [0., 0., -dz * .85]}
                vertices.append(vertex)
        for j in range(1, 7):
            indices.extend([offset, offset+j, offset+j+1,
                            offset+16, offset+j+17, offset+j+16])
        for r in (offset, offset+8):
            for j in range(8):
                a, c = r+j, r+(j+1)%8
                indices.extend([a, a+8, c+8, a, c+8, c])

    for side in (-1, 1):
        x = .166 * side
        badge("base", navy, x, -.10, .32, .174, .36, .21)
        badge("base", white, x, -.13, .32, .20, .19, .25)
        badge("base", iron, x, -.18, .14, .28, .23, .32)
        badge("base", navy, x, -.19, .05, .30, .10, .34)
        badge("base", sun, x, -.20, .15, .15, .045)
    badge("chassis", navy, 0, -.11, .78, .55, .70, .22)
    badge("chassis", sun, 0, -.165, .83, .63, .51, .33, .042)
    badge("chassis", white, 0, -.185, .80, .55, .09)
    badge("chassis", red, 0, -.21, .80, .24, .24)
    badge("chassis", white, 0, -.22, .80, .13, .13)
    for x in (-.14, 0., .14):
        badge("chassis", navy, x, -.182, .64, .092, .035)
    badge("chassis", iron, 0, -.12, 1.15, .3, .15, .24)
    badge("head", white, 0, -.18, 1.47, .84, .55, .36, .05)
    badge("head", navy, 0, -.201, 1.47, .72, .37)
    badge("head", screen, 0, -.21, 1.47, .66, .30)
    for side in (-1, 1):
        badge("head", red, side*.432, -.072, 1.49, .09, .21, .17)
        badge("head", aqua, side*.157, -.23, 1.48, .08, .16, blink=True)
    badge("head", aqua, 0, -.23, 1.397, .085, .024)
    badge("head", sun, 0, -.165, 1.78, .75, .21, .33, .038)
    badge("head", red, 0, -.183, 1.79, .082, .19)
    badge("head", sun, 0, -.24, 1.70, .90, .071, .42)
    badge("head", navy, -.215, .04, 1.93, .029, .2)
    badge("head", red, -.215, .01, 2.04, .105, .105, .10)
    badge("chassis", iron, -.43, -.059, .8, .14, .46, .15)
    badge("chassis", white, -.415, -.101, .99, .22, .23, .22)
    badge("chassis", sun, -.43, -.13, .575, .20, .26, .22)
    badge("upper", white, .35, -.105, 1.01, .205, .21, .22)
    badge("upper", iron, .515, -.07, 1.01, .20, .125, .14)
    badge((["upper", "elbow"], [.45, .55]), navy, .65, -.103, 1.01, .18, .18, .22)
    badge("elbow", white, .809, -.072, 1.01, .22, .164, .16)
    badge("elbow", red, .864, -.08, 1.01, .064, .17, .17)
    badge("hand", sun, 1.012, -.105, 1.01, .20, .216, .21)
    badge("hand", red, 1.02, -.118, 1.01, .10, .10)
    for j in (-1, 0, 1):
        badge("hand", sun, 1.134, -.069, 1.01+j*.068, .115-abs(j)*.035, .058, .14)

    bones = [dict(id="base"),
             dict(id="chassis", parent="base", translation=[0, 0, .52]),
             dict(id="head", parent="chassis", translation=[0, 0, .68]),
             dict(id="upper", parent="chassis", translation=[.35, 0, .49]),
             dict(id="elbow", parent="upper", translation=[.3, 0, 0]),
             dict(id="hand", parent="elbow", translation=[.27, 0, 0])]
    skeleton = dict(bones=bones, vertices=vertices, indices=indices,
                    sockets=[dict(id="grip", bone="hand", translation=[.1, -.118, 0])])

    def sample(shoulder, elbow, wrist, yaw, rise, blink):
        return dict(bones=dict(chassis=dict(translation=[0, 0, rise]),
                               head=dict(rotation=rotation(2, yaw)),
                               upper=dict(rotation=rotation(1, -shoulder)),
                               elbow=dict(rotation=rotation(1, -elbow)),
                               hand=dict(rotation=rotation(1, -wrist))), curves=dict(blink=blink))

    wave = [sample(-50, 20, 5, -12, 0., 0.), sample(6, 55, 7, 0, .035, 1.),
            sample(15, 70, 29, 18, .06, .0)]
    point = [sample(-16, 5, 3, 8, .01, .3), sample(12, -5, 5, 15, .03, .0),
             sample(-40, 14, -15, -17, -.024, .65)]
    return dict(skeleton_ref=skeleton, binding_ref=dict(required=["head", "hand"], local_translation=True),
                graph_ref={}, clip_refs=[dict(timebase=30, samples=frames) for frames in (wave, point)],
                face_ref=dict(channels={"blink": dict(min=0., max=1.)}))


def compare_png(a, b):
    from PIL import Image, ImageChops
    with Image.open(a) as left, Image.open(b) as right:
        check(left.size == right.size, "different swapchain sizes")
        delta = ImageChops.difference(left.convert("RGB"), right.convert("RGB"))
        red, green, blue = delta.split()
        hist = ImageChops.lighter(red, ImageChops.lighter(green, blue)).histogram()
        return dict(changed=sum(hist[1:]), beyond_two_levels=sum(hist[3:]), pixels=sum(hist),
                    max_channel_error=max(i for i, count in enumerate(hist) if count))


def capture(path):
    from PIL import Image
    with Image.open(path) as frame:
        frame = frame.convert("RGB")
        colours = Counter(frame.get_flattened_data() if hasattr(frame, "get_flattened_data") else frame.getdata())
        area = frame.width * frame.height
        drawn = area - colours.most_common(1)[0][1]
        check(len(colours) >= 8 and drawn > area*.02, f"empty or flat frame {path}")
        return dict(path=str(path), png_sha256=digest(path.read_bytes()), size=list(frame.size),
                    rgb_sha256=digest(frame.tobytes()), colours=len(colours), foreground=drawn)


def run(exe, output, graphics, spec):
    output.mkdir()
    workspace = output / "workspace"
    workspace.mkdir()
    receipts = []

    def call(op, parameters, targets=WORLDS, expect_error=None):
        request = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game.animation."+op,
                       targets=list(targets), parameters=parameters)
        result = subprocess.run([exe, "--root", workspace], input=encode(request), capture_output=True, timeout=100)
        prefix = output / f"{len(receipts):02}-{op}"
        prefix.with_suffix(".request.json").write_bytes(encode(request))
        prefix.with_suffix(".reply.json").write_bytes(result.stdout)
        if result.stderr:
            prefix.with_suffix(".stderr").write_bytes(result.stderr)
        receipts.append(dict(operation=op, targets=list(targets), exit=result.returncode,
                             request_sha256=digest(encode(request)), reply_sha256=digest(result.stdout)))
        reply = json.loads(result.stdout)
        if expect_error:
            check(not reply["success"] and reply["error"]["code"] == expect_error, str(reply)[:900])
            return reply["error"]
        check(result.returncode == 0 and reply["success"], str(reply)[:900])
        items = reply["result"]["items"]
        check([i["target"] for i in items] == list(targets), "missing or reordered target")
        for row in items:
            check(row["status"] != "failed", str(row)[:900])
        return items

    built = call("compile", spec, ["rig"])[0]
    graph = built["graph_digest"]
    skeleton = built["compiled"]["skeleton"]
    check(skeleton["inverse_binds"]["hand"][3] < -.9, "missing inverse bind")
    count = len(skeleton["vertices"])
    for clip, world in enumerate(WORLDS):
        call("play", dict(tick=0, action="start", graph_digest=graph,
                          entity_ids=["signalman"], inputs=dict(loop=False, clip_index=clip)), [world])
    result = dict(executable=str(exe), sha256=digest(exe.read_bytes()), graph_digest=graph,
                  vertices=count, triangles=len(skeleton["indices"])//3, samples={}, receipts=receipts)
    shots = {}
    for tick in TICKS:
        channels = CHANNELS + (["graphics_"+backend for backend in BACKENDS] if graphics else [])
        params = dict(tick=tick, entity_ids=["signalman"], channels=channels)
        if graphics:
            params["graphics_debug"] = True
        items = call("inspect", params)
        for item in items:
            actor = item["actors"]["signalman"]
            check(item["tick"] == tick and actor["graph_digest"] == graph, "wrong time or graph")
            pose = actor["pose"]
            key = f"{item['target']}-{tick}"
            authority = {k: pose[k] for k in CHANNELS}
            check(len(pose["vertices"]) == count, "missing CPU vertices")
            shot = dict(pose_sha256=digest(encode(authority)), grip=pose["sockets"]["grip"],
                        blink=pose["curves"]["blink"])
            result["samples"][key] = shot
            if not graphics:
                continue
            for backend in BACKENDS:
                gpu = pose["graphics_"+backend]
                metrics = gpu["metrics"]
                device = metrics["device"]
                check(gpu["hardware"] and gpu["backend"] == device["backend"] == backend and
                      device["name"] and device["adapter_id"], "hardware path required")
                check(device["debug"] is True and metrics["debug"] is True and metrics["validation_errors"] == 0,
                      "validation failed or unavailable")
                check(metrics["presented"] and metrics["skin_vertices"] == gpu["vertex_count"] ==
                      len(gpu["vertices"]) == count, "skin pass was not drawn")
                errors = [math.dist(cpu, vertex) for cpu, vertex in zip(pose["vertices"], gpu["vertices"])]
                check(all(error <= .001 for error in errors) and
                      math.isclose(max(errors), gpu["max_error_m"], abs_tol=1e-12), "GPU vertex error")
                path = Path(gpu["image_path"])
                check(path.is_file() and path.is_relative_to(workspace) and path not in shots.values(),
                      "missing or overwritten image")
                shots[key, backend] = path
                shot[backend] = dict(**capture(path), max_error_m=max(errors), worst_vertex=errors.index(max(errors)),
                                     device=device["name"], adapter_id=device["adapter_id"], debug=device["debug"],
                                     shader_digest=metrics["shader_digest"], validation_errors=metrics["validation_errors"])
                check(shot[backend]["png_sha256"] == gpu["image_sha256"], "PNG changed after capture")
                if tick:
                    change = compare_png(shots[f"{item['target']}-0", backend], path)
                    check(change["beyond_two_levels"] > .002*change["pixels"], "animated silhouette did not change")
                    shot[backend]["change_from_first_view"] = change
            difference = compare_png(*(shots[key, b] for b in BACKENDS))
            check(difference["beyond_two_levels"] <= .002*difference["pixels"], "different backend images")
            shot["cross_backend"] = difference
    check(len({encode(s["grip"]) for s in result["samples"].values()}) == len(WORLDS)*len(TICKS),
          "socket did not follow the two clips")
    if not graphics:
        result["graphics_unavailable"] = call("inspect", dict(tick=TICKS[-1], entity_ids=["signalman"],
            channels=["graphics_d3d12"]), [WORLDS[0]], "CAPABILITY_UNAVAILABLE")
        result["invalid_indices"] = {}
        for problem, bad in (("incomplete", [0, 1]), ("out_of_range", [0, 1, count])):
            changed = dict(spec, skeleton_ref=dict(spec["skeleton_ref"], indices=bad))
            result["invalid_indices"][problem] = call("compile", changed, ["rig"], "INVALID_ARGUMENT")
    broken = dict(spec, skeleton_ref={"bones": spec["skeleton_ref"]["bones"][:-1]})
    missing = call("compile", broken, ["rig"], "INVALID_ARGUMENT")
    check(missing["details"]["missing_bone"] == "hand", "unexpected rejection")
    other_graph = call("compile", dict(broken, binding_ref={}), ["rig"])[0]["graph_digest"]
    rejected = call("play", dict(tick=TICKS[-1], action="start", entity_ids=["signalman"],
                                 graph_digest=other_graph), [WORLDS[0]], "REVISION_CONFLICT")
    kept = call("inspect", dict(tick=TICKS[-1], entity_ids=["signalman"], channels=CHANNELS))
    for item in kept:
        actor = item["actors"]["signalman"]
        old = result["samples"][f"{item['target']}-{TICKS[-1]}"]
        check(actor["graph_digest"] == graph and digest(encode(actor["pose"])) == old["pose_sha256"],
              "graph or pose changed on rejection")
    result.update(missing=missing, wrong_graph=other_graph, rejected=rejected, retained=graph)
    return result


def compare_authority(reference, folder, actual, new_folder):
    # Cross-toolchain floating-point calculations may differ by a few ulps. Compare
    # physical distances explicitly and report exact hash matches separately.
    def samples(summary, root):
        result = {}
        for i, receipt in enumerate(summary["receipts"]):
            if receipt["operation"] != "inspect" or receipt["exit"] != 0:
                continue
            data = (root / f"{i:02}-inspect.reply.json").read_bytes()
            check(digest(data) == receipt["reply_sha256"], "CPU capture changed")
            for item in json.loads(data)["result"]["items"]:
                key = f"{item['target']}-{item['tick']}"
                pose = item["actors"]["signalman"]["pose"]
                check(digest(encode(pose)) == summary["samples"][key]["pose_sha256"], "bad CPU digest")
                result[key] = pose
        check(set(result) == {f"{w}-{t}" for w in WORLDS for t in TICKS}, "incomplete CPU replay")
        return result
    a, b = samples(reference, folder), samples(actual, new_folder)
    check(reference["receipts"][0]["operation"] == actual["receipts"][0]["operation"] == "compile",
          "missing compiled character")
    for root, report in ((folder, reference), (new_folder, actual)):
        request = (root/"00-compile.request.json").read_bytes()
        check(digest(request) == report["receipts"][0]["request_sha256"], "compile request changed")
        check(json.loads(request)["parameters"] == json.loads((folder.parent/"character.json").read_bytes()),
              "different input character")
    check(reference["vertices"] == actual["vertices"], "vertex count mismatch")
    sockets = max(math.dist(a[k]["sockets"]["grip"], b[k]["sockets"]["grip"]) for k in a)
    delta = max(math.dist(x, y) for k in a for x, y in zip(a[k]["vertices"], b[k]["vertices"], strict=True))
    check(sockets <= 1e-6 and delta <= .001, "cross-toolchain drift")
    return dict(reference_sha256=reference["sha256"], graph_identical=reference["graph_digest"]==actual["graph_digest"],
                matching_poses=sum(a[k] == b[k] for k in a), socket_error_m=sockets, vertex_error_m=delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headless", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--graphics", type=Path)
    mode.add_argument("--cpu-only", action="store_true")
    parser.add_argument("--reference", type=Path,
                        help="CPU-only run using and checking an earlier full run's character and poses")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    if args.reference and not args.cpu_only:
        parser.error("--reference requires --cpu-only")
    spec = json.loads((args.reference/"character.json").read_bytes()) if args.reference else character()
    (out/"character.json").write_bytes(encode(spec))
    cpu = run(args.headless.resolve(), out/"cpu", False, spec)
    if args.cpu_only:
        report = dict(case="M13-A05 CPU", passed=True, cpu=cpu)
        if args.reference:
            ref = json.loads((args.reference/"report.json").read_bytes())
            check(ref["passed"] and ref["case"] == "M13-A05", "expected a successful graphics comparison")
            report["comparison"] = compare_authority(ref["cpu"], args.reference/"cpu", cpu, out/"cpu")
        (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
        print(out/"report.json", "CPU only")
        return
    gpu = run(args.graphics.resolve(), out/"graphics", True, spec)
    check(cpu["sha256"] != gpu["sha256"] and cpu["graph_digest"] == gpu["graph_digest"],
          "expected distinct builds of the same graph")
    for key, sample in cpu["samples"].items():
        check(sample["pose_sha256"] == gpu["samples"][key]["pose_sha256"] and
              sample["grip"] == gpu["samples"][key]["grip"], "authority or socket drift")
    maximum = max(row[backend]["max_error_m"] for row in gpu["samples"].values() for backend in BACKENDS)
    report = dict(case="M13-A05", passed=True, max_error_m=maximum, cpu=cpu, graphics=gpu)
    (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(out/"report.json", maximum)


if __name__ == "__main__":
    main()
