"""Verify the editor's native host against the committed M12/M16 dual-view fixture."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_stream(exe: Path, output: Path) -> dict:
    """Exercise the packaged executable, keeping absolute paths in private logs only."""
    exe = exe.resolve(strict=True)
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    driver = Path(__file__).resolve().with_name("m12_rebase.py")
    before = sha256(exe.read_bytes()).hexdigest()
    result = subprocess.run(
        [sys.executable, "-I", "-B", driver, "--exe", exe, "--out", output],
        cwd=exe.parent, capture_output=True, timeout=900,
    )
    (output / "rebase.stdout").write_bytes(result.stdout)
    (output / "rebase.stderr").write_bytes(result.stderr)
    require(not result.returncode, f"Dual-view acceptance failed. See {output / 'rebase.stderr'}")
    root, = output.glob("rebase-*")
    report = json.loads((root / "report.json").read_bytes())
    require(report["exe_sha256"] == before == sha256(exe.read_bytes()).hexdigest(), "host changed")
    require(report["backend"] == "cpu_bvh" and report["snapshot_and_events_unchanged"]
            and report["invalid_origin_isolated"], "snapshot isolation")
    require(report["inline_probe_count"] == 16 and report["inline_point_light_delta"] < 1e-6,
            "probe or light regression")
    near = report["near_blocker"]
    require(near["height_m"] == 2. ** -49 and min(near["unblocked"]) > 0 and near["blocked"] == [0] * 3,
            "near blocker regression")

    # The driver compares every pixel with a control. Also check the identity
    # and full contents of the specific committed frames used in those comparisons.
    pairs = []
    with (root / "calls.jsonl").open(encoding="utf-8") as log:
        for line in log:
            record = json.loads(line)
            request = record["request"]
            views = request["parameters"].get("views", [])
            if request["operation"] == "game.render.stream" and len(views) == 2 and all(
                    "rebase" in view for view in views):
                pairs.append(record["reply"]["result"]["items"])
    require(len(pairs) == 3 and len(report["runs"]) == 6, "missing committed pair")
    locked = {}
    for index, (base, pair) in enumerate(zip((0, -3906250, 3906250), pairs, strict=True)):
        for eye, (world, item) in enumerate(zip(("coast", "city"), pair, strict=True)):
            run = report["runs"][2 * index + eye]
            view = item["view"]
            require(view["world_id"] == run["world"] == world and view["tick"] == 0
                    and view["snapshot_digest"] and run["rebase"]["source_cell"] == [str(base), "0", "0"],
                    "wrong snapshot or grid")
            identity = (view["instance_id"], view["snapshot_digest"])
            require(locked.setdefault(world, identity) == identity, "snapshot drift")
            require(len(item["frames"]) == 8, "wrong frame count")
            for frame, summary in zip(item["frames"], run["frames"], strict=True):
                artifact = Path(frame["artifact"]).resolve(strict=True)
                require(artifact.parent == root / "advanced/images", "unexpected frame location")
                raw = artifact.read_bytes()
                digest = sha256(raw).hexdigest()
                require(artifact.name == digest + ".json", "frame digest mismatch")
                data = json.loads(raw)
                require(data["metadata"]["view"] == view and data["kind"] == "stream",
                        "frame not bound to requested snapshot")
                require(all(len(data[k]) == 32 * 24 for k in
                            ("rgb", "depth", "entity_id", "motion_valid", "history_weight")),
                        "incomplete image plane")
                summary["artifact_sha256"] = digest
    require(locked["coast"][0] != locked["city"][0], "expected separate committed instances")
    report.update(committed_frames=48, snapshots={w: v[1] for w, v in locked.items()},
                  driver_sha256=sha256(driver.read_bytes()).hexdigest())
    return report
