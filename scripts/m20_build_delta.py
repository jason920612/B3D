"""建立本機未簽署的 M20 差分候選，僅輸出可完整重建的較小檔案。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20_delta, m20_trust


def pinned(folder, expected):
    data = (folder / "index.json").read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("M20 index digest mismatch")
    return data


def build(args):
    old = pinned(args.before, args.before_pin)
    new = pinned(args.after, args.after_pin)
    target = args.output.resolve()
    if target.exists() or any(target.is_relative_to(d.resolve()) for d in (args.before, args.after)):
        raise ValueError("Use a new output directory separate from both package directories")
    target.parent.mkdir(parents=True, exist_ok=True)
    result = dict(source_index=args.before_pin, target_index=args.after_pin, signed=False,
                  external_distribution=False, targets={}, skipped=[])
    with TemporaryDirectory(dir=target.parent, prefix="m20-d-") as work:
        ready = Path(work) / "candidate"
        ready.mkdir()
        for platform in dict.fromkeys(args.platform or ("windows-x64", "linux-x64")):
            for product in dict.fromkeys(args.product or ("player", "server", "editor", "sdk")):
                _, base = m20_trust._select(old, product, platform)
                _, row = m20_trust._select(new, product, platform)
                filename = row["filename"]
                previous, current = args.before / filename, args.after / filename
                digest, expected = base["artifact_id"], row["artifact_id"]
                patch = m20_delta.build(previous, base, current, row)
                if len(patch) >= row["size"] or digest == expected:
                    result["skipped"].append(filename)
                    continue
                output = Path(work) / filename
                reused = m20_delta.rebuild(previous, digest, row, patch, output)
                if output.read_bytes() != current.read_bytes():
                    raise ValueError(filename)
                name = m20_delta.name(digest, expected)
                (ready / name).write_bytes(patch)
                result["targets"][name] = dict(product=product, platform=platform,
                    sha256=sha256(patch).hexdigest(), length=len(patch), full_length=row["size"],
                    reused_member_bytes=reused, source_sha256=digest, target_sha256=expected)
        (ready / "candidate.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n")
        ready.rename(target)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("before-pin", "after-pin"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--product", choices=("player", "server", "editor", "sdk"), action="append")
    parser.add_argument("--platform", choices=("windows-x64", "linux-x64"), action="append")
    print(json.dumps(build(parser.parse_args())))
