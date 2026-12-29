"""M20-A05 package-layer checks on an existing local release index."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive as arc


def difference(a, b):
    left, right = ({row["path"]: row for row in m["files"]} for m in (a, b))
    return [{"path": path, "left": left.get(path), "right": right.get(path)}
            for path in sorted(left.keys() | right.keys()) if left.get(path) != right.get(path)]


def rejected(path, record):
    try:
        arc.verify(path, record)
    except ValueError as exc:
        return str(exc)
    raise RuntimeError(f"Accepted corrupted package: {path.name}")


def corruptions(root, files, record):
    # Keep the original manifest. Check both the locked outer digest and the
    # inner checks after recalculating only compressed sizes and chunks.
    result = {}
    member = min((k for k, (_, _, c) in files.items() if c == record["product"]),
                 key=lambda k: files[k][0].stat().st_size)
    for variant in ["missing_license", "modified_member"]:
        damaged = files.copy()
        if variant == "missing_license":
            victim = "notices/nlohmann/LICENSE.MIT"
            del damaged[victim]
        else:
            victim = member
            src, mode, component = files[victim]
            changed = root / "modified"
            shutil.copyfile(src, changed)
            with changed.open("r+b") as out:
                byte = out.read(1)
                out.seek(0)
                out.write(bytes([(byte[0] if byte else 0) ^ 1]))
            damaged[victim] = changed, mode, component
        path = root / variant
        arc._write(path, damaged, arc._inventory(damaged), record["platform"])
        actual = arc._outer(path)
        result[variant] = {"file": victim, "artifact_id": actual["artifact_id"],
                           "outer": rejected(path, record),
                           "inner": rejected(path, {**record, **actual})}
        expected = "Missing notices" if variant == "missing_license" else "Member mismatch"
        if not result[variant]["inner"].startswith(expected):
            raise RuntimeError(result[variant])
    return result


def check(source, record, target, stages):
    product, system = record["product"], record["platform"]
    original = arc.verify(source, record)
    metadata = {k: v for k, v in original.items()
                if k not in {"files", "manifest_version", "external_distribution", "product", "platform"}}
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        root = Path(tmp)
        files = {}
        payload = root / "payload"
        lookup = {row["path"]: row["component"] for row in original["files"]}
        for name, mode, stream, size in arc._members(source, system):
            component = lookup.get(name, "release")
            path = (payload if component == product else root / "notices") / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                shutil.copyfileobj(stream, output)
            files[name] = path, mode, component
        failures = corruptions(root, files, record)
        builds = []
        manifests = []
        for i in range(2):
            stage = (stages[i] / system / product) if stages else root / f"tree-{i}"
            if not stages:
                shutil.copytree(payload, stage)
            path = root / f"build-{i}"
            built = arc.pack(stage, path, product, system, metadata)
            builds.append(built)
            manifests.append(arc.verify(path, built))
        return {"filename": source.name, "input": record, "rebuilds": builds,
                "same_bytes": builds[0]["artifact_id"] == builds[1]["artifact_id"] == record["artifact_id"],
                "differences": difference(*manifests),
                "against_original": [difference(original, m) for m in manifests],
                "faults": failures, "file_count": len(original["files"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stages", type=Path, nargs=2, help="Compare independently staged <platform>/<product> trees")
    parser.add_argument("--product", choices=["player", "server", "sdk", "editor"])
    args = parser.parse_args()
    index = json.loads(args.index.read_bytes())
    release_id = index.pop("release_id", None)
    if arc._digest(arc._json(index).rstrip(b"\n")) != release_id:
        parser.error("Release index digest mismatch")
    packages = [p for p in index["packages"] if not args.product or p["product"] == args.product]
    if not packages:
        parser.error("No matching packages")
    if args.stages and args.stages[0].resolve() == args.stages[1].resolve():
        parser.error("Expected two independent stage roots")
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"release_id": release_id, "scope": "two-stages" if args.stages else "repack-only",
              "command": sys.argv, "host": platform.platform(), "python": platform.python_version(),
              "zlib": zlib.ZLIB_RUNTIME_VERSION, "packages": [], "channel_tested": False}
    for row in packages:
        name = row["filename"]
        arc._validate_name(name)
        if "/" in name:
            parser.error("Expected a sibling archive filename")
        status = check(args.index.parent / name, row, args.output, args.stages)
        report["packages"].append(status)
        print(name, "identical" if status["same_bytes"] else "different", flush=True)
    (args.output / "archive-report.json").write_bytes(arc._json(report))
    return int(any(not row["same_bytes"] for row in report["packages"]))


if __name__ == "__main__":
    raise SystemExit(main())
