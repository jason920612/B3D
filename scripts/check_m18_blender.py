"""在獨立 Windows 桌面執行 Blender 遊戲面板與真實 CLI 往返。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

from collab_demo import isolated

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import game, m8_exchange, m8_store
from game.editor.client import Client


def gate():
    """兩扇門共用幾何，父級平移，確認只寫回局部位移。"""
    nodes, meshes, materials = {}, {}, {}
    for name, rgb in (("paint", [.08, .44, .55]), ("brass", [.96, .49, .13]),
                      ("stone", [.45, .52, .61]), ("slate", [.09, .14, .19])):
        materials[name] = dict(base_color=rgb+[1], metallic=.15, roughness=.45, texture=None)

    def part(key, name, parent, xyz, size=None, mat=None):
        matrix = m8_exchange.IDENTITY.copy()
        matrix[3:12:4] = xyz
        nodes[key] = dict(name=name, parent=parent, matrix=matrix, visible=True, components={}, source={},
                          mesh=name if size else None, materials=[mat] if mat else [])
        if not size or name in meshes:
            return
        x, y, z = [n*.5 for n in size]
        vertices = [[a, b, c] for c in (-z, z) for a,b in [(-x,-y),(x,-y),(x,y),(-x,y)]]
        faces = [(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
        meshes[name] = dict(positions=vertices, indices=[n for a,b,c,d in faces for n in (a,b,c,a,c,d)],
                            normals=[], uv=[], slots=[0]*12)

    part("P", "Harbor", None, [-4.5, 0, 0])
    part("floor", "Deck", "P", [4.5,0,-.14], [11,4,.28], "slate")
    for key, x in (("A",2), ("B",7)):
        part(key, "Door", "P", [x,0,1.6], [2.3,.3,3.2], "paint")
        for i, dx in enumerate((-1.45,1.45)):
            part(f"{key}_post_{i}", "Post", "P", [x+dx,0,1.8], [.5,.65,3.6], "stone")
            part(f"{key}_rail_{i}", "Rail", key, [0,-.18,1.15*(-1)**i], [2.28,.12,.15], "slate")
        part(key+"_handle", "Handle", key, [.84,-.25,0], [.14,.23,.46], "brass")
        part(key+"_beam", "Lintel", "P", [x,0,3.55], [3.8,.85,.4], "stone")
    return dict(nodes=nodes, meshes=meshes, materials=materials, textures={})


def prepare(out):
    ws = out / "workspace"
    subprocess.run([sys.executable, "-m", "b3d", "workspace", "init", "studio", "--path", str(ws), "--json"],
                   cwd=ROOT, check=True, capture_output=True)
    folder = game.data_root(ws, "main") / "assets"
    asset = gate()
    path = out / "door.gltf"
    m8_exchange.export_asset(asset, path, {})
    for world in ("harbor", "orchard"):
        m8_store.publish(folder, world, asset, path, {"format": "gltf"}, None)
    client = Client(dict(workspace=str(ws), branch="main", python=sys.executable))
    reply = client.run("game.editor.attach", ["harbor", "orchard"], {"panel": "level"})
    assert reply["success"], reply
    config = reply["result"]["config"]
    config["ready"] = str(out / "ready")
    cfg = out / "config.json"
    cfg.write_text(json.dumps(config), encoding="utf8")


def exercise(out, background=False):
    cfg = out / "config.json"
    binary = ROOT / ".runtime/blender/blender.exe"
    cmd = [str(binary), "--factory-startup", "--disable-autoexec", "--threads", "2",
           "--window-geometry", "0", "0", "980", "700",
           "--python-exit-code", "1", "--python", str(ROOT / "game/editor/blender.py"),
           "--python", str(ROOT / "scripts/m18_blender_probe.py"), "--", str(cfg)]
    if background:
        start = cmd.index("--window-geometry")
        cmd[start:start+5] = []
        cmd.insert(1, "--background")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
    env.update(BLENDER_USER_RESOURCES=str(out / "prefs"), TEMP=str(out), TMP=str(out))
    with (out / "blender.log").open("wb") as log:
        start = time.time()
        subprocess.run(cmd, cwd=out, env=env, check=True, timeout=348, stdout=log, stderr=log)
        (out / "timings.json").write_text(json.dumps(dict(
            startup_s=(out / "ready").stat().st_mtime - start,
            entire_process_s=time.time()-start)), encoding="utf8")


def verify(out, background=False):
    config = json.loads((out / "config.json").read_text(encoding="utf8"))
    client = Client(config)
    trace = json.loads((out / "trace.json").read_text(encoding="utf8"))
    assert trace["background"] == background and (background or trace["windows"] > 0)
    assert trace["positions"] == [1.5, 2, 1.5], trace
    assert client.scene("harbor")["nodes"]["A"]["matrix"][3] == 1.5
    assert client.scene("orchard")["nodes"]["A"]["matrix"][3] == 2
    assert client.scene("harbor")["nodes"]["B"]["matrix"][3] == 7


if __name__ == "__main__":
    if sys.argv[1:] in ([], ["--background"]):
        parent = ROOT / ".runtime/m18"
        parent.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="blender-", dir=parent))
        print(out, flush=True)
        prepare(out)
        background = "--background" in sys.argv
        if background:
            exercise(out, True)
        else:
            isolated(out, Path(__file__).resolve())
        verify(out, background)
        print("PASS")
    elif len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1])
        try:
            exercise(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
