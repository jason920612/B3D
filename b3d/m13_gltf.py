"""把 glTF 2.0 的指定 skin 與動畫取樣到原生 60 Hz 時間軸。"""
from bisect import bisect_right
import math
from pathlib import Path
import struct

from . import B3DError
from .m8_exchange import IDENTITY, Source, Y_TO_Z, matrix, transpose, vector
from .m8_exchange_gltf import Reader, at, check


def _unit(values):
    length = math.hypot(*values)
    check(length > 1e-12 and math.isfinite(length), "rotation")
    return [v / length for v in values]


def _quat(q):
    return _unit([q[0], -q[2], q[1], q[3]])


def _append_triangles(reader, prim, count, base, triangles):
    """先在當前 primitive 的頂點範圍核對索引，再加入合併後的偏移。"""
    mode = prim.get("mode", 4)
    check(type(mode) is int and 0 <= mode <= 6, "primitive.mode")
    if "indices" in prim:
        local = [i for i, in reader.accessor(prim["indices"], 1, {5121, 5123, 5125})]
        check(all(i < count for i in local), "primitive.indices")
    else:
        local = range(count)
    # 點、線與舊版只取樣一兩個頂點的片段不產生三角形。
    if mode < 4 or ("indices" not in prim and len(local) < 3):
        return
    check(len(local) >= 3 and (mode != 4 or len(local) % 3 == 0), "primitive.indices")
    added = len(local) if mode == 4 else 3 * (len(local) - 2)
    if len(triangles) + added > 6000000:
        raise B3DError("RESOURCE_EXHAUSTED", "骨架網格的三角形索引超出配額。")
    if mode == 4:
        triangles.extend(base + i for i in local)
    else:
        for k in range(2, len(local)):
            a, b = local[0 if mode == 6 else k-2], local[k-1]
            if mode == 5 and k % 2:
                a, b = b, a
            triangles.extend((base + a, base + b, base + local[k]))


def _evaluate(times, rows, method, rotation, t):
    i = bisect_right(times, t) - 1
    if i < 0 or i == len(times) - 1 or method == "STEP":
        j = max(i, 0)
        return rows[3*j + 1 if method == "CUBICSPLINE" else j]
    dt = times[i+1] - times[i]
    f = (t-times[i]) / dt
    if method == "CUBICSPLINE":
        a, tangent, incoming, b = rows[3*i+1:3*i+5]
        result = [(2*f**3-3*f*f+1)*x + (f**3-2*f*f+f)*dt*dx +
                  (-2*f**3+3*f*f)*y + (f**3-f*f)*dt*dy
                  for x, dx, dy, y in zip(a, tangent, incoming, b)]
        return _unit(result) if rotation else result
    a, b = rows[i:i+2]
    u, v = 1-f, f
    if rotation:
        a, b = _unit(a), _unit(b)
        d = sum(x*y for x, y in zip(a, b))
        if d < 0:
            d, b = -d, [-x for x in b]
        if d < .9995:
            angle = math.acos(d)
            u, v = [math.sin(x*angle)/math.sin(angle) for x in (u, v)]
    return [u*x + v*y for x, y in zip(a, b)]


