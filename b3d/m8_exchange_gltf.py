"""glTF 2.0 資料存取。所有偏移量均相對於已驗證的 view。"""
import base64
from hashlib import sha256
import json
import math
import struct
from urllib.parse import quote, unquote

from . import B3DError
from .m8_exchange import Y_TO_Z, loss, matrix, transpose, vector

COMPONENTS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
PUNCTUAL = "KHR_lights_punctual"


def check(ok, where):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", "glTF 結構或數值無效。", {"path": where})


def at(items, index, where):
    check(type(index) is int and 0 <= index < len(items), where)
    return items[index]


def natural(value, where, minimum=0):
    check(type(value) is int and value >= minimum, where)
    return value


def split_glb(raw):
    magic, version, total = struct.unpack_from("<4sII", raw)
    check(magic == b"glTF" and version == 2 and total == len(raw), "header")
    offset, chunks = 12, []
    while offset < total:
        size, kind = struct.unpack_from("<I4s", raw, offset)
        offset += 8
        check(size % 4 == 0 and offset + size <= total, "chunk.length")
        chunks.append((kind, raw[offset:offset + size]))
        offset += size
    check(chunks and chunks[0][0] == b"JSON", "chunk.JSON")
    check(all(k != b"JSON" and (k != b"BIN\0" or i == 1)
              for i, (k, _) in enumerate(chunks) if i), "chunk.order")
    return chunks[0][1], chunks[1][1] if len(chunks) > 1 and chunks[1][0] == b"BIN\0" else None


class Reader:
    def __init__(self, raw, binary, read_file):
        data, blob = split_glb(raw) if binary else (raw, None)
        self.doc = doc = json.loads(data)
        check(doc["asset"]["version"] == "2.0", "asset.version")
        required = [name for name in doc.get("extensionsRequired", []) if name != PUNCTUAL]
        if required:
            raise B3DError("CAPABILITY_UNAVAILABLE", "不支援必要擴充。", {"extensionsRequired": required})
        self.read_file = read_file
        self.total_components = 0
        self.buffers = []
        for i, b in enumerate(doc.get("buffers", [])):
            length = natural(b["byteLength"], f"buffers/{i}", 1)
            if "uri" in b:
                block = self.read_uri(b["uri"])
            else:
                check(i == 0 and blob is not None and len(blob) <= length + 3, "chunk.BIN")
                block = blob
            check(length <= len(block), f"buffers/{i}/byteLength")
            self.buffers.append(memoryview(block)[:length])
        self.views = []
        for i, v in enumerate(doc.get("bufferViews", [])):
            path = f"bufferViews/{i}"
            data = at(self.buffers, v["buffer"], path)
            start = natural(v.get("byteOffset", 0), path)
            end = start + natural(v["byteLength"], path, 1)
            check(end <= len(data), path)
            if "byteStride" in v:
                stride = natural(v["byteStride"], path, 4)
                check(stride <= 252 and stride % 4 == 0, path)
            self.views.append((data[start:end], v.get("byteStride"), start))

    def read_uri(self, uri):
        if uri.startswith("data:"):
            head, data = uri.split(",", 1)
            check(head.endswith(";base64"), "uri")
            return base64.b64decode(data, validate=True)
        return self.read_file(unquote(uri))

    def unpack(self, source, count, component, width, path, vertex=False):
        raw, stride, base = at(self.views, source["bufferView"], path)
        item = struct.Struct("<" + COMPONENTS[component] * width)
        align = item.size // width
        start = natural(source.get("byteOffset", 0), path)
        stride = stride or item.size
        check((base + start) % align == start % align == 0 and stride >= item.size, path)
        check(not vertex or (stride % 4 == 0 and start % 4 == 0), path)
        check(start + (count - 1) * stride + item.size <= len(raw), path)
        return [item.unpack_from(raw, start + i * stride) for i in range(count)]

    def accessor(self, index, width, allowed):
        path = f"accessors/{index}"
        a = at(self.doc["accessors"], index, path)
        component = a["componentType"]
        check(component in allowed and a["type"] == ("SCALAR" if width == 1 else f"VEC{width}"), path)
        count = natural(a["count"], path, 1)
        self.total_components += count * width
        if self.total_components > 12_000_000:
            raise B3DError("RESOURCE_EXHAUSTED", "glTF 屬性總量超出配額。", {"path": path})
        values = (self.unpack(a, count, component, width, path, width > 1)
                  if "bufferView" in a else [(0,) * width] * count)
        if "sparse" in a:
            s = a["sparse"]
            n = natural(s["count"], path, 1)
            it = s["indices"]["componentType"]
            check(n <= count and it in (5121, 5123, 5125), path)
            ids = self.unpack(s["indices"], n, it, 1, path)
            updates = self.unpack(s["values"], n, component, width, path)
            prev = -1
            for (i,), value in zip(ids, updates):
                check(prev < i < count, path)
                values[i] = value
                prev = i
        if a.get("normalized"):
            check(width > 1 and component in (5121, 5123), path)
            denom = 255 if component == 5121 else 65535
            values = [tuple(x / denom for x in v) for v in values]
        elif width > 1:
            check(component == 5126, path)
        check(all(math.isfinite(x) for v in values for x in v), path)
        return values


