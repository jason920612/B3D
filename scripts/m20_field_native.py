"""Validate the native M20 player and server observations from one field session."""
from hashlib import sha256
import re
import struct
from pathlib import PureWindowsPath

from b3d import m20_evidence
from scripts.m20_readiness import BACKENDS, require


def read(root, name):
    return m20_evidence._parse((root/name).read_bytes(), name)


def finished(row, digest):
    state = row["observation"]
    require(row["tick"] == 5207 and state["returned"] is True and state["rewards"] == 1
            and state["stage"] == "completed" and row["digest"] == digest, "field_mission")


def saved(root, name, row):
    sections = read(root, name)["sections"]
    require(row["saved"] is True and sections["world"]["tick"] == row["tick"]
            and sections["simulation"]["instance_id"] == row["observation"]["instance_id"], "field_save")


def capture(path, record):
    size = path.stat().st_size
    require(54 < size <= 64 * 1024**2, "field_image_size")
    raw = path.read_bytes()
    width, height = struct.unpack_from("<ii", raw, 18)
    require(raw[:2] == b"BM" and struct.unpack_from("<I", raw, 2)[0] == size
            and struct.unpack_from("<II", raw, 10) == (54, 40)
            and struct.unpack_from("<HHI", raw, 26) == (1, 32, 0)
            and width == record["width"] > 0 and abs(height) == record["height"] > 0
            and size == 54 + 4 * width * abs(height)
            and raw[54:] != raw[54:58] * (width * abs(height)), "field_image")


def player(root, request, hashes, report):
    reference = read(root, "reference.json")
    mission = report["mission_digest"]
    require(re.fullmatch("[0-9a-f]{64}", mission) and reference["renderer"]["backend"] == "none"
            and reference["policy"]["status"] == "completed", "field_reference")
    finished(reference, mission)
    session = reference["instance_id"]
    require(session == reference["observation"]["instance_id"] and session, "field_instance")
    with (root/"route.jsonl").open("rb") as stream:
        initial = m20_evidence._parse(next(stream, b""), "route.jsonl")
        require(initial["initial"]["instance_id"] == session, "field_trace_instance")
        for tick in range(1, 5208):
            row = m20_evidence._parse(next(stream, b""), "route.jsonl")
            require(row["tick"] == tick and row["observation"]["instance_id"] == session, "field_trace_tick")
        require(not stream.read(1), "field_trace_length")
        finished(row, mission)
    partial = read(root, "partial.json")
    require(partial["tick"] == 300 and partial["policy"]["reason"] == "tick_budget", "field_partial")
    saved(root, "progress.save", partial)
    restored = read(root, "restored.json")
    finished(restored, mission)
    require(restored["loaded"] is True, "field_restore")
    routes = {}
    for backend in BACKENDS[request["platform"]]:
        run = read(root, backend + ".json")
        restored = read(root, backend + "-restore.json")
        finished(run, mission)
        finished(restored, mission)
        saved(root, backend + ".save", run)
        gfx = run["renderer"]
        dev, image = gfx["device"], gfx["capture"]
        name = backend + "-" + request["challenge"] + ".bmp"
        require(run["replayed"] is True and restored["loaded"] is True and gfx["frames"] > 1
                and not gfx["fallbacks"] and image["hud"] is True and name in hashes
                and image["sha256"] == hashes[name] and image["frame"] == 1
                and PureWindowsPath(image["path"]).name == name
                and gfx["backend"] == dev["backend"] == image["backend"] == backend
                and dev["available"] is True and not dev.get("validation_errors"), "field_capture")
        capture(root/name, image)
        api = dev["api"]
        if backend == "d3d12":
            require(api == "D3D12" and dev["software"] is False, "field_d3d12")
        else:
            require(re.fullmatch(r"\d+\.\d+(?:\.\d+)?", api) and
                    tuple(map(int, api.split(".")[:2])) >= (1, 3) and
                    type(dev["device_type"]) is int and dev["device_type"] in (1, 2)
                    and dev["software_adapter"] is False, "field_vulkan")
        routes[backend] = dict(hardware=True, api=api, device=dev["name"])
    return routes, session


