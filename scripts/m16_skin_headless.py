"""以同一批 M16-P02 輸入核對 Linux 無視窗骨架輸出及圖形通道拒絕。"""
import argparse
import json
import math
from pathlib import Path, PurePosixPath
import subprocess
import uuid

from m16_skin_shadow import CHANNELS, DXR, TICKS, WORLDS, character, check, digest, encode, sail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=PurePosixPath, required=True, help="Linux b3d-game 絕對路徑")
    parser.add_argument("--wsl", help="由 Windows 執行時指定發行版，例如 Ubuntu")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    check(args.exe.is_absolute(), "Linux executable path must be absolute")
    args.output.mkdir(parents=True)
    prefix = ["wsl.exe", "-d", args.wsl, "--exec"] if args.wsl else []

    def linux(*argv):
        return subprocess.check_output(prefix + list(argv), timeout=30).decode().strip()

    exe = str(args.exe)
    libs = linux("ldd", exe)
    (args.output / "dependencies.txt").write_text(libs+"\n", encoding="utf8")
    check(not any(name in libs.lower() for name in ("libvulkan", "libgl.", "libsdl", "libx11", "libwayland")),
          "Unexpected graphics dependency")
    report = dict(case="M16-P02", passed=False, platform=linux("uname", "-srm"), executable=exe,
                  sha256=linux("sha256sum", exe).split()[0], runs={})
    for name, spec in (("sail", sail()), ("signalman", character())):
        out = args.output / name
        out.mkdir()
        root = linux("mktemp", "-d", "/tmp/b3d-m16-test-XXXXXXXX")
        receipts, samples = [], {}

        def call(op, params, targets=WORLDS, rejected=False):
            request = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game.animation."+op,
                           targets=list(targets), parameters=params)
            path = out / f"{len(receipts):02}-{op}"
            raw = encode(request)
            path.with_suffix(".request.json").write_bytes(raw)
            result = subprocess.run(prefix+[exe, "--root", root], input=raw, capture_output=True, timeout=90)
            path.with_suffix(".reply.json").write_bytes(result.stdout)
            if result.stderr:
                path.with_suffix(".stderr").write_bytes(result.stderr)
            reply = json.loads(result.stdout)
            check(reply["request_id"] == request["request_id"], str(path))
            receipts.append(dict(operation=op, targets=list(targets), exit=result.returncode,
                                 request_sha256=digest(raw), reply_sha256=digest(result.stdout)))
            if rejected:
                check(result.returncode != 0 and not reply["success"]
                      and reply["error"]["code"] == "CAPABILITY_UNAVAILABLE", str(reply)[:800])
                receipts[-1]["rejected"] = reply["error"]["code"]
                return
            check(result.returncode == 0 and reply["success"], str(reply)[:800])
            rows = reply["result"]["items"]
            check([item["target"] for item in rows] == list(targets)
                  and all(item["status"] != "failed" for item in rows), str(path))
            return rows

        graph = call("compile", spec, ["rig"])[0]["graph_digest"]
        for i, world in enumerate(WORLDS):
            call("play", dict(tick=0, action="start", graph_digest=graph, entity_ids=["actor"],
                              inputs=dict(loop=False, clip_index=i)), [world])
        count = len(spec["skeleton_ref"]["vertices"])
        for tick in TICKS:
            params = dict(tick=tick, entity_ids=["actor"], channels=CHANNELS)
            for item in call("inspect", params):
                actor = item["actors"]["actor"]
                pose = actor["pose"]
                key = f"{item['target']}-{tick}"
                check(actor["graph_digest"] == graph and item["tick"] == tick
                      and len(pose["vertices"]) == count and all(math.isfinite(v)
                      for p in pose["vertices"] for v in p), key)
                samples[key] = dict(pose_sha256=digest(encode({k: pose[k] for k in CHANNELS})),
                                    sockets=pose["sockets"], playback=actor["playback_id"])
        check(len({row["pose_sha256"] for row in samples.values()}) == len(TICKS)*len(WORLDS), name)
        for world in WORLDS:
            call("inspect", dict(params, channels=[DXR]), [world], rejected=True)
        for item in call("inspect", params):
            pose = item["actors"]["actor"]["pose"]
            key = f"{item['target']}-{TICKS[-1]}"
            check(samples[key]["pose_sha256"] == digest(encode({k: pose[k] for k in CHANNELS})),
                  "DXR rejection changed "+key)
        report["runs"][name] = dict(root=root, graph_digest=graph, vertices=count,
                                    samples=samples, receipts=receipts)
    report["passed"] = True
    path = args.output / "report.json"
    path.write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(path)


if __name__ == "__main__":
    main()
