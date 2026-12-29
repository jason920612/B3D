"""M11 D3D12 光度與材質校正。直接核對硬體讀回和獨立參照，保留可重現的完整結果。"""
import argparse
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path
import subprocess
import uuid


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def close(rgb, expected, limit):
    require(len(rgb) == len(expected) == 3 and all(abs(x - y) <= limit for x, y in zip(rgb, expected)),
            (rgb, expected, limit))


def validate(m):
    device = m["optics_gpu"]
    require(device["backend"] == "d3d12" and not device["software"] and device["dispatches"] > 0, device)
    require(not device["debug"] or device["validation_errors"] == 0, device)
    a, b = m["A01"], m["A02"]
    cases = {("point", d, t) for d in (1, 2, 4) for t in (0, 60)}
    cases |= {(k, d, 0) for k in ("directional", "disk") for d in (1, 2)}
    expected = set(product(cases, ((1, 1, 1), (1, 0, 0)), (.18, .5)))
    for row in a["rows"]:
        kind, d, t = row["kind"], row["distance_m"], row["incidence_deg"]
        c, rho = tuple(row["color"]), row["albedo"]
        expected.remove(((kind, d, t), c, rho))
        lux = {"point": 100 * math.cos(math.radians(t)) / d**2, "directional": 100, "disk": 50 * math.pi}[kind]
        y = sum(x * w for x, w in zip(c, (.212639, .715169, .072192)))
        gpu = row["gpu"]
        close(gpu["illuminance_rgb"], [x * lux / y for x in c], .01 * lux)
        close(gpu["card_rgb"], [x * lux * rho / (math.pi * y) for x in c], .01 * lux * rho / math.pi)
        require(abs(gpu["illuminance_lx"] / lux - 1) <= .01 and
                abs(gpu["luminance_cd_m2"] / (rho * lux / math.pi) - 1) <= .01, row)
    require(not expected and a["passed"] and a["gpu"]["passed"], "photometry")
    require(b["converged"] and b["max_refinement_delta"] <= .0005, "reference did not converge")
    expected = set(product((.1, .5, 1), (0, .5, 1), (0, 60, 85)))
    for row in b["rows"]:
        expected.remove((row["alpha"], row["metallic"], row["angle_deg"]))
        gpu = row["gpu"]
        for key in ("specular", "diffuse", "rgb"):
            close(gpu[key], row["reference_" + key], .005)
        require(all(0 <= x <= 1.005 for x in gpu["rgb"]), row)
        close(gpu["rgb"], [s + d for s, d in zip(gpu["specular"], gpu["diffuse"])], .00001)
    require(not expected and b["passed"] and b["gpu"]["passed"], "furnace")
    controls = {("lambert", x) for x in (0, .5, 1)} | {("mirror", x) for x in (0, 60, 85)}
    for row in b["controls"]:
        gpu = row["gpu"]
        controls.remove((row["model"], row.get("rho", row.get("angle_deg"))))
        if row["model"] == "lambert":
            close(gpu["rgb"], [row["rho"]] * 3, .005)
        else:
            theta = math.radians(row["angle_deg"])
            close(gpu["reflected"], [-math.sin(theta), 0, math.cos(theta)], .0001)
            require(abs(gpu["measured"] - 1) <= .005, row)
    expected = set(product((1, 1.5), (0, 40, 43)))
    for row in b["interfaces"]:
        expected.remove((row["from"], row["angle_deg"]))
        gpu = row["gpu"]
        sine = row["from"] / row["to"] * math.sin(math.radians(row["angle_deg"]))
        require(gpu["tir"] == (sine >= 1) and abs(gpu["R"] + gpu["T"] - 1) <= .0001, row)
        if sine >= 1:
            require(gpu["T"] == 0 and not any(gpu["direction"]), row)
        else:
            require(gpu["T"] > 0 and abs(gpu["transmitted_deg"] - math.degrees(math.asin(sine))) <= .01, row)
            if not sine:
                require(abs(gpu["R"] - .04) <= .0001 and abs(gpu["T"] - .96) <= .0001, row)
    require(not expected and not controls, "missing controls or interfaces")


def run(exe, root, debug, adapter):
    root.mkdir(parents=True, exist_ok=False)
    args = dict(fixtures=["photometry", "furnace"], optics_backend="d3d12", debug=debug)
    if adapter:
        args["adapter_id"] = adapter

    def invoke(params):
        req = dict(protocol="1.0", request_id="game_" + uuid.uuid4().hex,
                   operation="game.lighting.validate", parameters=params)
        proc = subprocess.run([exe, "--root", root], input=json.dumps(req) + "\n", text=True,
                              encoding="utf8", capture_output=True, timeout=180)
        require(proc.stdout, proc.stderr)
        reply = json.loads(proc.stdout)
        (root / (req["request_id"] + ".json")).write_text(json.dumps([req, reply], indent=2), encoding="utf8")
        return reply

    response = invoke(args)
    require(response["success"], response.get("error"))
    m = response["result"]["measurements"]
    validate(m)
    require(not adapter or m["optics_gpu"]["adapter_id"] == adapter, "adapter mismatch")
    point = dict(id="lamp", kind="point", position=[0, 0, 1], intensity=100)
    errors = {}
    for name, bad, code in [
        ("missing_unit", dict(args, lighting={"lights": [point]}), "INVALID_ARGUMENT"),
        ("black", dict(args, lighting={"lights": [dict(point, unit="cd", color=[0, 0, 0])]}), "LIGHTING_INVALID"),
        ("absent_adapter", dict(args, adapter_id="invalid-calibration-adapter"), "CAPABILITY_UNAVAILABLE")
    ]:
        reply = invoke(bad)
        require(not reply["success"] and reply["error"]["code"] == code, reply)
        errors[name] = code
    summary = dict(executable_sha256=sha256(exe.read_bytes()).hexdigest(), parameters=args, rejected=errors,
                   measurements=m)
    (root / "optics.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    print(root, m["optics_gpu"]["name"], m["A01"]["gpu"], m["A02"]["gpu"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--root", type=Path, default=Path(".runtime/m11") / ("optics-" + uuid.uuid4().hex))
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--adapter")
    options = parser.parse_args()
    run(options.exe.resolve(strict=True), options.root.resolve(), options.debug, options.adapter)
