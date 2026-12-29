"""Generate the Pulse canopy with a registered B3D mesh tool."""

import hashlib
import json
from math import cos, pi, sin
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "examples/showcase/canopy/manifest.json"
NAME = "Pulse.Canopy"
COLOR = "#1AA59E"


def _steps(mesh):
    return [
        {"operation": "mesh.data", "parameters": {
            "name": NAME, "vertices": mesh["vertices"], "faces": mesh["faces"], "smooth": True
        }},
        {"operation": "material.create", "parameters": {
            "name": "Pulse.Canopy.Enamel", "object": NAME, "color": COLOR, "roughness": 0.25,
            "metallic": 0.12, "coat": 0.36
        }},
    ]


def draft_steps():
    """Low resolution stand-in for composition checks only."""
    verts, faces = [], []
    rings, sides = 64, 12
    for j in range(rings + 3):
        theta = min(max(j - 1, 0), rings) * pi / rings
        z = 0.44 if j in (0, rings + 2) else 1.42
        for k in range(sides):
            phi = k * 2 * pi / sides
            r = 3.34 + 0.09 * cos(phi)
            verts.append([r * cos(theta), 1.05 + 0.09 * sin(phi), z + r * sin(theta)])
            if j < rings + 2:
                a, b = j * sides + k, j * sides + (k + 1) % sides
                faces.append([a, b, b + sides, a + sides])
    return _steps({"vertices": verts, "faces": faces})


def run(call):
    """Install the exact tool version, then commit the generated tube and its finish together."""
    spec = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ref = spec["id"] + "@" + spec["version"]
    call("tool.register", {"file": str(MANIFEST)})
    call("tool.install", {}, [ref])
    result = call("tool.run", {"input": spec["examples"][0]}, [ref])
    mesh = result["mesh"]
    built = call("scene.run", {"steps": _steps(mesh)}, ["pulse"])
    digest = hashlib.sha256(json.dumps(mesh, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"tool": ref, "run_id": result["run_id"], "lock": result["lock"],
            "object": NAME, "revision": built["revision"],
            "vertices": len(mesh["vertices"]), "faces": len(mesh["faces"]),
            "area": mesh["area"], "mesh_sha256": digest}
