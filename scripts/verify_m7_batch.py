"""M07-A03 原生離屏批次、雙視角隔離及錯誤發布驗收。"""

from contextlib import contextmanager, ExitStack
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid


def check(ok, message):
    if not ok:
        raise AssertionError(message)


@contextmanager
def headless():
    """用獨立的非互動視窗站與桌面啟動此案的全部程序。"""
    user = ct.WinDLL("user32", use_last_error=True)

    def api(name, result, *args):
        func = getattr(user, name)
        func.argtypes, func.restype = args, result

        def call(*values):
            value = func(*values)
            if not value:
                raise ct.WinError(ct.get_last_error())
            return value
        return call

    current = api("GetProcessWindowStation", wt.HANDLE)
    station = api("CreateWindowStationW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID)
    switch = api("SetProcessWindowStation", wt.BOOL, wt.HANDLE)
    desktop = api("CreateDesktopW", wt.HANDLE, wt.LPCWSTR, wt.LPVOID, wt.LPVOID,
                  wt.DWORD, wt.DWORD, wt.LPVOID)
    name = "B3D-" + uuid.uuid4().hex
    with ExitStack() as cleanup:
        original = current()
        # 使用登入工作階段的非互動站，只要求列舉、查詢及建立桌面的權限。
        window_station = station(None, 0, 0x0B, None)
        cleanup.callback(api("CloseWindowStation", wt.BOOL, wt.HANDLE), window_station)
        station_name = ct.create_unicode_buffer(128)
        info = api("GetUserObjectInformationW", wt.BOOL, wt.HANDLE, wt.INT, wt.LPVOID, wt.DWORD, wt.LPVOID)
        info(window_station, 2, station_name, ct.sizeof(station_name), None)
        check(station_name.value.lower() != "winsta0", "不可使用互動視窗站")
        switch(window_station)
        try:
            desk = desktop(name, None, None, 0, 0x1FF, None)  # DESKTOP_ALL_ACCESS
            cleanup.callback(api("CloseDesktop", wt.BOOL, wt.HANDLE), desk)
        finally:
            switch(original)
        path = station_name.value + "\\" + name
        verify = """
import ctypes as ct
user = ct.WinDLL("user32")
user.GetProcessWindowStation.restype = ct.c_void_p
station = ct.c_void_p(user.GetProcessWindowStation())
name = ct.create_unicode_buffer(128)
flags = (ct.c_uint * 3)()
if not user.GetUserObjectInformationW(station, 2, name, ct.sizeof(name), None):
    raise ct.WinError()
if not user.GetUserObjectInformationW(station, 1, flags, ct.sizeof(flags), None):
    raise ct.WinError()
print(name.value, flags[2] & 1)
"""
        worker = launch(path, [sys.executable, "-c", verify], input=b"", timeout=30)
        check(worker.stdout.decode().strip() == f"{station_name.value} 0",
              f"子程序未連上指定的非互動視窗站 {worker}")
        yield path


def launch(desktop, argv, *, input, timeout):
    """Python 3.11 的 STARTUPINFO 不接受 lpDesktop，直接使用 Win32 子程序。"""
    import msvcrt

    class Startup(ct.Structure):
        _fields_ = [("cb", wt.DWORD), ("reserved", wt.LPWSTR), ("desktop", wt.LPWSTR),
                    ("title", wt.LPWSTR), ("sizes", wt.DWORD * 7), ("flags", wt.DWORD),
                    ("show", wt.WORD), ("length", wt.WORD), ("reserved2", wt.LPVOID),
                    ("stdin", wt.HANDLE), ("stdout", wt.HANDLE), ("stderr", wt.HANDLE)]

    class Process(ct.Structure):
        _fields_ = [("process", wt.HANDLE), ("thread", wt.HANDLE),
                    ("pid", wt.DWORD), ("tid", wt.DWORD)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateProcessW.argtypes = [wt.LPCWSTR, wt.LPWSTR, wt.LPVOID, wt.LPVOID, wt.BOOL,
                                      wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, ct.POINTER(Startup),
                                      ct.POINTER(Process)]
    cmd = ct.create_unicode_buffer(subprocess.list2cmdline(argv))
    with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        src.write(input)
        src.seek(0)
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in (src, out, err)]
        si = Startup(cb=ct.sizeof(Startup), desktop=desktop, flags=subprocess.STARTF_USESTDHANDLES,
                     stdin=handles[0], stdout=handles[1], stderr=handles[2])
        proc = Process()
        try:
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            if not kernel.CreateProcessW(str(argv[0]), cmd, None, None, True,
                                         subprocess.CREATE_NO_WINDOW, None, None, ct.byref(si), ct.byref(proc)):
                raise ct.WinError(ct.get_last_error())
        finally:
            for handle in handles:
                os.set_handle_inheritable(handle, False)
        child = wt.HANDLE(proc.process)
        kernel.CloseHandle(wt.HANDLE(proc.thread))
        try:
            if kernel.WaitForSingleObject(child, int(timeout * 1000)) != 0:
                kernel.TerminateProcess(child, 1)
                raise subprocess.TimeoutExpired(argv, timeout)
            code = wt.DWORD()
            if not kernel.GetExitCodeProcess(child, ct.byref(code)):
                raise ct.WinError(ct.get_last_error())
        finally:
            kernel.CloseHandle(child)
        out.seek(0)
        err.seek(0)
        result = subprocess.CompletedProcess(argv, code.value, out.read(), err.read())
        result.pid = proc.pid
        return result


PLANES = {"scene_linear": 8, "color": 4, "depth_m": 4, "normal_world": 8, "instance_id": 4}
CAPTURE = "game.render.capture"


def make_views(session):
    views = []
    for world in range(64):
        for instance in range(2):
            view = session.create(f"world_{world:02d}", instance)
            offset = 2 * world + instance
            event = {"tick": 1, "source": "m7", "sequence": 1, "target": "counter", "add": offset}
            item, = session.call("game.runtime.step", {"ticks": 1, "expected_tick": 0, "inputs": [event]},
                                 targets=[view["instance_id"]])["items"]
            check(item["tick"] == 1 and item["counter"] == offset + 1, "實例計數器未按輸入分離")
            for camera in ("main", "harbor"):
                views.append(dict(view, camera_id=camera, tick=1, snapshot_digest=item["digest"]))
    check(len({v["instance_id"] for v in views}) == 128, "實例未隔離")
    return views


def verify_view(session, view, item):
    manifest = item["manifest"]
    base = session.root / "render" / "views" / item["view_id"]
    path = session.root / manifest["manifest_path"]
    check(item["status"] == manifest["status"] == "succeeded", path)
    check(path == base / "manifest.json" and json.loads(path.read_bytes()) == manifest, path)
    check(all(manifest[k] == v for k, v in view.items()), f"{path} 快照或相機不符")
    check(manifest["width"] == manifest["height"] == 256, path)
    check(manifest["backend"] == session.backend and manifest["shader_digest"], path)
    check(manifest["device"]["debug"] is session.debug, "裝置驗證層設定不符")
    if session.debug:
        check(item["metrics"]["validation_errors"] == 0, item["metrics"])
    mapping = manifest["mapping"]
    check(mapping and len({m["draw_key"] for m in mapping}) == len(mapping), path)
    for expected, entry in enumerate(mapping, 1):
        check(entry["id"] == expected and entry["entity_id"] and entry["asset_version"] and
              entry["instance_id"] == view["instance_id"] and entry["world_id"] == view["world_id"],
              f"{path} ID 映射不符")
    planes = manifest["planes"]
    check(planes.keys() == PLANES.keys(), path)
    for name, info in planes.items():
        plane = session.root / info["path"]
        check(plane.parent == base and info["row_bytes"] == 256 * PLANES[name], plane)
        raw = plane.read_bytes()
        check(len(raw) == info["bytes"] and hashlib.sha256(raw).hexdigest() == info["digest"], plane)
        if name != "color":
            check(len(raw) == 256 * info["row_bytes"], plane)
        if name == "instance_id":
            check(0 < max(memoryview(raw).cast("I")) <= len(mapping), f"{plane} 遺漏命中映射")
    return planes["color"]["digest"]


def run(session):
    views = make_views(session)
    params = {"width": 256, "height": 256, "planes": list(PLANES),
              "debug": session.debug, "backend": session.backend, "views": views[:1]}
    sample = session.call(CAPTURE, params)
    reference = verify_view(session, views[0], sample["items"][0])
    frame_bytes = sample["metrics"]["peak_bytes"]
    batch = dict(params, views=views, budget_bytes=2 * frame_bytes)
    options = {"idempotency_key": "batch-256"}
    result = session.call(CAPTURE, batch, options=options)
    metrics = result["metrics"]
    check(0 < metrics["peak_bytes"] <= metrics["budget_bytes"] == 2 * frame_bytes and
          1 <= metrics["peak_in_flight"] <= 2, "超出兩幀預算")
    check(sorted(metrics["order"]) == list(range(256)), "漏發或重複派送視角")
    for first in range(0, 256, 64):
        worlds = {views[i]["world_id"] for i in metrics["order"][first:first+64]}
        check(len(worlds) == 64, f"第 {first//64+1} 輪跳過合資格世界")
    colors = []
    for index, (view, item) in enumerate(zip(views, result["items"], strict=True)):
        check(item["index"] == index and item["view"] == view, "視角次序不符")
        colors.append(verify_view(session, view, item))
    check(len(set(colors)) == 256 and colors[0] == reference, "不同實例畫面重複或單幀對照不符")
    directory = session.root / "render" / "views"
    published = {p: p.stat().st_mtime_ns for p in directory.glob("*/manifest.json")}
    check(len(published) == 257, "單幀或批次清單遺失")
    repeated = session.call(CAPTURE, batch, options=options)
    check(repeated["task_id"] == result["task_id"] and repeated["items"] == result["items"], "冪等重送結果不同")
    failures = {"REVISION_CONFLICT": {"views": [dict(views[0], snapshot_digest=views[2]["snapshot_digest"])]},
                "RESOURCE_EXHAUSTED": {"budget_bytes": 1},
                "CANCELLED": {"cancel_indices": [0]},
                "CAPABILITY_UNAVAILABLE": {"adapter_id": "missing-adapter"}}
    for code, overrides in failures.items():
        error = session.call(CAPTURE, {**params, **overrides}, error=code)
        failed, = error["details"]["items"]
        check(failed["error"]["code"] == code and "manifest" not in failed, code)
        check(failed["status"] == ("cancelled" if code == "CANCELLED" else "failed"), code)
    check(published == {p: p.stat().st_mtime_ns for p in directory.glob("*/manifest.json")} and
          {p.parent for p in published} == set(directory.iterdir()), "重送或異常項留下額外檔案")
    step, = session.call("game.runtime.step", {"ticks": 1, "expected_tick": 1},
                         targets=[views[0]["instance_id"]])["items"]
    check(step["tick"] == step["counter"] == 2, "無可選 GPU 後模擬未繼續")
    return {"task_id": result["task_id"], "metrics": metrics, "worlds": 64, "instances": 128,
            "unique_colors": len(set(colors)), "artifacts_verified": len(views) * len(PLANES),
            "errors": list(failures), "missing_adapter_tick": step["tick"],
            "idempotent": True, "partial_publications": 0}
