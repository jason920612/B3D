"""從驗收副本的 kit 啟動 M18 入口，所有視窗只存在於隔離測試桌面。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import traceback


def command(out, script, catalog):
    mode = ["--catalog-mode"] if catalog else ["--cases", str(out / "cases.json")]
    return [sys.executable, "-B", "-X", "utf8", str(out / "kit/scripts" / script), *mode]


def run(out, surface, catalog):
    if not catalog:
        cases = json.loads((out / "cases.json").read_text(encoding="utf8"))
        if any(c["operation"] == "game.net.start" for c in cases):
            from m18_set_network import guard
            guard(out / surface)
        if any(c["operation"] == "game.research.build" for c in cases):
            from m18_set_research import authorize
            authorize(out / "kit")
    if surface == "blender":
        # Blender 的 runner 在啟動 Blender 之前自行建立隔離桌面。
        subprocess.run([*command(out, "m18_blender_cases.py", catalog), "--config", str(out / "blender.json"),
                        "--output", str(out / "probe")], cwd=out / "kit", check=True)
        return
    from collab_demo import isolated

    probe = out / "desktop-probe"
    probe.mkdir()
    (probe / "mode.json").write_text(json.dumps(catalog), encoding="utf8")
    isolated(probe, Path(__file__).resolve(), timeout=900)
    print(out / "standalone.json")


def desktop(probe, expected):
    import ctypes as c
    from ctypes import wintypes as w

    user = c.WinDLL("user32", use_last_error=True)
    user.GetThreadDesktop.restype = w.HANDLE
    handle = user.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId())
    name = c.create_unicode_buffer(128)
    size = w.DWORD()
    if not user.GetUserObjectInformationW(w.HANDLE(handle), 2, name, c.sizeof(name), c.byref(size)):
        raise c.WinError(c.get_last_error())
    if name.value != expected:
        raise RuntimeError("目前程序未進入指定的隔離桌面")
    out = probe.parent
    kit = out / "kit"
    catalog = json.loads((probe / "mode.json").read_text(encoding="utf8"))
    with (probe / "desktop.log").open("wb") as log:
        subprocess.run([*command(out, "m18_desktop_cases.py", catalog),
                        "--workspace", str(out / "standalone"), "--out", str(out / "standalone.json")],
                       cwd=kit, check=True, timeout=885, stdout=log, stderr=log)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        probe = Path(sys.argv[1])
        try:
            desktop(probe, sys.argv[2])
        except Exception:
            (probe / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("output", type=Path)
        parser.add_argument("surface", choices=["standalone", "blender"])
        parser.add_argument("--catalog-mode", action="store_true")
        args = parser.parse_args()
        run(args.output.resolve(strict=True), args.surface, args.catalog_mode)
