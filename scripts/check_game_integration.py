"""Exercise gameplay, cross-backend observation, branch restore and snapshot isolation."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / ".runtime/game/build"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(binary, folder):
    data = folder / "workspace"
    def call(op, targets, **parameters):
        req = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation="game." + op,
                   workspace="integration", branch="main", targets=targets, parameters=parameters)
        proc = subprocess.run([binary, "--root", data], input=json.dumps(req) + "\n",
                              capture_output=True, encoding="utf8", timeout=600)
        out = json.loads(proc.stdout)
        with (folder / "requests.jsonl").open("a", encoding="utf8") as file:
            print(json.dumps(dict(req=req, reply=out, code=proc.returncode)), file=file)
        require(proc.returncode == 0 and out.get("success"), f"{op}: {str(out.get('error'))[:650]}")
        return out["result"]

    def capture(session, backend):
        view = {k: session[k] for k in ("world_id", "instance_id", "tick")}
        view["camera_id"] = "main"
        result = call("render.capture", [session["world_id"]], views=[view], width=640, height=360,
                      shading="preview", backend=backend, allow_degraded=True,
                      planes=["color","instance_id","depth_m"])
        m = result["items"][0]["manifest"]
        require(all(loss["channel"] == "roughness" for loss in m["degraded"]),
                "Unexpected material conversion")
        require(m["tick"] == session["tick"] and m["instance_id"] == session["instance_id"],
                "Capture refers to a different instance")
        ids = None
        for key, artifact in m["planes"].items():
            content = (data / artifact["path"]).read_bytes()
            require(hashlib.sha256(content).hexdigest() == artifact["digest"], "Artifact changed")
            if key == "instance_id":
                ids = memoryview(content).cast("I")
        require(ids is not None and max(ids) <= len(m["mapping"]) and len(set(ids)) > 2,
                "Expected multiple visible entities")
        return m

    a, b = call("play.start", ["coast", "harbor"], scenario_id="island.relight",
                manifest_digest="builtin", mode="headless", seed=17)["items"]
    require(a["instance_id"] != b["instance_id"] and a["tick"] == b["tick"] == 0, "Start")
    target = [a["instance_id"]]
    original = call("play.save", target)
    first = capture(a, "vulkan")
    second = capture(a, "d3d12")
    require(first["snapshot_digest"] == second["snapshot_digest"], "Capture mutated snapshot")
    require(first["asset_digest"] == second["asset_digest"], "Backend geometry mismatch")
    require(first["mapping"] == second["mapping"], "Backend mapping mismatch")
    require(call("play.save", target)["digest"] == original["digest"], "Observation changed state")
    advanced = call("play.step", target, ticks=5, expected_tick=0)
    require(advanced["tick"] == 5, "Unexpected advance")
    copy = call("play.restore", [original["snapshot_id"]], mode="headless")
    require(copy["tick"] == 0 and copy["instance_id"] not in [a["instance_id"], b["instance_id"]], "Bad fork")
    other = call("play.save", [b["instance_id"]])
    require(other["tick"] == 0, "World leaked")
    for s in (a,b,copy):
        call("play.stop", [s["instance_id"]])
    return {"passed": True, "executable": str(binary),
            "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "worlds":[a,b], "fork":copy["instance_id"], "tick":advanced["tick"],
            "snapshot":first["snapshot_digest"],
            "views":[str(data / x["planes"]["color"]["path"]) for x in [first,second]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=BUILD / "b3d-game.exe")
    args = parser.parse_args()
    dest = Path(tempfile.mkdtemp(prefix="journey-",dir=ROOT / ".runtime/game"))
    print(dest, flush=True)
    report = run(args.exe.resolve(), dest)
    (dest/"report.json").write_text(json.dumps(report,indent=2),encoding="utf8")
    print(json.dumps(report))
