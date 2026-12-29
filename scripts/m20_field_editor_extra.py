"""Optional M20 editor evidence. Only the isolated collector launches the pinned editor."""
import base64
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import struct
import subprocess
import sys

if __package__:
    from . import m20_editor_lamp as lamp, m20_editor_stream as stream
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import m20_editor_lamp as lamp
    import m20_editor_stream as stream

check = lamp.require
HEX = re.compile("[0-9a-f]{64}")
WORLD = "street_lamp"
EXTRA = "editor-extra"


def _movement(challenge):
    return 8 + int(challenge[:2], 16) % 13, 5 + int(challenge[2:4], 16) % 11


def _workspace_base(work):
    # Deep asset stores can exceed MAX_PATH. The full challenge remains in every CLI reply.
    return work.parent / work.name[:8] if lamp.WINDOWS else work


def _shot(studio):
    c = studio.canvas
    faces = []
    for uid in c.find_withtag("mesh"):
        rid, view, frame = studio.hits[uid]
        check(view == 0 and frame == studio.frame and c.type(uid) == "polygon", "viewport_face")
        faces.append([rid, c.itemcget(uid, "fill"), c.coords(uid)])
    return dict(mapped=bool(c.winfo_ismapped() and c.winfo_viewable()), frame=studio.frame,
                size=[c.winfo_width(), c.winfo_height()], world=studio.world, mode=studio.mode,
                scale=studio.scale, camera=studio.pan.copy(), selection=studio.selection, faces=faces)


def _viewport(editor, work, folder, client):
    from game.editor.client import ROOT
    from game.editor.desktop import create_window
    from m18_desktop_cases import wait_for_ui
    check(ROOT == editor, "viewport_package")
    workspace = _workspace_base(work) / WORLD
    source = editor / "game/editor/street_lamp.gltf"
    subprocess.run([sys.executable, "-B", "-m", "b3d", "workspace", "init", WORLD, "--path",
                    workspace, "--json"], cwd=editor, capture_output=True, check=True, timeout=60)
    cli = client(dict(workspace=str(workspace), surface="viewport", journal=str(folder)))
    created = cli.run("game.asset.import", [WORLD], dict(format="gltf", path=str(source), allow_loss=False))
    check(created["success"], "viewport_import")
    attached = cli.run("game.editor.attach", [WORLD], dict(panel="level"))
    config = attached["result"]["config"]
    config.update(surface="standalone", actions=cli.actions, journal=str(folder))
    app = create_window(config, client(config))
    errors = []
    app.report_callback_exception = lambda kind, value, tb: errors.append(repr(value))

    def wait():
        wait_for_ui(app, errors, 60)

    try:
        wait()
        s = app.studio
        c = s.canvas
        s.frame_mesh()
        wait()
        shots = [_shot(s)]
        # Hit a different visible triangle. Only Tk events can change the observed selection.
        for uid in reversed(c.find_withtag("mesh")):
            rid = s.hits[uid][0]
            xy = c.coords(uid)
            x, y = (round(sum(xy[i::2]) * 2 / len(xy)) for i in range(2))
            top = next((i for i in reversed(c.find_overlapping(x-2, y-2, x+2, y+2)) if i in s.hits), None)
            if rid != s.selection and uid == top:
                break
        else:
            raise ValueError("viewport_selection_target")
        c.event_generate("<ButtonPress-1>", x=x, y=y)
        c.event_generate("<ButtonRelease-1>", x=x, y=y)
        wait()
        shots.append(_shot(s))
        c.event_generate("<MouseWheel>", delta=-120, x=x, y=y)
        wait()
        shots.append(_shot(s))
        dx, dy = _movement(work.name)
        c.event_generate("<ButtonPress-2>", x=32, y=32)
        c.event_generate("<B2-Motion>", x=32+dx, y=32+dy)
        c.event_generate("<ButtonRelease-2>", x=32+dx, y=32+dy)
        wait()
        shots.append(_shot(s))
        lamp.save(folder / "canvas.json", dict(challenge=work.name, source_sha256=stream.digest(source),
                                             click=[x, y], selected=rid, wheel=-120, pan=[dx, dy], shots=shots))
    finally:
        app.close_window()


