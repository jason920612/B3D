"""用原始燈塔網格、道路雙段工作流與鎖版城市重建 M10 可載入的顯示層。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOX = [[x, y, z] for z in (-.5, .5) for y in (-.5, .5) for x in (-.5, .5)]
FACES = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [1, 3, 7, 5], [3, 2, 6, 7], [2, 0, 4, 6]]


def build():
    sources = {}

    def read(name):
        raw = (ROOT / "examples" / name).read_bytes()
        sources[name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    beacon = read("start/lighthouse.json")
    road = read("tools/road/workflow.json")
    road_tool = read("tools/road/manifest.json")
    city = read("city/world.json")
    lock = read("city/lock.json")
    if not road_tool or not lock.get("operators") or city["space"]["up"] != "Z":
        raise ValueError("缺少道路或城市來源依賴")
    metadata = {"source_sha256": sources, "tile_size_m": city["space"]["tile_size"],
                "source_fps": city["timeline"]["fps"], "tick_hz": 60, "seed": city["seed"],
                "bindings": {"Beacon_Lamp": "Beacon_Lamp", "door": "tower_door", "quest": "island.relight"}}
    out = {"nodes": {}, "materials": {}, "meshes": {}, "textures": {}, "metadata": metadata}

    def mesh(key, vertices, faces):
        triangles = [i for f in faces for j in range(1, len(f)-1) for i in (f[0], f[j], f[j+1])]
        if not triangles or min(triangles) < 0 or max(triangles) >= len(vertices):
            raise ValueError(key)
        out["meshes"][key] = {"positions": vertices, "indices": triangles, "normals": [], "uv": []}

    def node(key, shape, center, size, color, source):
        x, y, z = center
        a, b, c = size
        material = "m5/color/" + color
        rgba = [(v/255)**2.2 for v in bytes.fromhex(color)] + [1.]
        out["materials"][material] = {"base_color": rgba, "texture": None, "metallic": 0., "roughness": .75}
        out["nodes"][key] = {
            "name": key, "parent": None, "matrix": [a, 0, 0, x, 0, b, 0, y, 0, 0, c, z, 0, 0, 0, 1],
            "mesh": shape, "materials": [material], "visible": shape is not None,
            "source": {"generation_key": key, "origin": source}, "components": {}}

    meshes = {step["parameters"]["name"]: step["parameters"] for step in beacon if step["operation"] == "mesh.data"}
    colors = {step["parameters"]["name"]: step["parameters"]["color"].lstrip("#")
              for step in beacon if step["operation"] == "material.create"}
    lamp = meshes["Beacon_Lamp"]["vertices"]
    cx, cy, cz = [(min(axis)+max(axis))*.5 for axis in zip(*lamp)]
    scale = (16.03-3.6)/(cz-1.42)
    pos = [607.5-cx*scale, 32-cy*scale, 3.6-1.42*scale]
    metadata["beacon_transform"] = {"translation_m": pos, "scale": scale}
    # Keep the gameplay base, switchable lamp, entrance and collision shell.
    for part in ("ivory", "stripe", "neck", "collar", "deck", "cap", "spire"):
        node("tower/"+part, None, [0]*3, [1]*3, "ffffff", "M10")
    for name, data in meshes.items():
        if not name.startswith("Beacon_") or name in {"Beacon_Lamp", "Beacon_Bark", "Beacon_Sand"}:
            continue
        key = "m5/"+name
        mesh(key, data["vertices"], data["faces"])
        node(key, key, pos, [scale]*3, colors[name.split("_")[1]], "start/lighthouse.json")

    mesh("m5/box", BOX, FACES)
    cursor = 0.
    for pair in range(30):
        base = cursor
        for step in road["steps"]:
            inputs = step["inputs"]
            length = inputs["length_m"]
            if abs(cursor-base-inputs.get("start_x", 0)) > road["seams"][0]["tolerance"]:
                raise ValueError("道路接縫超出容許值")
            node(f"m5/road/{pair:02d}/{step['id']}", "m5/box", [cursor+length/2, 32, -.499],
                 [length, 6, 1], "405663", "tools/road/workflow.json")
            cursor += length
    if cursor != 600:
        raise ValueError("公路未銜接塔前停車區")
    metadata["road_length_m"] = cursor
    lots = next(v for v in city["nodes"] if v["id"] == "lots")
    population = city["parameters"]["population"]["value"]
    count = population // lots["inputs"]["per_lot"]["literal"]
    if count != 10 or city["seed"] != 42:
        raise ValueError("此常駐版本需要人口 1,000、種子 42 的碰撞配置")
    palette = ["287fcb", "f48862", "e6ccb2", "56b191", "ffbb54"]
    for tile in city["space"]["tiles"]:
        side = 1 if tile["id"] == "west" else -1
        for i in range(count//2):
            key = f"city/{tile['id']}/homes/lot-{i+1:02d}"
            h = 4.5 + (i*7 + side + city["seed"]) % 5 * 1.25
            node(key, "m5/box", [300+((i+2)%5-2)*16, 32+side*10, h/2],
                 [10, 8, h], palette[i], "city/world.json")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    dst = parser.parse_args().out
    asset = build()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("x", encoding="utf-8") as stream:
        json.dump(asset, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    print(json.dumps({"file": str(dst), "nodes": len(asset["nodes"]), "metadata": asset["metadata"]}))