def server(root, request, report, index):
    require(report["server_ticks"] == [12, 0], "field_server_ticks")
    modules = (root/"server-modules.txt").read_text(encoding="utf8").strip()
    expected = "kernel32.dll" if request["platform"] == "windows-x64" else "libc.so.6"
    require(expected in {PureWindowsPath(row).name.lower() for row in modules.splitlines()},
            "field_module_trace")
    require(modules and not re.search(r"(?:^|[/\\])(lib(?:X11|wayland|SDL|asound|pulse|vulkan|GL\.)|"
                                      r"d3d\d|dxgi|vulkan|SDL|mmdevapi|xaudio|audioses)", modules, re.I | re.M),
            "field_server_modules")
    epoch = pid = None
    for action in ("start", "mismatch", "join", "step", "inspect", "stop"):
        query = read(root, action + ".request")
        reply = read(root, action + ".json")
        operation = "join" if action == "mismatch" else action
        targets = ["island", "control"] if action in ("start", "inspect", "stop") else ["island"]
        require(query["operation"] == "game.net." + operation and query["targets"] == targets
                and (action != "step" or query["parameters"]["ticks"] == 12) and
                reply["request_id"] == query["request_id"] == "host-" + action + "-" + request["challenge"]
                and reply["success"] is (action != "mismatch"), "field_challenge_response")
        if action == "mismatch":
            require(reply["error"]["code"] == "REVISION_CONFLICT"
                    and query["parameters"]["handshake"]["simulation_digest"] == "wrong", "field_mismatch")
            continue
        result = reply["result"]
        if action == "start":
            epoch, pid = result["authority_epoch"], result["server_pid"]
        require(epoch and pid and result["authority_epoch"] == epoch and result["server_pid"] == pid,
                "field_server_session")
        require([i["instance_id"] for i in result["items"]] == targets
                and all(i["authority_epoch"] == epoch for i in result["items"]), "field_server_targets")
        if action in ("start", "join", "inspect"):
            require(all(i["handshake"] == index["compatibility"]["network"] for i in result["items"]),
                    "field_server_handshake")
        if action == "join":
            require(result["items"][0]["ready"] is True, "field_join")
        if action == "inspect":
            require([(i["instance_id"], i["tick"], i["active_players"]) for i in result["items"]]
                    == [("island", 12, 1), ("control", 0, 0)], "field_worlds")
        if action == "stop":
            require(result["shutdown"] is True, "field_stop")
    return {}, epoch


def command_trace(root, request):
    win = request["platform"] == "windows-x64"
    mode = request["mode"]
    executable = f'"b3d-{mode}.exe"' if win else f"b3d-{mode}"
    if mode == "server":
        commands = [f"--root ../authority --request => {code}" for code in (0, 5, 0, 0, 0, 0)]
    else:
        commands = ["--capabilities => 0", "--headless --trace route.jsonl --ticks 36000 => 0",
                    "--headless --ticks 300 --save progress.save => 1",
                    "--headless --load progress.save --ticks 36000 => 0"]
        for api in BACKENDS[request["platform"]]:
            commands += [f"--backend {api} --capture {api}-{request['challenge']}.bmp "
                         f"--replay route.jsonl --save {api}.save => 0",
                         f"--headless --load {api}.save --ticks 36000 => 0"]
    observed = (root/"commands.txt").read_text(encoding="utf8").splitlines()
    require(observed == [executable + " " + args for args in commands], "field_commands")


def inspect(root, request, hashes, index):
    mode, platform = request["mode"], request["platform"]
    report = read(root, "report.json")
    require(report["schema"] == "b3d.host.1" and report["passed"] is True and report["stage"] == "done"
            and report["clean_host_verified"] is False and report["graphics"] is (mode == "player")
            and all(report[k] == request[k] for k in ("mode", "platform", "release_id", "index_sha256")),
            "field_host_report")
    name = mode + "-manifest.json"
    manifest = read(root, name)
    handshake = index["compatibility"]["network"]
    require(set(handshake) == {"network_version", "physics_profile", "schema_digest", "action_digest",
                               "simulation_digest", "tick_rate"} and manifest["network"] == handshake,
            "field_network")
    require(hashes["index.json"] == request["index_sha256"] and hashes[name] == request["manifest_digest"]
            and manifest["build_id"] == request["build_id"] and manifest["product"] == mode
            and manifest["platform"] == platform, "field_manifest")
    files = {row["path"]: row["sha256"] for row in manifest["files"]}
    binaries = m20_evidence._sum_list((root/"binaries.txt").read_bytes(), "binaries.txt")
    suffix = ".exe" if platform == "windows-x64" else ""
    for role in (("player", "client") if mode == "player" else ("server",)):
        path = "b3d-" + role + suffix
        require(binaries[path] == files[path], "field_binary")
    require((root/"os.txt").stat().st_size, "field_os")
    command_trace(root, request)
    if mode == "player":
        routes, session = player(root, request, hashes, report)
    else:
        routes, session = server(root, request, report, index)
    return routes, sha256(session.encode()).hexdigest()
