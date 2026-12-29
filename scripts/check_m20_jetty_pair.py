"""Compare the two local Jetty editor reports with their original authoring frames."""
import argparse
from hashlib import sha256
from itertools import chain
import json
from pathlib import Path


def check(ok, message):
    if not ok:
        raise ValueError(message)


def gather(root, platform):
    raw = (root / "report.json").read_bytes()
    report = json.loads(raw)
    check(report["platform"] == platform, "Wrong platform")
    images = {}
    for path in root.glob("world/.b3d/game/*/advanced/images/*.json"):
        data = path.read_bytes()
        check(sha256(data).hexdigest() == path.stem, "Corrupt image")
        frame = json.loads(data)
        rgb = json.dumps(frame["rgb"], separators=(",", ":"), allow_nan=False).encode()
        images[frame["metadata"]["view"]["world_id"], sha256(rgb).hexdigest()] = frame
    frames = [images[world, row["rgb_sha256"]] for world in ("coast", "city")
              for row in report["authoring_frames"][world]]
    check(len(frames) == 6, "Missing authoring frames")
    return report, frames, sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", type=Path, required=True)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    win, first, wh = gather(args.windows, "windows-x64")
    lin, second, lh = gather(args.linux, "linux-x64")
    check(win["schemas"] == lin["schemas"] and win["steering"]["steps"] == lin["steering"]["steps"],
          "Platform disagreement in schemas or steering")
    rows = []
    for a, b in zip(first, second, strict=True):
        check(a["entity_id"] == b["entity_id"] and len(a["entity_id"]) == 768, "Visibility changed")
        check(a["reused_pixels"] == b["reused_pixels"] and a["history_reset"] == b["history_reset"],
              "History differs")
        depth = max(abs(x - y) for x, y in zip(a["depth"], b["depth"], strict=True))
        rgb = max(abs(x - y) for x, y in zip(chain.from_iterable(a["rgb"]), chain.from_iterable(b["rgb"]), strict=True))
        check(depth <= .001 and rgb < 1e-6, "Image tolerance exceeded")
        rows.append(dict(world=a["metadata"]["view"]["world_id"], reused_pixels=a["reused_pixels"],
                         history_reset=a["history_reset"], max_depth_delta_m=depth, max_rgb_delta=rgb))
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(dict(schema="b3d.jetty.pair.1", windows_sha256=wh, linux_sha256=lh,
                       schemas_equal=True, steering_steps_equal=True, entity_ids_equal=True,
                       authoring_frames=rows), stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