class Writer:
    def __init__(self):
        self.blob = bytearray()
        self.doc = {"asset": {"version": "2.0", "generator": "B3D M08"},
                    "scene": 0, "scenes": [{"nodes": []}], "nodes": []}

    def add(self, key, value):
        table = self.doc.setdefault(key, [])
        table.append(value)
        return len(table) - 1

    def view(self, raw):
        self.blob.extend(b"\0" * (-len(self.blob) % 4))
        offset = len(self.blob)
        self.blob.extend(raw)
        return self.add("bufferViews", {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)})

    def accessor(self, values, width, bounds=False):
        fmt = struct.Struct("<" + ("I" if width == 1 else "f" * width))
        raw = b"".join(fmt.pack(*v) for v in values)
        a = {"bufferView": self.view(raw), "componentType": 5125 if width == 1 else 5126,
             "count": len(values), "type": "SCALAR" if width == 1 else f"VEC{width}"}
        if bounds:
            rounded = list(fmt.iter_unpack(raw))
            a.update(min=list(map(min, zip(*rounded))), max=list(map(max, zip(*rounded))))
        return self.add("accessors", a)

    def finish(self, uri=None):
        if self.blob:
            self.doc["buffers"] = [{"byteLength": len(self.blob)}]
            if uri:
                self.doc["buffers"][0]["uri"] = uri
        raw = json.dumps(self.doc, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()
        if uri:
            return raw
        raw += b" " * (-len(raw) % 4)
        chunks = struct.pack("<I4s", len(raw), b"JSON") + raw
        if self.blob:
            self.blob.extend(b"\0" * (-len(self.blob) % 4))
            chunks += struct.pack("<I4s", len(self.blob), b"BIN\0") + self.blob
        return struct.pack("<4sII", b"glTF", 2, len(chunks) + 12) + chunks


def transform(node):
    if "matrix" in node:
        check(len(node["matrix"]) == 16 and not any(k in node for k in ("translation", "scale", "rotation")), "matrix")
        return transpose(node["matrix"])
    tx, ty, tz = node.get("translation", [0, 0, 0])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    check(abs(x*x + y*y + z*z + w*w - 1) <= 1e-5, "rotation")
    return [(1-2*(y*y+z*z))*sx, 2*(x*y-z*w)*sy, 2*(x*z+y*w)*sz, tx,
            2*(x*y+z*w)*sx, (1-2*(x*x+z*z))*sy, 2*(y*z-x*w)*sz, ty,
            2*(x*z-y*w)*sx, 2*(y*z+x*w)*sy, (1-2*(x*x+y*y))*sz, tz,
            0, 0, 0, 1]


def read_material(src, reader, i, material):
    doc = reader.doc
    pbr = material.get("pbrMetallicRoughness", {})

    def texture(info, space):
        if not info:
            return None
        check(info.get("texCoord", 0) == 0, "texCoord")
        tex = at(doc["textures"], info["index"], "texture")
        image = at(doc["images"], tex["source"], "image")
        data = (reader.read_uri(image["uri"]) if "uri" in image
                else bytes(at(reader.views, image["bufferView"], "image.bufferView")[0]))
        key = src.texture(data, space)
        if "sampler" in tex:
            sampler = at(doc["samplers"], tex["sampler"], "texture.sampler")
            suffix = sha256(json.dumps(sampler, sort_keys=True).encode()).hexdigest()[:16]
            custom = key + "." + suffix
            src.asset["textures"][custom] = dict(src.asset["textures"][key], sampler=sampler)
            key = custom
        check(image.get("mimeType", src.asset["textures"][key]["mime"]) ==
              src.asset["textures"][key]["mime"], "mimeType")
        return key

    if material.get("alphaMode", "OPAQUE") != "OPAQUE" or material.get("doubleSided"):
        loss(src.asset, src.params, f"materials/{i}", "transparency_or_double_sided")
    return {"base_color": pbr.get("baseColorFactor", [1, 1, 1, 1]),
            "texture": texture(pbr.get("baseColorTexture"), "sRGB"),
            "metallic": pbr.get("metallicFactor", 1), "roughness": pbr.get("roughnessFactor", 1),
            "metallic_roughness_texture": texture(pbr.get("metallicRoughnessTexture"), "linear"),
            "normal_texture": texture(material.get("normalTexture"), "linear"),
            "normal_scale": material.get("normalTexture", {}).get("scale", 1),
            "occlusion_texture": texture(material.get("occlusionTexture"), "linear"),
            "occlusion_strength": material.get("occlusionTexture", {}).get("strength", 1),
            "emissive": material.get("emissiveFactor", [0, 0, 0]),
            "emissive_texture": texture(material.get("emissiveTexture"), "sRGB")}


def read_mesh(src, r, i, materials):
    m = at(r.doc["meshes"], i, "mesh")
    result = dict(positions=[], indices=[], normals=[], uv=[], slots=[], tangents=[])
    slots = []
    ranges = {}
    for j, p in enumerate(m["primitives"]):
        path = f"meshes/{i}/primitives/{j}"
        check(p.get("mode", 4) == 4, path + "/mode")
        attrs = p["attributes"]
        if "targets" in p:
            loss(src.asset, src.params, path, "morph_targets")
        for k in sorted(set(attrs) - {"POSITION", "NORMAL", "TEXCOORD_0", "TANGENT"}):
            loss(src.asset, src.params, path, k)
        attr_key = tuple(sorted(attrs.items()))
        if attr_key in ranges:
            offset, count = ranges[attr_key]
            attributes = ()
        else:
            vertices = r.accessor(attrs["POSITION"], 3, (5126,))
            offset, count = len(result["positions"]), len(vertices)
            ranges[attr_key] = offset, count
            result["positions"].extend(vector(Y_TO_Z, v) for v in vertices)
            attributes = [("NORMAL", "normals", 3), ("TEXCOORD_0", "uv", 2), ("TANGENT", "tangents", 4)]
        for attr, field, width in attributes:
            check(not j or bool(result[field]) == (attr in attrs), path + "/" + attr)
            if attr in attrs:
                values = r.accessor(attrs[attr], width, (5126, 5123, 5121) if width == 2 else (5126,))
                check(len(values) == count, path + "/" + attr)
                for v in values:
                    if width == 2:
                        value = [v[0], 1 - v[1]]
                    else:
                        value = vector(Y_TO_Z, v) + ([-v[3]] if width == 4 else [])
                    result[field].append(value)
        indices = ([v for v, in r.accessor(p["indices"], 1, (5121, 5123, 5125))]
                   if "indices" in p else list(range(count)))
        check(len(indices) % 3 == 0 and max(indices) < count, path + "/indices")
        result["indices"].extend(v + offset for v in indices)
        result["slots"].extend([j] * (len(indices) // 3))
        if "material" in p:
            slots.append(at(materials, p["material"], path + "/material"))
        else:
            src.asset["materials"]["gltf.default"] = dict(base_color=[1, 1, 1, 1], texture=None, metallic=1, roughness=1)
            slots.append("gltf.default")
    check(bool(result["positions"]), f"meshes/{i}")
    return m.get("extras", {}).get("b3d_id", f"mesh.{i}"), result, slots


def load(src, fmt):
    r = Reader(src.files[src.path], fmt == "glb", src.read)
    doc, out = r.doc, src.asset
    for k in doc.get("extensionsUsed", []):
        if k != PUNCTUAL:
            loss(out, src.params, "extensionsUsed", k)
    for k in ("animations", "skins"):
        if doc.get(k):
            loss(out, src.params, "/", k)
    materials = []
    for i, m in enumerate(doc.get("materials", [])):
        key = m.get("extras", {}).get("b3d_id", f"material.{i}")
        check(key not in materials, "materials.extras.b3d_id")
        out["materials"][key] = read_material(src, r, i, m)
        materials.append(key)
    scenes = doc["scenes"]
    scene = src.params.get("scene")
    if scene is None:
        scene = doc.get("scene", 0)
    if isinstance(scene, str):
        matches = [i for i, s in enumerate(scenes) if s.get("name") == scene]
        check(len(matches) == 1, "scene.name")
        scene = matches[0]
    queue = [(i, None) for i in at(scenes, scene, "scene").get("nodes", [])]
    meshes = {}
    out["metadata"].update(format=fmt, up_axis="Y", meters_per_unit=1, scene=scene, conversion="x,-z,y")
    while queue:
        i, parent = queue.pop()
        n = at(doc["nodes"], i, "node")
        key = f"nodes/{i}"
        check(key not in out["nodes"], key + "/parent")
        mesh, slots = None, []
        if "mesh" in n:
            idx = n["mesh"]
            if idx not in meshes:
                mesh, data, slots = read_mesh(src, r, idx, materials)
                check(mesh not in out["meshes"] or out["meshes"][mesh] == data, key + "/mesh")
                out["meshes"][mesh] = data
                meshes[idx] = mesh, slots
            mesh, slots = meshes[idx]
        data = n.get("extras", {})
        node = dict(name=n.get("name", ""), parent=parent, matrix=matrix(transform(n), Y_TO_Z),
                    mesh=mesh, materials=slots, visible=data.get("b3d_visible", True),
                    source=dict(format=fmt, persistent_id=data.get("b3d_id")), components=data.get("b3d_components", {}))
        if "camera" in n:
            node["camera"] = at(doc["cameras"], n["camera"], key + "/camera")
        if PUNCTUAL in n.get("extensions", {}):
            where = key + "/extensions/" + PUNCTUAL
            index = n["extensions"][PUNCTUAL]["light"]
            light = at(doc["extensions"][PUNCTUAL]["lights"], index, where)
            if light["type"] != "point" or "range" in light:
                if PUNCTUAL in doc.get("extensionsRequired", []):
                    raise B3DError("CAPABILITY_UNAVAILABLE", "目前僅支援未指定範圍的點光源。", {"path": where})
                loss(out, src.params, key, PUNCTUAL)
            else:
                color = light.get("color", [1, 1, 1])
                intensity = light.get("intensity", 1)
                check(isinstance(color, list) and len(color) == 3 and
                      all(type(x) in (int, float) and 0 <= x <= 1 for x in color), where + "/color")
                check(type(intensity) in (int, float) and math.isfinite(intensity) and intensity >= 0,
                      where + "/intensity")
                node["light"] = dict(type="POINT", kind="point", unit="cd", intensity=intensity, color=color)
        out["nodes"][key] = node
        queue.extend((child, key) for child in n.get("children", []))


def save(asset, dest, fmt, params):
    writer = Writer()
    textures = {}
    for uid, tex in asset["textures"].items():
        raw = base64.b64decode(tex["data"], validate=True)
        image = writer.add("images", {"bufferView": writer.view(raw), "mimeType": tex["mime"]})
        params_tex = {"source": image}
        if tex.get("sampler"):
            params_tex["sampler"] = writer.add("samplers", tex["sampler"])
        textures[uid] = writer.add("textures", params_tex)
    materials = {}
    for uid, m in asset["materials"].items():
        for key in ("metallic_texture", "roughness_texture"):
            if m.get(key):
                loss(asset, params, uid, key)
        emission = [v * m.get("emission_strength", 1) for v in m.get("emissive", [0, 0, 0])]
        if any(x > 1 for x in emission):
            loss(asset, params, uid, "emission_strength")
            emission = [min(1, x) for x in emission]
        pbr = {"baseColorFactor": m["base_color"], "metallicFactor": m.get("metallic", 0),
               "roughnessFactor": m.get("roughness", 1)}
        info = {"pbrMetallicRoughness": pbr, "extras": {"b3d_id": uid},
                "emissiveFactor": emission}
        for k, target, field in [("texture", pbr, "baseColorTexture"),
                                 ("metallic_roughness_texture", pbr, "metallicRoughnessTexture"),
                                 ("normal_texture", info, "normalTexture"), ("occlusion_texture", info, "occlusionTexture"),
                                 ("emissive_texture", info, "emissiveTexture")]:
            if m.get(k):
                target[field] = {"index": textures[m[k]]}
        if m.get("normal_texture"):
            info["normalTexture"]["scale"] = m.get("normal_scale", 1)
        if m.get("occlusion_texture"):
            info["occlusionTexture"]["strength"] = m.get("occlusion_strength", 1)
        materials[uid] = writer.add("materials", info)
    basis = transpose(Y_TO_Z)
    ids = {uid: i for i, uid in enumerate(asset["nodes"])}
    cache = {}
    for uid, n in asset["nodes"].items():
        item = {"name": n["name"], "matrix": transpose(matrix(n["matrix"], basis)),
                "extras": {"b3d_id": uid, "b3d_visible": n.get("visible", True), "b3d_components": n.get("components", {})}}
        if n.get("light"):
            loss(asset, params, uid, "light")
        if n.get("camera"):
            if n["camera"].get("type") in {"perspective", "orthographic"}:
                item["camera"] = writer.add("cameras", n["camera"])
            else:
                loss(asset, params, uid, "camera")
        if n.get("mesh"):
            key = (n["mesh"], tuple(n["materials"]))
            if key not in cache:
                m = asset["meshes"][n["mesh"]]
                attrs = {"POSITION": writer.accessor([vector(basis, v) for v in m["positions"]], 3, True)}
                if m.get("uv"):
                    attrs["TEXCOORD_0"] = writer.accessor([(u, 1-v) for u, v in m["uv"]], 2)
                if m.get("normals"):
                    attrs["NORMAL"] = writer.accessor([vector(basis, v) for v in m["normals"]], 3)
                if m.get("tangents"):
                    attrs["TANGENT"] = writer.accessor([vector(basis, v) + [-v[3]] for v in m["tangents"]], 4)
                slots = m.get("slots") or [0] * (len(m["indices"]) // 3)
                groups = {}
                for i, slot in enumerate(slots):
                    groups.setdefault(slot, []).extend((j,) for j in m["indices"][3*i:3*i+3])
                primitives = []
                for slot, indices in groups.items():
                    p = {"attributes": attrs, "indices": writer.accessor(indices, 1)}
                    if n["materials"] and n["materials"][slot] is not None:
                        p["material"] = materials[n["materials"][slot]]
                    primitives.append(p)
                cache[key] = writer.add("meshes", {"primitives": primitives, "extras": {"b3d_id": n["mesh"]}})
            item["mesh"] = cache[key]
        writer.add("nodes", item)
    for uid, n in asset["nodes"].items():
        parent = n.get("parent")
        if parent is None:
            writer.doc["scenes"][0]["nodes"].append(ids[uid])
        else:
            writer.doc["nodes"][ids[parent]].setdefault("children", []).append(ids[uid])
    external = dest.with_suffix(".bin") if fmt == "gltf" else None
    dest.write_bytes(writer.finish(quote(external.name) if external else None))
    if external and writer.blob:
        external.write_bytes(writer.blob)
