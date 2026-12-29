"""僅供 M18 隔離桌面驗收。確認新啟動的獨立編輯器讀到場景後，請其自行結束。"""
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time


def build(ctx):
    for panel in ctx.spec("game.editor.open")["panels"]:
        ctx.add("game.editor.open", [ctx.world], dict(surface="standalone", panel=panel),
                panel=panel, read=("game.editor.inspect", ["$result.items.0.editor_session_id"], {}))


def compare(case, result, reading):
    saved, reopened = result["items"][0], reading["items"][0]
    if saved["panel"] != case["panel"] or saved["surface"] != "standalone":
        raise ValueError("啟動的工作區與面板不符")
    if any(value != reopened[key] for key, value in saved.items()):
        raise ValueError("編輯階段重讀不符")
    keys = saved.keys() - {"editor_session_id", "working_copy", "checkpoint_id", "saved_at"}
    return {k: saved[k] for k in keys}, {k: reopened[k] for k in keys}


def _require(ok, message):
    if not ok:
        raise RuntimeError(message)


def _desktop(user):
    user.GetThreadDesktop.argtypes = [w.DWORD]
    user.GetThreadDesktop.restype = w.HANDLE
    handle = user.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId())
    name = c.create_unicode_buffer(128)
    size = w.DWORD()
    if not handle or not user.GetUserObjectInformationW(w.HANDLE(handle), 2, name, c.sizeof(name), c.byref(size)):
        raise c.WinError(c.get_last_error())
    _require(re.fullmatch(r"B3D_A04_[0-9a-f]{32}", name.value), "拒絕存取非測試桌面")
    return handle, name.value


def assert_desktop():
    _require(os.name == "nt", "獨立工作區測試需要 Windows 隔離桌面")
    return _desktop(c.WinDLL("user32", use_last_error=True))[1]


def _validate(workspace, row):
    root = Path(workspace).resolve(strict=True)
    repo = Path(__file__).resolve().parents[1]
    if repo == root.parent / "kit":
        repo = next((p.parent.parent for p in root.parents
                     if p.name == "m18" and p.parent.name == ".runtime"), None)
    _require(repo and root.is_relative_to(repo / ".runtime/m18")
             and root.name in {"standalone", "blender", "cli"}, "僅接受 M18 私人驗收目錄")
    request, reply = row["request"], row["response"]
    params = dict(panel=row["panel"], surface="standalone")
    _require(row["operation"] == request["operation"] == "game.editor.open"
             and reply["success"] is True and request["request_id"] == reply["request_id"]
             and request["parameters"] == params and request.get("branch", "main") == "main"
             and Path(request["workspace"]) == root, "啟動要求與工作副本不符")
    result = reply["result"]
    config, pid = result["config"], result["pid"]
    _require(type(pid) is int and 0 < pid < 2**32 and pid != os.getpid(), "無效的子行程")
    journal = Path(config["journal"])
    base = root / ".b3d/game" / hashlib.sha256(b"main").hexdigest() / "editor"
    _require(journal.parent == base and journal.resolve(strict=True) == journal
             and re.fullmatch(r"window_[0-9a-f]{32}", journal.name), "啟動日誌不在本次測試副本內")
    ready, file = journal / "ready", journal / "config.json"
    _require(file.resolve(strict=True) == file and ready.resolve(strict=True) == ready
             and ready.read_text(encoding="utf8") == "ok"
             and json.loads(file.read_text(encoding="utf8")) == config
             and Path(config["ready"]) == ready and Path(config["workspace"]) == root
             and config["targets"] == request["targets"] == [result["items"][0]["world_id"]]
             and config["editor_session_ids"] == [result["items"][0]["editor_session_id"]]
             and config["branch"] == "main" and all(config[k] == v for k, v in params.items()),
             "工作副本設定與啟動結果不符")
    return root, pid, config, file