def collect(editor, work, folder):
    """Run in a new interpreter under the extracted product, never on the verifier."""
    check(HEX.fullmatch(work.name), "editor_challenge")
    folder.mkdir()
    sys.path.insert(0, str(editor))
    from game.editor.client import Client

    class BoundClient(Client):
        def request(self, *args, **kwargs):
            packet = super().request(*args, **kwargs)
            packet["request_id"] = work.name + "-" + packet["request_id"]
            return packet

    if lamp.WINDOWS:
        _workspace_base(work).mkdir()
    _viewport(editor, work, folder, BoundClient)
    sidecar = editor / lamp.ROOT / ("b3d-server.exe" if lamp.WINDOWS else "b3d-server")
    if sidecar.is_file():
        report = stream.run(editor, sidecar, journal=folder, work=_workspace_base(work), client_factory=BoundClient)
        lamp.save(folder / "stream.json", report)


def launch(package, work, root, env):
    python = package / "python/python.exe" if lamp.WINDOWS else Path(sys.executable)
    clean = dict(env, PYTHONUTF8="1")
    for k in ("PYTHONPATH", "PYTHONHOME", "B3D_BLENDER", "BLENDER_PATH"):
        clean.pop(k, None)
    if lamp.WINDOWS:
        clean["PATH"] = os.pathsep.join([str(python.parent), str(Path(os.environ["SystemRoot"])/"System32")])
    subprocess.run([python, "-B", Path(__file__).resolve(), package, work, root / EXTRA],
                   cwd=package, env=clean, check=True, timeout=450)


def _decode(raw):
    def unique(pairs):
        result = dict(pairs)
        check(len(result) == len(pairs), "editor_duplicate")
        return result
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: check(False, "editor_number"))


def _calls(raw, challenge, target):
    calls, pending = [], {}
    workspace = None
    for pos, line in enumerate(raw.splitlines()):
        row = _decode(line)
        if set(row) == {"request"}:
            q = row["request"]
            key = q["request_id"]
            workspace = workspace or q["workspace"]
            path = PureWindowsPath(workspace)
            parts = path.parts
            token = challenge[:8] if path.drive else challenge
            check(q["protocol"] == "1.0" and q["branch"] == "main" and q["workspace"] == workspace
                  and token in parts and parts[-1] == target and key not in pending
                  and re.fullmatch(challenge + "-gui_[a-f0-9]{32}", key), "editor_request")
            check(q.get("targets") == (None if q["operation"] == "game.editor.actions" else [target]),
                  "editor_target")
            pending[key] = dict(start=pos, op=q["operation"], params=q["parameters"], workspace=workspace)
            calls.append(pending[key])
        else:
            check(set(row) == {"response"}, "editor_journal")
            r = row["response"]
            call = pending[r["request_id"]]
            check("end" not in call and r["protocol"] == "1.0" and r["success"] is True, "editor_reply")
            call.update(end=pos, result=r["result"])
    check(calls and all("end" in c for c in calls), "editor_pending")
    return calls


def _single(call):
    item, = call["result"]["items"]
    return item


