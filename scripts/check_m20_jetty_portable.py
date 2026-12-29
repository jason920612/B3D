"""Exercise the CLI in a verified Jetty archive outside the source checkout."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from m20_jetty_archive import require, verify


@contextmanager
def scratch():
    temp = TemporaryDirectory(prefix="j-")
    try:
        yield temp.name
    finally:
        # Windows can retain an image mapping briefly after the last host exits.
        deadline = time.monotonic() + 15
        while True:
            try:
                temp.cleanup()
                break
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= deadline:
                    raise
                time.sleep(.25)


def run(folder, pin):
    win = os.name == "nt"
    platform = "windows-x64" if win else "linux-x64"
    checked = verify(folder, platform, pin)
    packed = folder / checked["archive"]
    with scratch() as tmp:
        root = Path(tmp).resolve()
        kit = root / "海港 Jetty"
        kit.mkdir()
        if win:
            with ZipFile(packed) as archive:
                archive.extractall(kit)
        else:
            with tarfile.open(packed, "r:gz") as archive:
                archive.extractall(kit, filter="data")
        verify(folder, platform, pin, kit)
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, B3D_BLENDER=".")

        def command(*args):
            completed = subprocess.run(args, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                       capture_output=True, timeout=240)
            if completed.returncode:
                raise RuntimeError((completed.stderr or completed.stdout).decode("utf8", "replace"))
            return json.loads(completed.stdout)

        python = kit / "editor/python/python.exe" if win else sys.executable
        result = command(python, "-I", "-B", "-X", "utf8", kit / "two_worlds.py")
        workspace = Path(result["workspace"]).resolve()
        require(workspace.parent == root, "Unexpected workspace location")
        require(result["metrics"] == {"failed": 0, "succeeded": 2, "workers": 2}, "Batch incomplete")
        worlds = result["worlds"]
        require(set(worlds) == {"quay-light", "hill-entry"}, "Unexpected worlds")
        cli = kit / ("b3d.exe" if win else "b3d")
        for world, row in worlds.items():
            source = row.pop("source")
            inspected = command(cli, "game", "asset", "inspect", source["asset_id"],
                                "--workspace", workspace.name, "--json")
            item, = inspected["result"]["items"]
            require(item["revision"] == source["revision"] and
                    item["references"] == [{"world_id": world, "manifest_digest": row["manifest_digest"]}],
                    "Asset head or world reference changed")
            row["asset_id"] = source["asset_id"]
        verify(folder, platform, pin, kit)
        return dict(platform=platform, archive_sha256=checked["archive_sha256"],
                    inventory_sha256=pin, unchanged_files=checked["members"],
                    metrics=result["metrics"], worlds=worlds, relative_workspace_readback=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.folder.resolve(), args.inventory_sha256), indent=2))
