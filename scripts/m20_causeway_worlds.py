"""從 Causeway 的原創幾何配方重建 M8 內容。限本機候選使用。"""
import argparse
from base64 import b64encode
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
from struct import pack
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import game, m8_store, store
from b3d.cli import validate
from b3d.m20 import digest, encode, world_data

INPUTS = ("scripts/m20_causeway_worlds.py", "examples/game/causeway.json")
RECIPE = "f0eb8c176a8f34c1cfaedcfa23a09224613e0b68685b00330b14bab1faca6030"
AUTHORED = ("gate", "lamp")
LEGACY_GENERATOR = "dfcb370c1d09dc6a2c53e0f23844fa2d623dc8e16d52670fa81fd66d0db5e9ff"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def gltf(recipe, name):
    """One material per mesh. Only the moving leaf binds to tower_door."""
    spec = recipe[name]
    node_id = spec["node"]
    raw = bytearray()
    views, accessors, materials, groups = [], [], [], {}
    colours = {}
    for key, rgb in recipe["palette"].items():
        colours[key] = len(materials)
        materials.append(dict(extras=dict(b3d_id="causeway_" + key),
                              pbrMetallicRoughness=dict(baseColorFactor=rgb + [1],
                                                       metallicFactor=0.62 if key == "brass" else 0,
                                                       roughnessFactor=0.43)))

    def accessor(data, **fields):
        views.append(dict(buffer=0, byteOffset=len(raw), byteLength=len(data)))
        raw.extend(data)
        accessors.append(dict(bufferView=len(views)-1, **fields))
        return len(accessors)-1

    # Vertices are numbered by their positive X, Y and Z bits, in glTF Y-up axes.
    triangles = (0, 4, 6, 0, 6, 2, 1, 3, 7, 1, 7, 5,
                 0, 1, 5, 0, 5, 4, 2, 6, 7, 2, 7, 3,
                 0, 2, 3, 0, 3, 1, 4, 5, 7, 4, 7, 6)
    indices = accessor(pack("<36H", *triangles), count=36, componentType=5123, type="SCALAR")
    for material, center, size in spec["boxes"] + spec.get("frame", []):
        x, y, z = center
        dx, dy, dz = size
        corners = [[c + (0.5 if i & (1 << axis) else -0.5) * width
                    for axis, (c, width) in enumerate(((x, dx), (z, dz), (-y, dy)))] for i in range(8)]
        position = accessor(pack("<24f", *[v for p in corners for v in p]), count=8,
                            componentType=5126, type="VEC3", min=corners[0], max=corners[-1])
        primitives = groups.setdefault(material, [])
        primitives.append(dict(attributes=dict(POSITION=position), indices=indices, material=colours[material]))
    x, y, z = spec["center"]
    nodes, meshes = [], []
    for material, primitives in groups.items():
        key = node_id if material == "enamel" else "causeway_" + name + "_" + material
        nodes.append(dict(name=key, extras=dict(b3d_id=key), translation=[x, z, -y], mesh=len(meshes)))
        meshes.append(dict(extras=dict(b3d_id=key + "_mesh"), primitives=primitives))
    model = dict(asset=dict(version="2.0", generator="B3D Causeway"), scene=0, scenes=[dict(nodes=[])],
                 nodes=nodes, meshes=meshes,
                 materials=materials, bufferViews=views, accessors=accessors,
                 buffers=[dict(byteLength=len(raw), uri="data:application/octet-stream;base64," + b64encode(raw).decode())])
    if "light" in spec:
        model["extensionsUsed"] = ["KHR_lights_punctual"]
        model["extensions"] = {"KHR_lights_punctual": dict(lights=[spec["light"]])}
        dx, dy, dz = spec["light_offset"]
        nodes.append(dict(name=node_id, extras=dict(b3d_id=node_id), translation=[x+dx, z+dz, -y-dy],
                          extensions={"KHR_lights_punctual": dict(light=0)}))
    model["scenes"][0]["nodes"] = list(range(len(nodes)))
    return encode(model)


def portable_source(source):
    generator = (source / INPUTS[0]).read_bytes()
    if digest(generator) == LEGACY_GENERATOR:
        return False
    check(generator == Path(__file__).read_bytes(), "Causeway generator mismatch")
    return True