def _geometry(source, scene):
    """Cross-check the shipped lamp's indexed glTF against the CLI readback."""
    gltf = _decode(source)
    blob = base64.b64decode(gltf["buffers"][0]["uri"].split(",")[1], validate=True)

    def values(i, fmt):
        accessor = gltf["accessors"][i]
        view = gltf["bufferViews"][accessor["bufferView"]]
        offset = view["byteOffset"]
        return list(struct.iter_unpack(fmt, blob[offset:offset+view["byteLength"]]))

    vertices = {}
    for n, node in enumerate(gltf["nodes"]):
        rid = node["extras"]["b3d_id"]
        mesh = scene["meshes"][rid]
        primitive, = gltf["meshes"][node["mesh"]]["primitives"]
        pts = [[x, -z, y] for x, y, z in values(primitive["attributes"]["POSITION"], "<fff")]
        indices = [v for v, in values(primitive["indices"], "<I")]
        check(mesh["positions"] == pts and mesh["indices"] == indices, "editor_mesh")
        x, y, z = node["matrix"][12:15]
        if n == 0:
            origin = (x, y, z)
        else:
            x, y, z = x + origin[0], y + origin[1], z + origin[2]
        vertices[rid] = ([(a+x, b-z, c+y) for a,b,c in pts], indices)
    check(set(vertices) == set(scene["nodes"]), "editor_nodes")
    return vertices


def _project(geometry, shot):
    # Packaged Studio oblique projection, including sub-pixel face culling.
    w, h = shot["size"]
    cx, cy, cz = shot["camera"]
    scale = shot["scale"]
    def xy(x, y, z):
        dx, dy, dz = x-cx, y-cy, z-cz
        return [w/2 + (math.sqrt(.75)*dx + .5*dy)*scale,
                (h+24)/2 - ((-.5*dx + math.sqrt(.75)*dy)*.40673664 + .91354546*dz)*scale]
    def key(rid, coords):
        return rid, tuple(round(v, 5) for v in coords)
    expected, actual = Counter(), Counter()
    for rid, (vertices, indices) in geometry.items():
        pts = [xy(*v) for v in vertices]
        for i in range(0, len(indices), 3):
            a, b, c = [pts[j] for j in indices[i:i+3]]
            cross = (a[0]-b[0])*(c[1]-b[1]) - (a[1]-b[1])*(c[0]-b[0])
            if abs(cross) >= .1 and max(a[1], b[1], c[1]) >= 24 and min(a[1], b[1], c[1]) <= h:
                expected[key(rid, a+b+c)] += 1
    for rid, fill, coords in shot["faces"]:
        check(re.fullmatch("#[0-9a-f]{6}", fill) and len(coords) == 6, "editor_polygon")
        actual[key(rid, coords)] += 1
    check(actual == expected and {k[0] for k in actual} == set(geometry), "editor_projection")


def _check_viewport(data, challenge, source):
    actions, imported, attached = _calls(data["viewport.jsonl"], challenge, WORLD)
    scene_call, = _calls(data["standalone.jsonl"], challenge, WORLD)
    scene, asset, session = map(_single, (scene_call, imported, attached))
    check([c["op"] for c in (actions, imported, attached, scene_call)] ==
          ["game.editor.actions", "game.asset.import", "game.editor.attach", "game.editor.scene"]
          and scene_call["workspace"] == imported["workspace"] and attached["params"] == {"panel":"level"}
          and imported["params"]["format"] == "gltf" and asset["asset_id"] == WORLD
          and asset["revision"] == session["revision"] == scene["revision"] == scene["asset_revision"]
          and scene["world_id"] == session["world_id"] == WORLD
          and session["panel"] == "level", "editor_viewport_session")
    canvas = _decode(data["canvas.json"])
    dx, dy = _movement(challenge)
    check(canvas["challenge"] == challenge and canvas["pan"] == [dx,dy] and canvas["wheel"] == -120
          and asset["original_digest"] == canvas["source_sha256"] == lamp.digest(source), "editor_input")
    a,b,c,d = canvas["shots"]
    rid, (x,y) = canvas["selected"], canvas["click"]
    w,h = a["size"]
    check(w >= 160 and h >= 120 and 0 <= x < w and 0 <= y < h and a["selection"] != rid
          and b["selection"] == c["selection"] == d["selection"] == rid
          and a["frame"] < b["frame"] < c["frame"] < d["frame"]
          and a["camera"] == b["camera"] == c["camera"]
          and a["scale"] == b["scale"] > 0 and c["scale"] == d["scale"]
          and math.isclose(c["scale"], b["scale"]/1.2), "editor_interaction")
    tx, ty, tz = (u-v for u,v in zip(d["camera"], c["camera"]))
    check(math.isclose(-(.5*ty + math.sqrt(.75)*tx)*d["scale"], dx)
          and math.isclose((-.5*tx + math.sqrt(.75)*ty)*.40673664*d["scale"], dy)
          and tz == 0, "editor_pan")
    geometry = _geometry(source, scene)
    for shot in (a,b,c,d):
        check(shot["mapped"] is True and shot["size"] == [w,h] and shot["world"] == WORLD
              and shot["mode"] == "scene", "editor_mapping")
        _project(geometry, shot)
    def selected(shot):
        return [(color, pts) for name, color, pts in shot["faces"] if name == rid]
    check(selected(a) != selected(b) and any(
        round(sum(pts[::2])/3) == x and round(sum(pts[1::2])/3) == y for _, pts in selected(a)
    ), "editor_hit")


