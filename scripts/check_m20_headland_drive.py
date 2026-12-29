"""Compare an unmodified Seawall in-car save after loading in both released players."""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path.cwd() / "scripts"))
from check_m20_delta_install import PLATFORM, SUFFIX, check, digest, installed_files, player, run


def compare(first, second):
    a, b = first.read_bytes(), second.read_bytes()
    check(a[:54] == b[:54] and a[:2] == b"BM" and len(a) == len(b), "Different capture sizes")
    width, rows = struct.unpack_from("<ii", a, 18)
    height = -rows
    check(height > 0 and len(a) == 54 + width*height*4, "Expected top-down 32-bit BMP")
    a = memoryview(a)[54:].cast("I")
    b = memoryview(b)[54:].cast("I")
    changed = sum(bool((x ^ y) & 0xffffff) for x, y in zip(a, b))
    check(changed > 0, "No visible map change")
    return dict(width=width, height=height, rgb_pixels_changed=changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path, help="Report of the actual delta installation")
    parser.add_argument("--products", type=Path, default=Path(".runtime/m20"))
    parser.add_argument("--backend", choices=("d3d12","vulkan"), required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    save = args.save.resolve()
    record = json.loads(args.report.read_bytes())
    check(record["platform"] == PLATFORM, "Wrong platform")
    case, = [r for r in record["cases"] if r["case"] == "valid"]
    original = case["rollback"]["old_save_sha256"]
    check(digest(save) == original, "Different source save")
    folder = args.output.resolve()
    folder.mkdir(exist_ok=False)
    result = dict(platform=PLATFORM, backend=args.backend, original_sha256=original,
                  installer_report_sha256=digest(args.report), versions={})
    track = folder / "motion.jsonl"
    binaries = {}
    for tag, key in (("seawall", "before"), ("headland", "after")):
        root = args.products.resolve() / tag
        selected = player(root/"packages", record[key+"_sha256"])
        check(selected["release"] == record[key], "Different release")
        product = root / "離線 測試" / PLATFORM / "player"
        installed_files(product, selected["row"])
        binaries[tag] = product / ("b3d-player" + SUFFIX)
        result["versions"][tag] = dict(release_id=selected["release"], player_sha256=digest(binaries[tag]))
    code, trace = run({"commands":[]}, "trace", [binaries["seawall"], "--headless", "--load", save,
                                                "--ticks", 120, "--trace", track], cwd=folder)
    check(code == 1 and trace["loaded"] and trace["tick"] == 1520 and trace["observation"]["driving"]
          and trace["policy"]["reason"] == "tick_budget", "Drive not recorded")
    result["motion_sha256"] = digest(track)
    result["motion_steps"] = len(track.read_bytes().splitlines()) - 1
    check(result["motion_steps"] == 120, "Short input sequence")
    for mode, options in (("load", ["--load", save, "--frames", 1]),
                          ("replay", ["--replay", track, "--capture-tick", 1520])):
        images = []
        for tag, binary in binaries.items():
            image = folder / f"{tag}-{mode}.bmp"
            images.append(image)
            code, response = run({"commands":[]}, mode, [binary, "--backend", args.backend,
                                  "--capture", image, *options], cwd=folder)
            (folder / f"{tag}-{mode}.json").write_text(json.dumps(response, indent=2), encoding="utf8")
            check(code == 0 and response["loaded"] == (mode == "load")
                  and response["replayed"] == (mode == "replay"), (tag,mode,"player response"))
            check((response.get("island") or {}).get("content_sha256") ==
                  (None if tag == "seawall" else case["map"]["content_sha256"]), "Unexpected map")
            render = response["renderer"]
            cap = render["capture"]
            obs = response["observation"]
            check(render["backend"] == args.backend and not render["fallbacks"]
                  and cap["sha256"] == digest(image) and cap["tick"] == response["tick"]
                  and obs["stage"] == "equipped" and obs["driving"], "Capture or driver mismatch")
            if mode == "replay":
                check(response["digest"] == trace["digest"] and response["tick"] == 1520, "Replay mismatch")
            result["versions"][tag][mode] = dict(tick=cap["tick"], digest=response["digest"],
                driving=obs["driving"], position_m=obs["position_m"], speed_mps=obs["speed_mps"],
                yaw_rad=obs["yaw_rad"], pitch_rad=obs["pitch_rad"], frames=render["frames"],
                image_sha256=cap["sha256"], hud=cap["hud"])
        pair = [result["versions"][key][mode] for key in binaries]
        for k in ("tick","digest","position_m","speed_mps","yaw_rad","pitch_rad"):
            check(pair[0][k] == pair[1][k], ("Player state changed", k, pair))
        result[mode] = compare(*images)
    check(digest(save) == original and digest(track) == result["motion_sha256"], "Source changed")
    (folder / "drive.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
    print(args.backend, result["load"], result["replay"])


if __name__ == "__main__":
    main()
