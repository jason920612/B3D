"""M3 A01/A03 真實 CLI 驗收。每次執行建立新工作空間與「金桔」靜物。"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

from demo import ROOT, digest, require, write_json


EPSILON = 1e-5
TOP = .82
VASE = (-.21, .07)
TRAY = (.315, -.085)
TAU = math.tau


def step(operation, **parameters):
    return {"operation": operation, "parameters": parameters}


def grid(name, points, faces, location=(0, 0, 0), smooth=True):
    return step("mesh.data", name=name, location=location, vertices=points, faces=faces, smooth=smooth)


def lathe(name, profile, location, ribs=0, segments=96, closed=False):
    """從下而上繞 Z 軸放樣，內緣反向回到器皿內底。"""
    points, faces = [], []
    for z, r in profile:
        for i in range(segments):
            angle = TAU * i / segments
            groove = .028 * math.cos(ribs * angle) if ribs and r > .07 else 0
            radius = r * (1 + groove)
            points.append([radius * math.cos(angle), radius * math.sin(angle), z])
    for row in range(len(profile) - (not closed)):
        for i in range(segments):
            j = (i + 1) % segments
            a, b = row * segments, (row + 1) % len(profile) * segments
            faces.append([a+i, a+j, b+j, b+i])
    if not closed:
        faces.extend([list(reversed(range(segments))), list(range(len(points) - segments, len(points)))])
    return grid(name, points, faces, location)


def ring(name, x, y, z, radius, width):
    profile = [(width * math.sin(TAU*i/12), radius + width * math.cos(TAU*i/12)) for i in range(12)]
    return lathe(name, profile, [x, y, z], closed=True)


def shape(name, height, radius, pos):
    return lathe(name, [(height*math.sin(i*math.pi/24), radius*math.cos(i*math.pi/24))
                        for i in range(-11, 12)], pos, segments=36)


def stem(name, start, end, width):
    """偏斜的漸細枝條，以水平圓環沿樹枝連接。"""
    count = 10
    vertices = [[x+math.cos(TAU*i/count)*w, y+math.sin(TAU*i/count)*w, z]
                for (x, y, z), w in [(start, width), (end, width*.68)] for i in range(count)]
    faces = [[i, (i+1)%count, count+(i+1)%count, count+i] for i in range(count)]
    faces.extend([list(reversed(range(count))), list(range(count, count*2))])
    return grid(name, vertices, faces)


def leaf(name, pos, phi, size, slope):
    """以葉脈為摺線，向葉尖逐漸收束。"""
    points, faces = [], []
    for i in range(11):
        t = i / 10
        wave = math.sin(math.pi*t)
        for side in [-1, 0, 1]:
            v = size*(.205 * wave + .004)*side
            points.append([size*t*math.cos(phi) - v*math.sin(phi),
                           size*t*math.sin(phi) + v*math.cos(phi),
                           size * (slope*t + wave*(.15 if not side else .065)) + .35*v])
        if i:
            for j in range(i*3-3, i*3-1):
                faces.append([j, j+3, j+4, j+1])
    return grid(name, points, faces, pos)


def still_life():
    """所有座標與尺寸以公尺為單位。花器預先懸在桌上，待語意選取完成再落位。"""
    steps = []
    def add(mesh, material):
        steps.extend([mesh, step("material.assign", name=mesh["parameters"]["name"], material=material)])

    for name, color, roughness in [
        ("Sage glaze", "#196269", .21), ("Gilt", "#dda54e", .28), ("Clay", "#e8bf87", .34),
        ("Walnut", "#854731", .41), ("Burnished oak", "#b77448", .43),
        ("Warm limewash", "#d8c7a9", .9), ("Tangerine", "#f97513", .54),
        ("Citron", "#ffab27", .53), ("Olive", "#60803e", .48), ("Laurel", "#235742", .41),
        ("Stem", "#54432a", .58), ("Ecru", "#fcf0d7", .26),
    ]:
        steps.append(step("material.create", name=name, color=color, roughness=roughness,
                          metallic=.85 if name == "Gilt" else 0))
    steps.extend([step("material.assign", name="Table", material="Burnished oak"),
                  step("mesh.bevel", name="Table", width=.019, segments=5)])
    profile = [(0, .075), (.003, .08), (.017, .08), (.028, .088), (.055, .12),
               (.095, .146), (.14, .156), (.194, .158), (.242, .153), (.28, .141),
               (.315, .122), (.35, .089), (.372, .064), (.395, .05), (.42, .048),
               (.452, .052), (.46, .058), (.466, .058), (.469, .053), (.466, .046),
               (.454, .044), (.42, .04), (.39, .043), (.35, .073), (.28, .127),
               (.175, .14), (.075, .121), (.025, .062)]
    add(lathe("Vase", profile, [*VASE, TOP+.27], ribs=28, segments=224), "Sage glaze")
    add(lathe("Bowl", [(0, .07), (.007, .08), (.014, .095), (.033, .145), (.058, .182),
                       (.065, .184), (.069, .182), (.069, .175), (.05, .155),
                       (.029, .106), (.022, .065)], [*TRAY, TOP]), "Ecru")
    for i, x in enumerate([-.485, .485]):
        add(lathe(f"Pedestal{i}", [(0, .146), (.012, .155), (.022, .155), (.045, .138),
                                   (.695, .138), (.72, .153), (.73, .153)], (x, 0, 0),
                  ribs=24, segments=144), "Walnut")
    add(grid("Seamless", [[x, y, z] for y, z in [(-6, 0), (1.15, 0), (1.35, .025),
             (1.5, .1), (1.62, .25), (1.68, .45), (1.68, 6)] for x in [-8, 8]],
             [[i, i+1, i+3, i+2] for i in range(0, 12, 2)]), "Warm limewash")
    return steps


def details():
    steps = []
    def add(mesh, material):
        steps.extend([mesh, step("material.assign", name=mesh["parameters"]["name"], material=material)])
    add(ring("Vase rim", *VASE, TOP+.465, .0555, .0043), "Gilt")
    add(ring("Vase foot", *VASE, TOP+.013, .081, .0026), "Gilt")
    add(ring("Bowl rim", *TRAY, TOP+.067, .181, .002), "Gilt")
    rand = random.Random(88)
    for i, (dx, dy, h) in enumerate([(-.067, -.05, .078), (.051, -.049, .078),
                                    (-.01, .052, .078), (.005, -.009, .164), (.235, -.079, .055)]):
        x, y, z = TRAY[0]+dx, TRAY[1]+dy, TOP+h
        add(shape(f"Clementine{i}", .055, .057, [x, y, z]), "Tangerine" if i%2 == 0 else "Citron")
        add(leaf(f"ClementineLeaf{i}", [x, y, z+.055], i*1.77, .078, -.18), "Laurel")
    for k, (dx, dy, dz) in enumerate([(.28, .06, .41), (-.31, .015, .255),
                                        (.048, .08, .54), (.09, -.175, .27)]):
        start = [*VASE, TOP+.43]
        for j in range(1, 6):
            t = j / 5
            x = VASE[0] + dx*t**1.35 + .012*math.sin(j*1.6)
            y = VASE[1] + dy*t**1.3
            z = TOP+.466 + dz * math.sin(1.3*t)
            tip = [x, y, z]
            add(stem(f"Branch{k}.{j}", start, tip, .0055-.00062*j), "Stem")
            for m in range(2):
                angle = j*1.8 + k*2 + m*2.8
                add(leaf(f"Leaf{k}.{j}.{m}", tip, angle, rand.uniform(.083, .148),
                         rand.uniform(-.4, .55)), rand.choice(["Laurel", "Olive"]))
            if (k, j) in [(0, 4), (0, 5), (1, 3), (1, 5), (2, 4), (3, 3), (3, 5)]:
                add(shape(f"Kumquat{k}.{j}", .041, .035, [x, y, z-.037]), "Tangerine")
            start = tip
    steps.extend([step("light.create", name="Window", type="AREA", location=[-1.9, -2, 3.7],
                       target=[0, 0, 1], energy=185, size=1.3, color="#fff0d4"),
                  step("light.create", name="Edge", type="AREA", location=[1.4, .95, 2.6],
                       target=[0, 0, 1.15], energy=80, size=1, color="#ffddbb"),
                  step("world.background", color="#d6eaff", strength=.35),
                  step("camera.create", name="Portrait", type="PERSP", location=[1.73, -3.45, 2.38],
                       target=[0, 0, 1.15], lens=72),
                  step("composite.setup", exposure=.05)])
    return steps


def run(out):
    workspace = out / "workspace"
    print(out, flush=True)
    serial = 0

    def cli(*args, stdin=None, local=True):
        nonlocal serial
        serial += 1
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if stdin:
            stdin.update(protocol="1.0", workspace=str(workspace), request_id=f"demo-{serial}")
            command.extend(["execute", "--stdin"])
        elif local:
            command.extend(["--workspace", str(workspace)])
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8",
                              input=json.dumps(stdin) if stdin else None,
                              env={**os.environ, "PYTHONUTF8": "1"}, timeout=900)
        require(proc.returncode == 0, (args, proc.stdout[-2000:], proc.stderr[-1200:]))
        return json.loads(proc.stdout)["result"]

    def apply(steps):
        return cli(stdin={"operation": "scene.run", "parameters": {"steps": steps}, "targets": ["Citrus"]})

    engine = cli("engine", "list", local=False)
    require(engine["available"], engine)
    cli("workspace", "init", "Gallery", "--path", workspace, local=False)
    report = {"engine": engine, "workspace": str(workspace), "tolerance_m": EPSILON}
    discovery = cli("schema", "mesh", "cube")
    require("dimensions" in json.dumps(discovery), discovery)
    table = {"name": "Table", "dimensions": [1.55, .85, .09], "location": [0, 0, TOP-.045]}
    for name in ("Citrus", "Replica"):
        state = cli("scene", "create", "--name", name)
        require(not state["objects"], state["objects"])
    flags = ["mesh", "cube", "--scene", "Citrus", "--name", "Table",
             "--location", json.dumps(table["location"]), "--dimensions", json.dumps(table["dimensions"])]
    packet = {"operation": "mesh.cube", "targets": ["Replica"], "parameters": table}
    via_flag, via_stdin = cli(*flags), cli(stdin=packet)
    observed = []
    for scene, result in [("Citrus", via_flag), ("Replica", via_stdin)]:
        takeover = cli("scene", "inspect", "--scene", scene)
        require(result["scene_revision"] == takeover["scene_revision"], takeover["scene_revision"])
        require(len(takeover["objects"]) == 1, takeover["objects"])
        obj = takeover["objects"][0]
        for key in ("dimensions", "location"):
            require(math.dist(obj[key], table[key]) < EPSILON, obj)
        observed.append({key: obj[key] for key in ("name", "type", "dimensions", "location", "scale")})
    require(observed[0] == observed[1], observed)
    report["A01"] = {"schema": discovery, "flags": flags, "stdin": packet, "observed": observed,
                     "revisions": [via_flag["scene_revision"], via_stdin["scene_revision"]], "unit": "m"}
    print("A01 CLI inputs and cross-process inspection passed", flush=True)

    before = [step("api.get", name=name) for name in ("Table", "Vase", "Bowl")]
    objects = still_life()
    base = apply(objects + before)["results"][-3:]
    placement = [step("select.faces", name="Table", direction="up", tolerance=.5),
                 step("spatial.place", name="Vase", on="Table"),
                 step("spatial.distance", name="Vase", other="Table")]
    moved = apply(placement + before)
    selection, placed, gap, *after = moved["results"]
    require(placed["face_id"] in selection["face_ids"], (placed, selection))
    require(abs(gap["distance"]) < EPSILON, gap)
    require(base[0] == after[0] and base[2] == after[2], (base, after))
    require(base[1]["id"] == after[1]["id"], after[1])
    require(abs(base[1]["bounds"]["min"][2] - TOP - .27) < EPSILON, base[1])
    contact = after[1]["bounds"]["min"][2] - after[0]["bounds"]["max"][2]
    require(abs(contact) < EPSILON, contact)
    decoration = details()
    final = apply(decoration)
    report["A03"] = {"before": base, "after": after, "selection": selection, "placement": placed,
                     "distance": gap, "contact_error_m": contact, "scene_revision": final["scene_revision"]}
    print("A03 placement passed, rendering", flush=True)
    views = [step("render.image", angle=angle, width=840, height=800, samples=5,
                  focus=["Table", "Vase", "Bowl", "Branch2.5", "Pedestal0", "Pedestal1"])
             for angle in ("front", "top")]
    shots = views + [step("render.image", angle="camera", width=1248, height=960, samples=18),
                     step("export.scene", format="glb")]
    proof = apply(before + shots)
    require(proof["scene_revision"] == final["scene_revision"], proof["scene_revision"])
    require(proof["results"][:3] == after, proof["results"][:3])
    report["A03"]["views"] = proof["results"][3:]
    publish = {name: item["path"] for name, item in zip(
        ("front.png", "top.png", "preview.png", "citrus.glb"), proof["results"][3:], strict=True)}
    publish["citrus.blend"] = final["artifacts"]["blend"]
    for name, source in publish.items():
        require(Path(source).stat().st_size > 256, source)
        shutil.copy2(source, out / name)
    report["sha256"] = {name: digest(out / name) for name in publish}
    require(report["sha256"]["front.png"] != report["sha256"]["top.png"], "取景相同")
    report["cli_processes"] = serial
    write_json(out / "steps.json", {"steps": [step("mesh.cube", **table)] + objects + placement + decoration + shots})
    write_json(out / "report.json", report)
    print(out / "report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "demo/m3/creative")
    folder = parser.parse_args().output.resolve()
    if folder.exists():
        folder = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
    else:
        folder.mkdir(parents=True)
    run(folder)