@contextmanager
def _workspace(portable, work_root):
    if portable:
        base = Path(work_root).resolve(strict=True) if work_root is not None else None
        with tempfile.TemporaryDirectory(prefix="b3d-cw-", dir=base) as scratch:
            yield Path(scratch).resolve()
        return
    # Frozen cce8f66 uses absolute import paths. Never reuse or delete a pre-existing workspace.
    check(work_root is None, "Frozen Causeway requires its original TEMP")
    ws = Path(tempfile.gettempdir()).resolve() / ("b3d-cw-" + RECIPE[:12])
    ws.mkdir(mode=0o700)
    try:
        yield ws
    finally:
        shutil.rmtree(ws)


def _build(source, destination=None, *, work_root=None):
    source = Path(source)
    recipe = json.loads((source / INPUTS[1]).read_bytes())
    check(digest(recipe) == RECIPE, "Unapproved Causeway geometry or provenance")
    portable = portable_source(source)
    with _workspace(portable, work_root) as ws:
        store.init(ws, "causeway")
        assets = game.data_root(ws, "main") / "assets"

        def call(operation, targets, **params):
            req = dict(protocol="1.0", request_id=uuid4().hex, operation="game.asset." + operation,
                       workspace=str(ws), branch="main", targets=list(targets), parameters=params,
                       options=dict(idempotency_key=uuid4().hex))
            validate(req)
            items = game.dispatch(ws, req)["items"]
            check([item["target"] for item in items] == list(targets), "Unexpected M8 targets")
            return items

        originals, identities, sources = {}, {}, {}
        for name in AUTHORED:
            data = gltf(recipe, name)
            src = ws / (name + ".gltf")
            with src.open("xb") as out:
                out.write(data)
            item, = call("import", [name], format="gltf", path=src.name, authorized=True)
            check(not item["losses"] and item["source_digest"] == digest(data), "Unexpected M8 conversion")
            originals[name] = digest(data)
            sources[name] = [dict(asset_id=name, revision=item["revision"])]
            if not portable:
                call("compile", [name], sources=sources[name], release=True)
        if portable:
            results = call("compile", AUTHORED, sources_by_world=sources, workers=2,
                           release=True, portable=True)
            for compiled in results:
                name = compiled["target"]
                manifest = m8_store.manifest(assets, compiled["manifest_digest"])
                identity, = compiled["portable_sources"]
                check(manifest.get("source_identity") == "b3d.portable/1"
                      and manifest["sources"] == [identity] and identity["asset_id"] == name
                      and identity["revision"] != sources[name][0]["revision"], "Nonportable M8 source")
                identities[name] = identity["revision"]
        worlds, content = world_data(assets, AUTHORED)
        scenes = {}
        for name in AUTHORED:
            scene = json.loads(content["worlds/" + digest(name.encode()) + ".json"])
            scene.pop("_b3d_world")
            scenes[name] = digest(scene)
        if destination is not None:
            # Only release outputs enter the fresh packaging workspace. Never copy
            # local source records or replace an existing asset collection.
            destination.mkdir(parents=True)
            for group in ("blocks", "manifests", "worlds"):
                shutil.copytree(assets / group, destination / group)
            check(world_data(destination, AUTHORED) == (worlds, content), "M8 staging mismatch")
        report = dict(source_sha256=RECIPE, gltf_sha256=originals, scene_sha256=scenes, worlds=worlds)
        if portable:
            report.update(portable=True, portable_sources=identities)
        return report


def compile_worlds(ws: Path, source: Path, *, work_root=None) -> dict:
    return _build(source, game.data_root(ws, "main") / "assets", work_root=work_root)["worlds"]


def verify_worlds(index: Path, source: Path, *, work_root=None) -> dict:
    data = json.loads(Path(index).read_bytes())
    rid = data.pop("release_id")
    check(digest(data) == rid, "Causeway index digest mismatch")
    check(data["entry_world_id"] == "coast" and data["targets"] == ["coast", *AUTHORED]
          and set(data["worlds"]) == set(data["targets"]) and data["worlds"]["coast"]["source"] == "embedded",
          "Unexpected Causeway world selection")
    report = _build(source, work_root=work_root)
    check(report["worlds"] == {name: data["worlds"][name] for name in AUTHORED}, "Causeway content mismatch")
    return dict(report, release_id=rid, entry_world_id="coast")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--index", type=Path, help="重新編譯並核對發行索引的世界版本和內容")
    parser.add_argument("--work-root", type=Path, help="新可攜模式的暫存父目錄，每次都建立獨立子目錄")
    args = parser.parse_args()
    result = (verify_worlds(args.index, args.source, work_root=args.work_root) if args.index
              else _build(args.source, work_root=args.work_root))
    print(json.dumps(result, indent=2))
