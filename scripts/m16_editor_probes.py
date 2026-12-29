"""在 M20 原封編輯器內驗收 M16-A04、A05 與探針定位。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys

from m16_probe_scroll import verify_probes, verify_scroll
from m16_temporal import Run

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d.m20_stage import stage


def save(path, data):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    if not __debug__:
        raise SystemExit("Assertions are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True, help="全新本機驗收目錄")
    args = parser.parse_args()
    system = {"win32": "windows-x64", "linux": "linux-x64"}[sys.platform]
    if platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("Requires x86_64")
    raw = args.index.read_bytes()
    if sha256(raw).hexdigest() != args.index_sha256:
        raise ValueError("Index SHA-256 mismatch")
    index = json.loads(raw)
    row, = [p for p in index["packages"] if (p["product"], p["platform"]) == ("editor", system)]
    suffix = ".zip" if os.name == "nt" else ".tar.gz"
    if row["filename"] != f"b3d-editor-{system}{suffix}":
        raise ValueError("Unexpected archive name")
    out = args.output.absolute()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    product = out / "editor"
    inputs = args.index, args.index_sha256, row, args.index.parent / row["filename"], product
    stage(*inputs)
    exe = product / ".runtime/game/build/b3d-game.exe"
    root = out / "measurements"
    root.mkdir()
    run = Run(exe, root)
    data = dict(platform=platform.platform(), exe_sha256=sha256(exe.read_bytes()).hexdigest())
    print(system, index["release_id"], data["exe_sha256"], flush=True)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            data["A05"] = list(pool.map(run.movement, [False, True]))
        data["mirror"] = run.mirror()
        print("A05", [r["residual_p95"] for r in data["A05"]], "mirror OK", flush=True)
        data["A04"] = run.double_room(True)
        result = root / "results.json"
        save(result, data)
        summary = verify_probes(result)
        scroll = out / "scroll"
        scroll.mkdir()
        summary.update(scroll=verify_scroll(exe, scroll), platform=system,
                       release_id=index["release_id"], index_sha256=args.index_sha256,
                       artifact_id=row["artifact_id"], manifest_digest=row["manifest_digest"],
                       os=platform.platform(), mirror_sha256=sha256(Path(data["mirror"]).read_bytes()).hexdigest())
    finally:
        stage(*inputs)
    save(out / "summary.json", summary)
    print(system, "A04", [r["worst"] for r in summary["cases"]], flush=True)


if __name__ == "__main__":
    main()