def _check_stream(data, challenge, host, server, handshake):
    report = _decode(data["stream.json"])
    stream.verify(report, host, server, handshake)
    actions, *calls = _calls(data["stream.jsonl"], challenge, "island")
    check(actions["op"] == "game.editor.actions" and any(
        row["operation"] == "game.net.stream" for row in actions["result"]["items"]), "editor_actions")
    start, stop = calls[0], calls[-1]
    first, last = _single(start), _single(stop)
    initial = start["result"]
    epoch = initial["authority_epoch"]
    check(start["op"] == "game.net.start" and start["params"] == {"listen":"127.0.0.1:0"}
          and re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", initial["endpoint"])
          and epoch and initial["server_pid"] > 0 and first["handshake"] == handshake
          and first["ready"] is True and first["tick"] == 0
          and stop["op"] == "game.net.stop" and stop["params"] == {}
          and HEX.fullmatch(last["checkpoint"]) and last["tick"] == 3, "editor_authority")
    for call in calls:
        result, item = call["result"], _single(call)
        check(all(result[k] == initial[k] for k in ("authority_epoch","endpoint","server_pid"))
              and result["shutdown"] is (call is stop) and item["authority_epoch"] == epoch
              and item["world_id"] == item["instance_id"] == "island", "editor_epoch")
    middle = calls[1:-1]
    step, = [c for c in middle if c["op"] == "game.net.step"]
    check(step["params"] == {"ticks":3} and _single(step)["tick"] == 3, "editor_step")
    assigned = {step["start"]}
    connections = set()
    for role, caller in (("player","p1"), ("spectator","viewer")):
        group = [c for c in middle if c["params"].get("caller") == caller]
        assigned.update(c["start"] for c in group)
        join, = [c for c in group if c["op"] == "game.net.join"]
        joined = _single(join)
        cid = joined["connection_id"]
        check(join["params"] == {"role":role, "caller":caller} and joined["ready"] is True
              and joined["role"] == role and joined["handshake"] == handshake and joined["tick"] == 0
              and cid and cid not in connections, "editor_join")
        connections.add(cid)
        peer = dict(caller=caller, connection_id=cid, authority_epoch=epoch)
        subscription, = [c for c in group if c["op"] == "game.net.stream"]
        sync, = [c for c in group if c["op"] == "game.net.inspect" and c["params"].get("resync")]
        checks = [c for c in group if c not in (join, subscription, sync)]
        check(subscription["params"] == dict(peer, ticks=3) and sync["params"] == dict(peer, resync=True)
              and checks and all(c["op"] == "game.net.inspect" and c["params"] == dict(peer,fields=["streaming"])
                                 and join["end"] < c["start"] < c["end"] < step["start"] for c in checks)
              and _single(checks[-1])["streaming"] is True
              and start["end"] < join["start"] < join["end"] < subscription["start"]
              < checks[-1]["end"] < step["start"] < subscription["end"] < sync["start"]
              < sync["end"] < stop["start"], "editor_live")
        live, view = _single(subscription), _single(sync)
        check(live["connection_id"] == cid and live["role"] == role and live["subscribed"] is True
              and live["last_tick"] == live["frames"] == view["tick"] == 3
              and view["handshake"] == handshake and live["view"] == view["packet"]["snapshot"]
              and view["packet"]["tick"] == 3 and len(live["samples"]) == 3, "editor_view")
        for tick, sample in enumerate(live["samples"], 1):
            check(sample["tick"] == sample["applied_tick"] == sample["due_tick"] == tick
                  and HEX.fullmatch(sample["server_digest"])
                  and sample["server_digest"] == sample["applied_digest"], "editor_replication")
        check(live["samples"][-1]["server_digest"] == view["packet"]["visible_digest"]
              == report["subscriptions"][role]["visible_digest"], "editor_resync")
    check(len(assigned) == len(middle), "editor_extra_call")


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def verify(root, index_path, request, host):
    """Recompute evidence from signed bytes. Never import or launch a returned product."""
    folder = root / EXTRA
    if not folder.exists():
        return dict(interactive_editor_viewport=False, independent_editor_stream=False, evidence_sha256=None)
    try:
        platform, challenge = request["platform"], request["challenge"]
        check(HEX.fullmatch(challenge) and platform in lamp.ROUTES and request["mode"] == "editor", "editor_scope")
        pinned = lamp.kit.pinned(index_path, request["index_sha256"])
        index = _decode(pinned)
        check(index["release_id"] == request["release_id"] and (root/"index.json").read_bytes() == pinned,
              "editor_index")
        files, _, artifact = lamp.kit.read_editor(index_path, index, platform)
        check(artifact == request["artifact_id"] and (root/"manifest.json").read_bytes() == files["manifest.json"],
              "editor_artifact")
        server = lamp.ROOT + ("b3d-server.exe" if platform == "windows-x64" else "b3d-server")
        names = {"viewport.jsonl", "standalone.jsonl", "canvas.json"}
        if server in files:
            names.update(("stream.json", "stream.jsonl"))
        check(not folder.is_symlink() and {f.name for f in folder.iterdir()} == names, "editor_inventory")
        data = {}
        for name in names:
            f = folder / name
            check(f.is_file() and not f.is_symlink() and f.stat().st_size <= 16*1024**2, "editor_file")
            data[name] = f.read_bytes()
        _check_viewport(data, challenge, files["game/editor/street_lamp.gltf"])
        if server in files:
            _check_stream(data, challenge, lamp.digest(files[lamp.ROOT+"b3d-game.exe"]),
                          lamp.digest(files[server]), index["compatibility"]["network"])
        # The surrounding controller separately verifies the registered host, signatures,
        # complete lamp captures, GPU inventory and the matching dedicated server product.
        hardware = all(lamp.device_info(lamp.load(root/"gpu"/backend/"before.json")["renderer"],
                                        backend)["hardware"] is True for backend in lamp.ROUTES[platform])
        eligible = (host["shared_host"] is not True and host["environment"] != "wsl"
                    and "microsoft" not in host["os"]["kernel"].lower() and hardware)
        return dict(interactive_editor_viewport=eligible, independent_editor_stream=eligible and server in files,
                    evidence_sha256=_digest({EXTRA+"/"+k:lamp.digest(v) for k,v in data.items()}))
    except (KeyError, TypeError, IndexError, OSError, AttributeError, OverflowError, struct.error) as exc:
        raise ValueError("editor_evidence") from exc


if __name__ == "__main__":
    collect(*(Path(p).resolve() for p in sys.argv[1:]))