def _command(kernel, root, pid, config, file):
    # 僅讀取已由本次回覆取得且持有行程控制代碼的 PID。
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
              f"Get-CimInstance -ClassName Win32_Process -Filter 'ProcessId = {pid}' -ErrorAction Stop | "
              "Select-Object -Property ProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress")
    proc = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                          stdin=subprocess.DEVNULL, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                          timeout=25)
    item = json.loads(proc.stdout)
    _require(item["ProcessId"] == pid and Path(item["ExecutablePath"]) == Path(config["python"]),
             "行程執行檔與本次編輯器不符")
    shell = c.WinDLL("shell32", use_last_error=True)
    shell.CommandLineToArgvW.argtypes = [w.LPCWSTR, c.POINTER(c.c_int)]
    shell.CommandLineToArgvW.restype = c.POINTER(w.LPWSTR)
    count = c.c_int()
    argv = shell.CommandLineToArgvW(item["CommandLine"], c.byref(count))
    if not argv:
        raise c.WinError(c.get_last_error())
    try:
        args = [Path(arg) for arg in argv[:count.value]]
    finally:
        kernel.LocalFree.argtypes = [w.HLOCAL]
        kernel.LocalFree(c.cast(argv, w.HLOCAL))
    expected = root.parent / "kit/game/editor/desktop.py"
    _require(args == [Path(config["python"]), expected, file] and expected.resolve(strict=True) == expected,
             "拒絕關閉非測試副本啟動的視窗")


def _loaded(folder, config):
    # 啟動信號早於場景讀取。等 GUI 背景工作完畢，以免觸發未完成操作的確認對話框。
    path = folder / "standalone.jsonl"
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if path.is_file():
            _require(path.resolve() == path, "日誌路徑被重新導向")
            raw = path.read_bytes()
            if raw.endswith(b"\n"):
                rows = [json.loads(line) for line in raw.splitlines() if line]
                ids = {r["request"]["request_id"] for r in rows if "request" in r
                       and r["request"]["operation"] == "game.editor.scene"
                       and r["request"]["targets"] == config["targets"]}
                for row in rows:
                    response = row.get("response", {})
                    if response.get("request_id") in ids:
                        time.sleep(0.35)
                        return response
        time.sleep(0.15)
    raise TimeoutError("等待獨立編輯器首次場景讀取逾時")


def _window(user, desktop, pid, title):
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumDesktopWindows.argtypes = [w.HANDLE, callback, w.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetWindowTextW.argtypes = user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user.IsWindowVisible.argtypes = [w.HWND]
    matches = []

    @callback
    def visit(hwnd, _):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            kind, text = c.create_unicode_buffer(128), c.create_unicode_buffer(1024)
            user.GetClassNameW(hwnd, kind, len(kind))
            user.GetWindowTextW(hwnd, text, len(text))
            if kind.value == "TkTopLevel" and text.value == title:
                matches.append(hwnd)
        return True

    if not user.EnumDesktopWindows(desktop, visit, 0):
        raise c.WinError(c.get_last_error())
    _require(len(matches) == 1, "未找到唯一符合行程及工作副本的 Tk 主視窗")
    return matches[0]


def close(workspace: Path, row: dict):
    """只向本次測試建立的獨立視窗傳送 WM_CLOSE。無法核實時保留現場並使驗收失敗。"""
    assert_desktop()
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    desktop, name = _desktop(user)
    root, pid, config, file = _validate(workspace, row)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    process = kernel.OpenProcess(0x100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    if not process:
        raise c.WinError(c.get_last_error())
    try:
        _command(kernel, root, pid, config, file)
        scene = _loaded(file.parent, config)
        title = "B3D  /  Game Studio    ·    " + config["workspace"]
        hwnd = _window(user, desktop, pid, title)
        owner = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        _require(owner.value == pid and kernel.WaitForSingleObject(process, 0) == 258,
                 "指定行程已結束或視窗擁有者已變動")
        user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        if not user.PostMessageW(hwnd, 0x0010, 0, 0):
            raise c.WinError(c.get_last_error())
        if kernel.WaitForSingleObject(process, 20000) != 0:
            raise TimeoutError("測試編輯器未自行結束")
        code = w.DWORD()
        if not kernel.GetExitCodeProcess(process, c.byref(code)):
            raise c.WinError(c.get_last_error())
        row["close"] = dict(desktop=name, pid=pid, window_class="TkTopLevel", title=title,
                            config=str(file), scene_request_id=scene["request_id"],
                            loaded=scene["success"], exit_code=code.value)
        _require(code.value == 0 and scene["success"], "測試編輯器未正常讀取場景或結束")
    finally:
        kernel.CloseHandle(process)
