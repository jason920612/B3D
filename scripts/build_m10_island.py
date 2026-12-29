"""用 M5 燈塔、道路工具與城市算子編譯可獨立遊玩的海島地圖。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import city, tool_runtime

BOX = [[x, y, z] for z in (-.5, .5) for y in (-.5, .5) for x in (-.5, .5)]
FACES = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [1, 3, 7, 5], [3, 2, 6, 7], [2, 0, 4, 6]]
BINDINGS = {
    "character": "p1", "keeper": "keeper/coat", "warehouse_door": "warehouse_door",
    "tower_door": "tower_door", "parking": "tower_parking", "vehicle": "car/body",
    "quest": "island.relight", "fuse": "fuse", "panel": "panel", "Beacon_Lamp": "Beacon_Lamp",
    "city": "city/west/homes/lot-01", "road": "road/span-0",
}


def ground(x, y, seed):
    # M12 island.terrain@1.0.0, first row of 256 m cells. The native test
    # compares every cooked lot against world::generate, including river falloff.
    def corner(i):
        key = f"island.rng@1/{seed}/terrain/{i},1/relief"
        return 2 + int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) * 12 / 2**32

    i, offset = divmod(x, 256)
    north = corner(i) + (corner(i + 1) - corner(i)) * offset / 256
    z = -1 + (1 + north) * y / 256
    if y <= 64:
        z *= (y - 32) / 32
    return z - 4 * max(0, 1 - abs(400 - x) / 10)


def build(examples=None):
    sources = {}

    def read(name):
        raw = ((examples or ROOT / "examples") / name).read_bytes().replace(b"\r\n", b"\n")
        sources[name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    recipe = read("start/island.json")
    beacon = read("start/lighthouse.json")
    road = read("tools/road/workflow.json")
    tool = read("tools/road/manifest.json")
    world = read("city/world.json")
    if read("city/lock.json") != city.LOCK:
        raise ValueError("城市算子或材質版本不符")
    model = city.evaluate(world)
    if model["conflicts"] or model["seed"] != 42 or model["summary"]["residents"] != 1000:
        raise ValueError("海島需要已解決覆寫衝突的 10 棟建築與種子 42")
    if recipe["format"] != "island.relight.v1" or recipe["bindings"] != BINDINGS:
        raise ValueError("缺少任務引用或地標角色不符")
    metadata = {"source_sha256": sources, "tile_size_m": world["space"]["tile_size"],
                "source_fps": world["timeline"]["fps"], "tick_hz": 60, "seed": world["seed"],
                "bindings": recipe["bindings"], "format": recipe["format"]}
    out = {"nodes": {}, "materials": {}, "meshes": {}, "textures": {}, "metadata": metadata}

    def mesh(key, vertices, faces):
        if key in out["meshes"] or any(len(v) != 3 or not all(map(math.isfinite, v)) for v in vertices):
            raise ValueError(key)
        triangles = [i for f in faces for j in range(1, len(f)-1) for i in (f[0], f[j], f[j+1])]
        if not triangles or any(type(i) is not int or not 0 <= i < len(vertices) for i in triangles):
            raise ValueError(key)
        out["meshes"][key] = {"positions": vertices, "indices": triangles, "normals": [], "uv": []}

    def node(key, shape, center, size, color, source, **attributes):
        if key in out["nodes"] or shape not in out["meshes"]:
            raise ValueError(key)
        x, y, z = center
        a, b, c = size
        material = "m5/color/" + color
        rgba = [(v/255)**2.2 for v in bytes.fromhex(color)] + [1.]
        out["materials"][material] = {"base_color": rgba, "texture": None, "metallic": 0., "roughness": .75}
        out["nodes"][key] = {
            "name": key, "parent": None, "matrix": [a, 0, 0, x, 0, b, 0, y, 0, 0, c, z, 0, 0, 0, 1],
            "mesh": shape, "materials": [material], "visible": True,
            "source": {"generation_key": key, "origin": source, **attributes}, "components": {}}

    meshes, colors, assignments = {}, {}, {}
    for step in beacon:
        op, p = step["operation"], step["parameters"]
        if op == "mesh.data":
            if p["name"] in meshes:
                raise ValueError(p["name"])
            meshes[p["name"]] = p
        elif op == "material.create":
            colors[p["name"]] = p["color"].lstrip("#").lower()
            assignments[p["object"]] = p["name"]
        elif op == "material.assign":
            assignments[p["name"]] = p["material"]
    lamp = meshes["Beacon_Lamp"]["vertices"]
    center = [(min(axis) + max(axis)) * .5 for axis in zip(*lamp)]
    scale = (16.03-3.6)/(center[2]-1.42)
    light = [607.5, 32, 16.03]
    pos = [x - c*scale for x, c in zip(light, center)]
    metadata["beacon_transform"] = {"translation_m": pos, "scale": scale}
    for suffix in ("Iron", "Salt", "Poppy", "Brass", "Lamp", "Rose", "Dusk"):
        name = "Beacon_" + suffix
        data = meshes[name]
        key = "m5/" + name
        vertices = data["vertices"]
        lamp_part = suffix == "Lamp"
        if lamp_part:
            # The rasterizer uses the lamp node's origin as the glow anchor.
            vertices = [[v - c for v, c in zip(point, center)] for point in vertices]
        mesh(key, vertices, data["faces"])
        node(name if lamp_part else key, key, light if lamp_part else pos, [scale]*3,
             colors[assignments[name]], "start/lighthouse.json",
             generation_key="lighthouse/Beacon_Lamp" if lamp_part else key, source_name=name)

    if (recipe["road_width_m"] != 6 or tool["id"] != "city.road-surface" or
            [s["id"] for s in road["steps"]] != ["west", "east"] or
            road["steps"][1]["after"] != ["west"] or
            road["seams"] != [{"left": "west", "right": "east", "tolerance": .001}]):
        raise ValueError("雙段道路契約不符")
    cursor = 0
    for j, step in enumerate(road["steps"]):
        inputs = dict(step["inputs"])
        if step["tool"] != tool["id"] or inputs["width_m"] != {"input": "width_m"}:
            raise ValueError("道路工具或寬度連接不符")
        inputs["width_m"] = recipe["road_width_m"]
        surface = tool_runtime.evaluate(tool, inputs)
        verts = surface["vertices"]
        count = len(verts)//2-1
        if (count < 1 or len(verts) != 2 * (count + 1) or surface["area"] != 60 or
                surface["faces"] != [[i, i+2, i+3, i+1] for i in range(0, count*2, 2)] or
                any(v != [cursor + (i//2)*10/count, (i%2-.5)*6, 0] for i, v in enumerate(verts))):
            raise ValueError("道路接縫、面積或支撐面不連續")
        shape = "m5/road/" + step["id"]
        mesh(shape, verts, surface["faces"])
        for pair in range(30):
            node(f"road/span-{pair*2+j}", shape, [20*pair, 32, 0], [1]*3, "405663",
                 "tools/road/workflow.json", tool=tool["id"], step=step["id"], pair=pair, collision_id="road")
        cursor = verts[-1][0]
    metadata["road_length_m"] = 30 * cursor
    metadata["road_collider"] = {"center_m": [15*cursor, 32, -.5], "size_m": [30*cursor, recipe["road_width_m"], 1]}

    mesh("m5/box", BOX, FACES)
    for building in model["buildings"]:
        key = building["id"]
        x = 300 + 22*building["index"]
        y = {"west": 46, "east": 72}[building["tile"]]
        z = 4 + ground(x, y, model["seed"])
        color = {"blue": "287fcb", "brick": "db775c"}[building["facade"]]
        node(key, "m5/box", [x, y, z], [8]*3, color, "city/world.json",
             collision_id=key, facade=building["facade"])
    expected = {f"city/west/homes/lot-{k:02d}" for k in range(1, 11)}
    if not expected <= out["nodes"].keys() or out["nodes"][BINDINGS["city"]]["source"]["facade"] != "blue":
        raise ValueError("缺少海岸街區或固定的藍色外牆")
    for role in ("Beacon_Lamp", "city", "road"):
        if recipe["bindings"][role] not in out["nodes"]:
            raise ValueError(role)
    return out


def payload(asset):
    return json.dumps(asset, sort_keys=True, separators=(",", ":"), allow_nan=False)


def header(data):
    # MSVC has a per-literal limit. Split into separate array entries, not
    # adjacent string literals, so the compiler never concatenates them.
    chunks = [data[i:i+1024] for i in range(0, len(data), 1024)]
    if ')B3D"' in data:
        raise ValueError("保留分隔符號")
    return ("// Generated by scripts/build_m10_island.py. Do not edit.\n#pragma once\n"
            "namespace b3d::play::cooked {\n"
            f'inline constexpr char digest[] = "{hashlib.sha256(data.encode()).hexdigest()}";\n'
            "inline constexpr const char* chunks[]{\n" +
            "".join('R"B3D(' + s + ')B3D",\n' for s in chunks) + "};\n}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="寫入顯示層 JSON")
    parser.add_argument("--header", type=Path, help="寫入獨立玩家與伺服器的內嵌資料")
    parser.add_argument("--check", action="store_true", help="核對內嵌資料是否與來源相同")
    args = parser.parse_args()
    if not any((args.out, args.header, args.check)):
        parser.error("請指定 --out、--header 或 --check")
    asset = build()
    data = payload(asset)
    if args.check and (ROOT / "game/play/island_cooked.hpp").read_bytes() != header(data).encode():
        parser.error("內嵌地圖與來源不同")
    for path, contents in ((args.out, data), (args.header, header(data))):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(contents.encode())
    print(json.dumps({"nodes": len(asset["nodes"]), "sha256": hashlib.sha256(data.encode()).hexdigest(),
                      "metadata": asset["metadata"]}))
