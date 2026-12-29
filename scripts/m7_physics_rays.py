"""M07-A02。將同一網格送入 GPU 和物理查詢，逐像素比對兩種投影。"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
CASES = {"ray8": (8, 6, 5, 5/8, -3/8), "ray9": (9, 7, 4, 3/4, 0), "ortho": (8, 6, 5, 0, 0)}
WORLD = "raycheck"


def check(condition, detail):
    if not condition:
        raise AssertionError(detail)


def save(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def geometry(root):
    def block(folder, obj):
        data = json.dumps(obj, sort_keys=True).encode()
        key = sha256(data).hexdigest()
        (root / "assets" / folder / key).write_bytes(data)
        return key

    def node(z, name=None, **kw):
        return dict(matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z, 0, 0, 0, 1],
                    mesh=name, parent=None, materials=["card"] if name else [], **kw)

    def plane(x0, x1, y0, y1, z):
        return dict(positions=[[x0, y1, z], [x1, y1, z], [x0, y0, z], [x1, y0, z]],
                    indices=[0, 2, 1, 1, 2, 3])

    for folder in ("blocks", "manifests"):
        (root / "assets" / folder).mkdir(parents=True)
    meshes = dict(plane=plane(-6, 6, -6, 6, 4), screen=plane(.5625, 3.4375, .5625, 1.9375, 6))
    nodes = {name: node(0, name) for name in meshes}
    for name, fov in (("ray8", math.pi/2), ("ray9", 2*math.atan(9/8))):
        nodes[name] = node(8, camera=dict(type="perspective", perspective=dict(yfov=fov, znear=1, zfar=8)))
    nodes["ortho"] = node(8, camera=dict(type="orthographic", orthographic=dict(ymag=4, znear=1, zfar=8)))
    assets = dict(nodes=nodes, meshes=meshes, materials=dict(card=dict(base_color=[1, 1, 1, 1])),
                  textures={}, proxies={})
    blocks = {kind: {key: block("blocks", dict(kind=kind, value=v)) for key, v in group.items()}
              for kind, group in assets.items()}
    version = block("manifests", dict(format="b3d.assets/1", platform="windows-x64", world_id=WORLD,
                                      requires=["static.triangles/1"], blocks=blocks, sources=[]))
    bodies = []
    for name, key in blocks["meshes"].items():
        data = (root / "assets/blocks" / key).read_bytes()
        check(sha256(data).hexdigest() == key, name)
        mesh = json.loads(data)["value"]
        points = [mesh["positions"][i] for i in mesh["indices"]]
        triangles = [points[i:i+3] for i in range(0, len(points), 3)]
        bodies.append(dict(entity_id=name, shape=dict(kind="static_mesh", triangles=triangles)))
    return version, bodies


def ray(c, n, x, y):
    u, v = 2*(x+.5)/n - 1, 1 - 2*(y+.5)/n
    perspective = c["projection"] == "perspective"
    scale = math.tan(c["fov_y_rad"]/2) if perspective else c["height_m"]/2
    shift = [(u*c["aspect"]*r + v*a)*scale for r, a in zip(c["right"], c["up"])]
    origin = [o + (0 if perspective else d) for o, d in zip(c["origin_m"], shift)]
    direction = [f + (d if perspective else 0) for f, d in zip(c["forward"], shift)]
    factor = math.hypot(*direction)
    return dict(query_id=f"x{x}y{y}", kind="ray", mode="closest", direction=direction,
                origin_m=origin, t_min_m=c["near_m"]*factor, t_max_m=c["far_m"]*factor)


def compare(call, root, view, camera, backend, version, revision):
    n, px, py, sx, sy = CASES[camera]
    m = call("render.capture", backend=backend, views=[dict(view, camera_id=camera)], width=n, height=n,
             planes=["depth_m", "normal_world", "instance_id"], manifest_digest=version)["manifest"]
    check(m["snapshot_digest"] == view["snapshot_digest"] and m["tick"] == 0 and not m["degraded"]
          and m["device"]["software_adapter" if backend == "vulkan" else "software"] is False
          and all(v["asset_version"] == version for v in m["mapping"]),
          "capture differs from requested scene")
    c = m["camera"]
    check(m["backend"] == backend and m["width"] == m["height"] == n, m)
    check(c["projection"] == ("orthographic" if camera == "ortho" else "perspective")
          and c["origin_m"] == [0, 0, 8] and c["forward"] == [0, 0, -1]
          and c["right"] == [1, 0, 0] and c["up"] == [0, 1, 0] and c["aspect"] == 1, c)
    mapping = {v["id"]: v["entity_id"] for v in m["mapping"]}
    check(set(mapping.values()) == {"screen", "plane"}, mapping)
    planes = {}
    for name, fmt in (("depth_m", "<f"), ("normal_world", "<4e"), ("instance_id", "<I")):
        p = m["planes"][name]
        raw = (root / p["path"]).read_bytes()
        check(sha256(raw).hexdigest() == p["digest"] and len(raw) == n*n*struct.calcsize(fmt), p)
        planes[name] = list(struct.iter_unpack(fmt, raw))
    queries = [ray(c, n, i % n, i // n) for i in range(n*n)]

    def query(batch, exclude=()):
        response = call("physics.query", tick=0, expected_tick=0, queries=batch, exclude=exclude)
        check(response["tick"] == 0 and response["revision"] == revision, response)
        rows = response["results"]
        check(len(rows) == len(batch), len(rows))
        for q, row in zip(batch, rows):
            check(row["status"] == "complete" and row["query_id"] == q["query_id"] and row["hit"], row)
        return [r["hits"] for r in rows]

    hits = query(queries)
    errors, mask, sample = [], [], None
    for i, (q, (hit,)) in enumerate(zip(queries, hits)):
        entity = mapping[planes["instance_id"][i][0]]
        depth = planes["depth_m"][i][0]
        normal = planes["normal_world"][i][:3]
        distance = depth * math.hypot(*q["direction"])
        point = [o + d*depth for o, d in zip(q["origin_m"], q["direction"])]
        expected = 2 if entity == "screen" else 4
        check(hit["entity_id"] == entity and hit["front_face"] and math.dist(hit["geometric_normal"], [0, 0, 1]) < 1e-12, hit)
        check(planes["normal_world"][i][3] == 1 and abs(math.hypot(*normal)-1) <= .001, normal)
        physical = hit["geometric_normal"]
        dot = sum(a*b for a, b in zip(normal, physical)) / (math.hypot(*normal)*math.hypot(*physical))
        angle = math.degrees(math.acos(max(-1., min(1., dot))))
        error = [abs(depth-expected), abs(distance-hit["t_m"]), math.dist(point, hit["point_m"]), angle]
        check(max(error[:3]) <= .001 and error[3] <= .1, (camera, i, error))
        errors.append(error)
        if entity == "screen":
            mask.append(i)
        if i == px + n*py:
            target = 4 * math.hypot(1, sx, sy)
            check(entity == "plane" and math.dist(q["direction"], [sx, sy, -1]) <= 1e-6, q)
            check(abs(target-hit["t_m"]) <= .001 and abs(target-distance) <= .001, hit)
            check(math.dist(point, [3, 0, 4] if camera == "ray9" else [2.5, -1.5, 4]) <= .001, point)
            sample = dict(xy=[px, py], origin_m=q["origin_m"], direction=q["direction"], depth_m=depth,
                          expected_m=target, physics_m=hit["t_m"], from_depth_m=distance,
                          point_m=hit["point_m"], normal=normal, normal_error_deg=angle)
    flipped = sum(hits[i][0]["entity_id"] != hits[(n-1-i//n)*n+i%n][0]["entity_id"] for i in range(n*n))
    check(mask and flipped and sample, camera)
    omitted = query([queries[i] for i in mask], ["screen"])
    check(all(h[0]["entity_id"] == "plane" and h[0]["t_m"] - hits[i][0]["t_m"] >= 1.999
              for i, h in zip(mask, omitted)), omitted)
    result = dict(camera=camera, backend=backend, device=m["device"]["name"], pixels=n*n, foreground=len(mask),
                  flipped_y_mismatches=flipped, missing_screen_mismatches=len(omitted), sample=sample,
                  maxima=dict(zip(("depth_m", "distance_m", "point_m", "normal_deg"), map(max, zip(*errors)))),
                  planes={name: m["planes"][name]["digest"] for name in planes})
    if camera == "ray9":
        edge, = query([dict(queries[40], mode="all")])
        check([h["primitive_id"] for h in edge] == [0, 1] and all(h["t_m"] == 4 for h in edge), edge)
        result["shared_edge_primitives"] = [h["primitive_id"] for h in edge]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT/".runtime/game/build/b3d-game.exe")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    base = ROOT / ".runtime/m7"
    base.mkdir(parents=True, exist_ok=True)
    if args.out:
        root = args.out.resolve()
        root.mkdir(parents=True, exist_ok=False)
    else:
        root = Path(tempfile.mkdtemp(dir=base, prefix="rays-"))
    print(root, flush=True)

    def call(operation, **params):
        req = dict(protocol="1.0", request_id="game_" + uuid.uuid4().hex, operation="game." + operation,
                   targets=[WORLD], parameters=params)
        proc = subprocess.run([exe, "--root", root], input=json.dumps(req)+"\n", encoding="utf8",
                              capture_output=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        res = json.loads(proc.stdout)
        with (root / "requests.jsonl").open("a", encoding="utf8") as trace:
            trace.write(json.dumps(dict(request=req, reply=res, stderr=proc.stderr)) + "\n")
        check(proc.returncode == 0 and res["success"], str(res)[:500])
        item, = res["result"]["items"]
        check("error" not in item, item)
        return item

    version, bodies = geometry(root)
    runtime = call("runtime.create", fixture="counter")
    view = dict(world_id=WORLD, instance_id=runtime["instance_id"], tick=0, snapshot_digest=runtime["digest"])
    revision = call("physics.configure", bodies=bodies, backend="sweep")["revision"]
    results = [compare(call, root, view, name, backend, version, revision)
               for backend in ("vulkan", "d3d12") for name in CASES]
    check([r["planes"] for r in results[:3]] == [r["planes"] for r in results[3:]], "backend drift")
    save(root / "report.json", dict(case="M07-A02", executable=sha256(exe.read_bytes()).hexdigest(),
                                   manifest=version, revision=revision, results=results,
                                   trace_sha256=sha256((root / "requests.jsonl").read_bytes()).hexdigest()))
    print("M07-A02", sum(r["pixels"] for r in results), "pixels")


if __name__ == "__main__":
    main()
