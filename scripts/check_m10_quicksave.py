"""以獨立 Windows 遊戲隱藏視窗驗證 F5/F9，僅向本次子程序傳送訊息。"""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path(".runtime/game/build/b3d-island.exe"))
    parser.add_argument("--content", type=Path)
    args = parser.parse_args()
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    with tempfile.TemporaryDirectory(prefix="m10-") as tmp:
        slot = Path(tmp) / "測試存檔.json"
        command = [args.binary.resolve(strict=True), "--save", slot]
        if args.content:
            command += ["--content", args.content.resolve(strict=True)]
        process = subprocess.Popen(command, cwd=tmp, startupinfo=info, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        handles = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == process.pid:
                name = ctypes.create_unicode_buffer(64)
                user.GetClassNameW(hwnd, name, len(name))
                if name.value == "B3DIsland":
                    handles.append(hwnd)
            return True

        def wait_for(condition):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and process.poll() is None:
                if condition():
                    return
                time.sleep(.05)
            raise RuntimeError("遊戲未回應存讀檔測試")

        def send(message, code=0):
            if not user.PostMessageW(handles[0], message, code, 0):
                raise RuntimeError("無法送交測試訊息")

        def title():
            value = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(handles[0], value, len(value))
            return value.value

        def read_slot():
            envelope = json.loads(slot.read_bytes())
            if envelope["format"] == "island.save.2":
                return {key: value for part in envelope["sections"].values() for key, value in part.items()}
            return envelope["session"]

        try:
            wait_for(lambda: user.EnumWindows(visit, 0) and handles)
            send(0x100, 0x74)
            wait_for(lambda: slot.is_file() and "已儲存" in title())
            initial = read_slot()
            send(0x100, 0x78)
            wait_for(lambda: "已讀取存檔" in title())
            send(0x10)
            out, err = process.communicate(timeout=30)
            if process.returncode:
                raise RuntimeError((out, err))
            final = read_slot()
            if initial["instance_id"] == final["instance_id"] or initial["manifest_digest"] != final["manifest_digest"]:
                raise RuntimeError("讀檔未建立隔離實例")
            print(json.dumps({"F5": True, "F9": True, "tick": final["tick"], "manifest": final["manifest_digest"]}))
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
