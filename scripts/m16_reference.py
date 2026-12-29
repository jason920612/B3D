"""M16 原生快照、參考影像、檢查點、比較與隔離實測。"""
import argparse
import json
import platform
import subprocess
import tempfile
import uuid
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/m16"))
    parser.add_argument("--lighting", action="store_true", help="驗證同時建置 lighting 模組時的 M11 降級")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    root = Path(tempfile.mkdtemp(dir=args.out, prefix="reference-")).resolve()
    report = {"platform": platform.platform(), "exe": str(args.exe.resolve()), "calls": []}

    def call(op, params, targets=None):
        request = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation="game." + op, parameters=params)
        if targets:
            request["targets"] = targets
        done = subprocess.run([args.exe, "--root", root], input=(json.dumps(request) + "\n").encode(),
                              capture_output=True, check=False)
        result = json.loads(done.stdout)
        report["calls"].append({"request": request, "response": result})
        (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        assert result["success"], result
        return result["result"]

    def image(op, params):
        frames = call("render." + op, params)["items"][0]["frames"]
        return frames[0]["artifact"], json.loads(Path(frames[0]["artifact"]).read_bytes())

    scene = {"camera": {"position": [0, 0, 2], "target": [0, 0, 0], "up": [0, 1, 0], "fov_y_deg": 45},
             "triangles": [{"a": [-10, -10, 0], "b": [10, -10, 0], "c": [0, 10, 0],
                            "entity_id": "wall", "primitive_id": 0, "material": {"base_color": [.5] * 3}}],
             "lights": [{"kind": "directional", "direction": [0, 0, -1], "intensity": 100, "color": [1] * 3}]}
    params = dict(scene=scene, width=2, height=2, seed=7)
    candidate, _ = image("stream", dict(params, temporal={"gi": False, "jitter": False}))
    low, _ = image("reference", dict(params, spp=4))

    def compare(a, b):
        return call("render.compare", dict(candidate_artifact=a, reference_artifact=b, relative_limit=.001))

    assert "pass" not in compare(candidate, low)
    job = dict(params, spp=1024, max_depth=2, convergence=True)
    ref, data = image("reference", job)
    assert data["convergence"]["converged"], data
    assert all(abs(c - 15.9154943) < .001 for rgb in data["rgb"] for c in rgb), data
    result = compare(candidate, ref)
    assert result["pass"], result
    _, resumed = image("reference", job)
    assert resumed["convergence"]["reused"] == 24 and resumed["rgb"] == data["rgb"]
    scene["camera"]["position"][0] = .5
    moved, _ = image("stream", params)
    assert "pass" not in compare(moved, ref)
    worlds = ["coast", "city"]
    created = call("runtime.create", {"fixture": "counter", "seed": 7}, worlds)["items"]
    views = [dict(world_id=w, instance_id=item["instance_id"], tick=0, camera_id="main")
             for w, item in zip(worlds, created)]
    ids = [v["instance_id"] for v in views]
    before = call("runtime.inspect", {"include": ["state", "events"]}, ids)["items"]
    both = dict(views=views, width=8, height=6, seed=7)
    streams = call("render.stream", dict(both, camera_path=[{}, {"cut": True}]))["items"]
    refs = call("render.reference", dict(both, spp=2))["items"]
    assert len(streams) == len(refs) == 2
    for stream, reference in zip(streams, refs):
        first, cut = stream["frames"]
        assert not any(json.loads(Path(cut["artifact"]).read_bytes())["history_weight"])
        assert compare(first["artifact"], reference["frames"][0]["artifact"])["reasons"] == ["unconverged"]
    stressed = dict(both, budgets={"geometry_bytes": 1})
    for stream, reference in zip(call("render.stream", stressed, worlds)["items"], refs):
        frame = stream["frames"][0]
        assert frame["paging"]["level"] == 5
        if args.lighting:
            assert frame["paging"]["actual_profile"] == "m11", frame
            diagnostic = compare(frame["paging"]["manifest_path"], reference["frames"][0]["artifact"])
            assert "source" in diagnostic["reasons"] and "pass" not in diagnostic
        else:
            assert frame["paging"]["actual_profile"] in ("direct_only", "m11")
    after = call("runtime.inspect", {"include": ["state", "events"]}, ids)["items"]
    for old, new in zip(before, after):
        for key in ("state", "events", "tick"):
            assert old[key] == new[key]
    print(root / "report.json")


if __name__ == "__main__":
    main()