def _import(path, params):
    source = Source(path, params)
    reader = Reader(source.files[source.path], path.suffix.lower() == ".glb", source.read)
    doc = reader.doc
    index = params.get("skin_index", 0)
    skin = at(doc["skins"], index, "skin_index")
    anim = at(doc["animations"], params.get("animation_index", 0), "animation_index")
    nodes, joints = doc["nodes"], skin["joints"]
    check(0 < len(joints) <= 2048 and len(set(joints)) == len(joints), "skin.joints")

    def unpack(key, shape, width, formats):
        a = at(doc["accessors"], key, "accessor")
        check(a["type"] == shape and a["componentType"] in formats and not a.get("normalized"), shape)
        if "sparse" in a:
            raise B3DError("CAPABILITY_UNAVAILABLE", "關節索引及逆綁定矩陣尚不支援 sparse。")
        check(0 < a["count"] <= 1000000, shape)
        return reader.unpack(a, a["count"], a["componentType"], width, shape)

    parents = {}
    for parent, node in enumerate(nodes):
        for child in node.get("children", []):
            at(nodes, child, "children")
            check(child not in parents, "children")
            parents[child] = parent
    keys = {}
    for j in joints:
        seen = set()
        while j is not None:
            check(j not in seen and len(seen) < 2048, "cycle")
            seen.add(j)
            node = at(nodes, j, "joint")
            keys[j] = f"node.{j}"
            j = parents.get(j)
    inverse = (unpack(skin["inverseBindMatrices"], "MAT4", 16, {5126})
               if "inverseBindMatrices" in skin else [IDENTITY]*len(joints))
    check(len(inverse) == len(joints), "inverseBindMatrices")
    binds = dict(zip(joints, inverse))
    bones, rest = [], {}
    for j, name in keys.items():
        n = nodes[j]
        if "matrix" in n or n.get("scale", [1, 1, 1]) != [1, 1, 1]:
            raise B3DError("CAPABILITY_UNAVAILABLE", "請先把骨骼矩陣與縮放套用成剛性 TR 姿勢。")
        rest[name] = {"translation": vector(Y_TO_Z, n.get("translation", [0]*3)),
                      "rotation": _quat(n.get("rotation", [0, 0, 0, 1]))}
        b = dict(rest[name], id=name, name=n.get("name", name), parent=keys.get(parents.get(j)))
        if j in binds:
            b["inverse_bind"] = matrix(transpose(binds[j]), Y_TO_Z)
        bones.append(b)
    vertices, triangles, weights = [], [], {}
    for i, n in enumerate(nodes):
        if n.get("skin") != index:
            continue
        mesh = at(doc["meshes"], n["mesh"], "mesh")
        for prim in mesh["primitives"]:
            attrs = prim["attributes"]
            if "JOINTS_1" in attrs:
                raise B3DError("CAPABILITY_UNAVAILABLE", "每個頂點目前接受四個骨骼影響。")
            positions = reader.accessor(attrs["POSITION"], 3, {5126})
            _append_triangles(reader, prim, len(positions), len(vertices), triangles)
            normals = reader.accessor(attrs["NORMAL"], 3, {5126}) if "NORMAL" in attrs else None
            joint_ids = unpack(attrs["JOINTS_0"], "VEC4", 4, {5121, 5123})
            values = reader.accessor(attrs["WEIGHTS_0"], 4, {5121, 5123, 5126})
            morphs = [reader.accessor(t["POSITION"], 3, {5126}) if "POSITION" in t else
                      [(0, 0, 0)]*len(positions) for t in prim.get("targets", [])]
            check(len(positions) == len(joint_ids) == len(values) and
                  (normals is None or len(normals) == len(positions)) and
                  all(len(m) == len(positions) for m in morphs), "vertex count")
            initial = n.get("weights", mesh.get("weights", [0.]*len(morphs)))
            check(len(initial) == len(morphs), "weights")
            weights[i] = {f"node.{i}.morph.{k}": w for k, w in enumerate(initial)}
            for r, (x, ids, ws) in enumerate(zip(positions, joint_ids, values)):
                check(abs(sum(ws)-1) < 1e-5 and min(ws) >= 0, "WEIGHTS_0")
                vertices.append({"position": vector(Y_TO_Z, x), "weights": list(ws),
                                 "joints": [keys[at(joints, k, "JOINTS_0")] for k in ids],
                                 "morphs": {name: vector(Y_TO_Z, m[r])
                                            for name, m in zip(weights[i], morphs)}})
                if normals is not None:
                    check(math.hypot(*normals[r]) > 1e-8, "NORMAL")
                    vertices[-1]["normal"] = vector(Y_TO_Z, normals[r])
    tracks, end = {}, 0.
    for channel in anim["channels"]:
        target = channel["target"]
        j, field = target["node"], target["path"]
        if (j not in weights if field == "weights" else j not in keys):
            continue
        if field not in ("translation", "rotation", "weights"):
            raise B3DError("CAPABILITY_UNAVAILABLE", "不支援骨骼縮放動畫。")
        sampler = at(anim["samplers"], channel["sampler"], "sampler")
        method = sampler.get("interpolation", "LINEAR")
        check(method in ("LINEAR", "STEP", "CUBICSPLINE"), "interpolation")
        times = [x[0] for x in reader.accessor(sampler["input"], 1, {5126})]
        check(times[0] >= 0 and all(a < b for a, b in zip(times, times[1:])), "times")
        width = {"weights": 1, "translation": 3, "rotation": 4}[field]
        rows = reader.accessor(sampler["output"], width, {5126})
        if field == "weights":
            size = len(weights[j])
            check(size > 0 and len(rows) % size == 0, "morph count")
            rows = [[v[0] for v in rows[k:k+size]] for k in range(0, len(rows), size)]
        check(len(rows) == len(times)*(3 if method == "CUBICSPLINE" else 1), "samples")
        check((j, field) not in tracks, "duplicate channel")
        tracks[j, field] = times, rows, method
        end = max(end, times[-1])
    check(tracks and end <= 3600 and len(keys)*(60*end+1) <= 2000000, "animation duration")
    frames = []
    for tick in range(math.ceil(end*60 - 1e-6)+1):
        pose, curves = {}, {k: w for m in weights.values() for k, w in m.items()}
        for (j, field), track in tracks.items():
            x = _evaluate(*track, field == "rotation", tick/60)
            check(all(math.isfinite(v) for v in x), "animation sample")
            if field == "weights":
                curves.update(zip(weights[j], x))
            else:
                pose.setdefault(keys[j], {})[field] = _quat(x) if field == "rotation" else vector(Y_TO_Z, x)
        frames.append({"bones": pose, "curves": curves})
    metadata = [{"node": j, "path": field, "interpolation": t[2], "times": t[0]}
                for (j, field), t in tracks.items()]
    skeleton = {"bones": bones, "vertices": vertices, "joint_nodes": joints}
    if triangles:
        skeleton["indices"] = triangles
    return {"skeleton_ref": skeleton,
            "clip_refs": [{"samples": frames, "timebase": 60, "source_tracks": metadata,
                           "dependencies": [item["sha256"] for item in source.asset["dependencies"]]}],
            "binding_ref": {"source_rest": rest, "required": list(keys.values()), "local_translation": True},
            "graph_ref": {}, "face_ref": {}}


def import_animation(path: Path, params: dict) -> dict:
    try:
        return _import(Path(path), params)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, struct.error) as exc:
        raise B3DError("INVALID_ARGUMENT", "無效的 glTF 骨架或取樣資料。", {"detail": str(exc)}) from exc
