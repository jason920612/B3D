"""Assemble a research editor from two pinned offline ZIPs. No archive code is executed."""
import argparse
import json
import os
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

if __package__:
    from . import m19_authoring as kit, m20_verify_offline as offline
else:
    import m19_authoring as kit
    import m20_verify_offline as offline


def setup(args):
    report = offline.verify(args.offline, args.offline_sha256)
    release = report["release_id"]
    prefix = f"dist/B3D-M20-preview-{release[:8]}/"
    files = kit.archive(kit.pinned(args.authoring, args.authoring_sha256))
    kit.require("authoring/receipt.json" in files,
                "DELIVERY_RECEIPT_REQUIRED: use the complete M19 lab ZIP with authoring/receipt.json")
    receipt = json.loads(files.pop("authoring/receipt.json"))
    kit.require(receipt["format"] == "b3d.research.delivery.1"
                and receipt["external_distribution"] is False
                and receipt["release_id"] == release
                and receipt["index_sha256"] == report["index_sha256"], "DELIVERY_VERSION_MISMATCH")
    expected = {"source.zip", "m19_authoring.py", "check_m19_authoring.py", "M19_AUTHORING.md", "README.md"}
    kit.require(receipt["files"].keys() == expected and
                {"authoring/" + name: value for name, value in receipt["files"].items()}
                == {key: kit.digest(data) for key, data in files.items()}, "AUTHORING_CONTENT_MISMATCH")
    bundle = files["authoring/source.zip"]
    info = json.loads(kit.archive(bundle)["source.json"])
    kit.require(all(info[key] == receipt[key] for key in
                    ("editors", "release_id", "index_sha256", "snapshot_sha256")), "SOURCE_RECEIPT_MISMATCH")
    with ZipFile(args.offline) as archive, TemporaryDirectory() as tmp:
        work = Path(tmp)
        index = work / "index.json"
        index.write_bytes(archive.read(prefix + "index.json"))
        catalog = json.loads(kit.pinned(index, report["index_sha256"]))
        editors = {row["platform"]: row for row in catalog["packages"] if row["product"] == "editor"}
        kit.require({p: editors[p]["artifact_id"] for p in kit.PLATFORMS} == info["editors"],
                    "SOURCE_EDITOR_MISMATCH")
        platform = args.platform
        ext = ".zip" if platform == "windows-x64" else ".tar.gz"
        filename = f"b3d-editor-{platform}{ext}"
        kit.require(filename == editors[platform]["filename"], "EDITOR_NAME_MISMATCH")
        (work / filename).write_bytes(archive.read(prefix + filename))
        sources = work / "source.zip"
        sources.write_bytes(bundle)
        result = kit.assemble(argparse.Namespace(
            destination=args.destination, index=index, index_sha256=report["index_sha256"],
            bundle=sources, bundle_sha256=receipt["files"]["source.zip"], platform=platform))
    return dict(result, snapshot_sha256=info["snapshot_sha256"], index_sha256=report["index_sha256"],
                executed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("offline", "authoring"):
        parser.add_argument("--" + name, type=Path, required=True)
        parser.add_argument("--" + name + "-sha256", required=True)
    parser.add_argument("--platform", choices=kit.PLATFORMS, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        if (args.platform == "windows-x64") != (os.name == "nt") or (
                args.platform == "linux-x64" and not sys.platform.startswith("linux")):
            raise ValueError("USE_TARGET_OS")
        result = setup(args)
    except (ValueError, KeyError, TypeError, BadZipFile, tarfile.TarError, OSError) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    print(json.dumps(dict(success=True, result=result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
