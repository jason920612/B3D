"""比對 M5 真實算子、可載入的島嶼顯示層與原生預設烘焙檔，壞樣本只寫入暫存副本。"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import city, tool_runtime
import build_m10_island as cook

SOURCES = ("start/lighthouse.json", "city/world.json", "city/lock.json",
           "tools/road/manifest.json", "tools/road/workflow.json", "start/island.json")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def shape(asset, key):
    node = asset["nodes"][key]
    require(node["visible"] and node["parent"] is None, key)
    mesh = asset["meshes"][node["mesh"]]
    return node, mesh


def lamp(asset, steps):
    parts = {step["parameters"]["name"]: step["parameters"]
             for step in steps if step["operation"] == "mesh.data"}
    transform = asset["metadata"]["beacon_transform"]
    vertices = triangles = 0
    for name in ("Iron", "Salt", "Poppy", "Brass", "Lamp", "Rose", "Dusk"):
        source = parts["Beacon_" + name]
        key = "Beacon_Lamp" if name == "Lamp" else "m5/Beacon_" + name
        node, mesh = shape(asset, key)
        matrix = node["matrix"]
        require(len(mesh["positions"]) == len(source["vertices"]), key + " vertex count")
        for original, point in zip(source["vertices"], mesh["positions"]):
            for axis, offset in enumerate(transform["translation_m"]):
                value = sum(v * matrix[4*axis+i] for i, v in enumerate([*point, 1]))
                expected = offset + transform["scale"] * original[axis]
                require(abs(expected-value) <= 1e-6, key + " transformed position")
        count = sum(len(face)-2 for face in source["faces"])
        require(len(mesh["indices"]) == 3*count, key + " triangle count")
        # The cooker's fan split must retain all original boundary edges in their original order.
        cursor = 0
        for face in source["faces"]:
            for left, right in zip(face[1:], face[2:]):
                require(mesh["indices"][cursor:cursor+3] == [face[0], left, right], key + " topology")
                cursor += 3
        vertices += len(source["vertices"])
        triangles += count
    return dict(vertices=vertices, triangles=triangles)


def roads(asset, workflow, manifest):
    area = 0
    for i in range(60):
        step = workflow["steps"][i % 2]
        inputs = {**step["inputs"], "width_m": 6}
        expected = tool_runtime.evaluate(manifest, inputs)
        key = f"road/span-{i}"
        node, mesh = shape(asset, key)
        require(mesh["positions"] == expected["vertices"], key + " tool output")
        indexes = mesh["indices"]
        surface = 0
        for j in range(0, len(indexes), 3):
            a, b, c = [mesh["positions"][k] for k in indexes[j:j+3]]
            twice = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
            require(twice > 0, key + " winding")
            surface += twice/2
        require(math.isclose(surface, expected["area"]), key + " area")
        require(node["source"]["generation_key"] == key, key + " stable identity")
        area += surface
    require(area == 3600, "road area")
    return area


def homes(asset, source):
    model = city.evaluate(source)
    keys = {b["id"] for b in model["buildings"]}
    require(keys == {k for k in asset["nodes"] if "/homes/" in k}, "building keys")
    for home in model["buildings"]:
        node, _ = shape(asset, home["id"])
        color = asset["materials"][node["materials"][0]]["base_color"]
        require(node["source"]["facade"] == home["facade"], home["id"] + " override")
        require((color[2] > color[0]) == (home["facade"] == "blue"), home["id"] + " facade")
    return model["summary"]["buildings"]


def faults(raw, examples):
    for name, data in raw.items():
        path = examples/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    require(cook.build(examples=examples) == cook.build(), "isolated source differs")
    tower = json.loads(raw["start/lighthouse.json"])
    iron = next(i for i, step in enumerate(tower) if step["operation"] == "mesh.data"
                and step["parameters"]["name"] == "Beacon_Iron")
    cases = [
        ("wrong_lock", "city/lock.json", ("operators", "homes"), "city.homes@9.0.0"),
        ("missing_override", "city/world.json", ("overrides",), []),
        ("broken_tower", "start/lighthouse.json", (iron, "parameters", "faces", 0, 0), -1),
        ("road_gap", "tools/road/workflow.json", ("steps", 1, "inputs", "start_x"), 10.2),
        ("raised_road", "tools/road/manifest.json", ("program", "vertex", 2), 0.1),
    ]
    for role in json.loads(raw["start/island.json"])["bindings"]:
        cases.append(("wrong_"+role, "start/island.json", ("bindings", role), "missing"))
    cases.append(("wrong_population", "city/world.json", ("parameters", "population", "value"), 999))
    for label, name, keys, value in cases:
        data = child = json.loads(raw[name])
        for key in keys[:-1]:
            child = child[key]
        child[keys[-1]] = value
        (examples/name).write_text(json.dumps(data), encoding="utf8")
        try:
            cook.build(examples=examples)
        except ValueError:
            pass
        else:
            raise ValueError("fault accepted: " + label)
        (examples/name).write_bytes(raw[name])
    # Changing one original tower vertex must be visible in a new cook, without moving the lamp.
    tower[iron]["parameters"]["vertices"][0][0] += 0.01
    (examples/"start/lighthouse.json").write_text(json.dumps(tower), encoding="utf8")
    variant = cook.build(examples=examples)
    lamp(variant, tower)
    original = cook.build()
    changed = [key for key, mesh in variant["meshes"].items() if mesh != original["meshes"][key]]
    require(changed == ["m5/Beacon_Iron"], "tower change did not stay local")
    require(variant["nodes"] == original["nodes"], "unstable placement or binding")
    return [case[0] for case in cases]


def native(host, player, base, asset, digest):
    def invoke(*args, packet=None):
        data = json.dumps(packet).encode() + b"\n" if packet else None
        result = subprocess.run(args, input=data, capture_output=True, timeout=90, check=True)
        return json.loads(result.stdout)

    def call(op, targets, **parameters):
        request = dict(protocol="1.0", request_id="source-" + op, operation="game.play." + op,
                       workspace="island", branch="main", targets=targets, parameters=parameters)
        response = invoke(host, "--root", base, packet=request)
        require(response["success"], op)
        return response["result"]["items"]

    expected = {**asset["metadata"], "content_sha256": digest}
    require(invoke(player, "--capabilities")["island"] == expected, "player metadata")
    worlds = ["island-a", "island-b"]
    sessions = call("start", worlds, seed=42)
    ids = [s["instance_id"] for s in sessions]
    require(len(set(ids)) == len(worlds), "independent sessions")
    results = call("entities", ids, entity_ids=list(asset["nodes"]), expected_tick=0)
    require(sorted(row["world_id"] for row in results) == worlds, "batch world IDs")
    for row in results:
        require(row["island"] == expected, "host metadata")
        for key, source in asset["nodes"].items():
            node = row["entities"][key]
            require(node["source"] == source["source"] and node["matrix"] == source["matrix"], key)
            if key.startswith("city/"):
                require(node["collision"] == {"center_m": node["position_m"], "size_m": [8]*3}, key)
            elif key.startswith("road/"):
                require(node["collision"] == expected["road_collider"], key)
    snap = base / "start.bmp"
    invoke(player, "--snapshot", "--backend", "software", "--root", base, "--instance", ids[0], "--capture", snap)
    require(snap.read_bytes()[:2] == b"BM", "software capture")
    return dict(worlds=worlds, nodes_per_world=len(asset["nodes"]), content_sha256=digest,
                snapshot_sha256=sha256(snap.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path)
    parser.add_argument("--player", type=Path)
    args = parser.parse_args()
    if bool(args.host) != bool(args.player):
        parser.error("Supply both --host and --player")
    raw = {name: (ROOT / "examples" / name).read_bytes() for name in SOURCES}
    with tempfile.TemporaryDirectory(prefix="island-source-") as tmp:
        target = Path(tmp)
        compiled = target / "island_cooked.hpp"
        output = target / "island.json"
        subprocess.run([sys.executable, "-B", cook.__file__, "--out", output, "--header", compiled],
                       check=True, stdout=subprocess.DEVNULL)
        require(compiled.read_bytes() == (ROOT/"game/play/island_cooked.hpp").read_bytes(),
                "embedded asset differs from clean cook")
        asset = json.loads(output.read_bytes())
        hashes = asset["metadata"]["source_sha256"]
        for name, data in raw.items():
            require(hashes[name] == sha256(data.replace(b"\r\n", b"\n")).hexdigest(), name + " input digest")
        report = dict(tower=lamp(asset, json.loads(raw[SOURCES[0]])),
                      road_m2=roads(asset, json.loads(raw[SOURCES[4]]), json.loads(raw[SOURCES[3]])),
                      homes=homes(asset, json.loads(raw[SOURCES[1]])),
                      rejected=faults(raw, target / "examples"),
                      embedded_sha256=sha256(compiled.read_bytes()).hexdigest())
        if args.host:
            report["native"] = native(args.host.resolve(strict=True), args.player.resolve(strict=True),
                                      target/"sessions", asset, sha256(output.read_bytes()).hexdigest())
        for name, data in raw.items():
            require((ROOT/"examples"/name).read_bytes() == data, name + " source modified")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
