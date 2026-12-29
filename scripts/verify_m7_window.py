"""M07-A01 雙視窗生命週期及同快照的呈現前讀回。"""

from contextlib import ExitStack
import time

from PIL import Image, ImageChops


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run(session, manifest):
    """由 verify_m7 提供已校驗四角、遠面及背景的離屏參照。"""
    view = dict(session.view, camera_id="quad", snapshot_digest=manifest["snapshot_digest"])
    options = dict(action="open", view=view, backend=session.backend, debug=session.debug,
                   width=256, height=256, readback=True, background=True)
    differences = session.out / "window-differences"
    differences.mkdir(exist_ok=True)
    comparisons = []
    released = []

    def plane(frame, name):
        return session.root / frame["planes"][name]["path"]

    def rgb(frame):
        with Image.open(plane(frame, "color")) as image:
            check(image.size == (256, 256), "讀回尺寸不符")
            return image.convert("RGB")

    reference = rgb(manifest)
    ids = plane(manifest, "instance_id").read_bytes()
    check(len(ids) == 256 * 256 * 4, "離屏 ID 平面長度不符")

    def compare(result, label):
        frame = result["manifest"]
        check(result["snapshot_digest"] == frame["snapshot_digest"] == view["snapshot_digest"],
              f"{label} 未固定相同快照")
        check(frame["mapping"] == manifest["mapping"], f"{label} 映射不符")
        diff = ImageChops.difference(reference, rgb(frame))
        path = differences / f"{label}.png"
        diff.save(path)
        # 同一後端的同一鏡頭採更嚴格的逐像素比對，包含三角形邊界。
        peaks = [high for _, high in diff.getextrema()]
        check(max(peaks) <= 2, f"{label} RGB 差異 {peaks}，詳見 {path}")
        check(plane(frame, "instance_id").read_bytes() == ids, f"{label} ID 不符")
        comparisons.append(dict(window_id=result["window_id"], max_rgb_8bit=peaks,
                                diff=str(path.relative_to(session.out)), excluded_pixels=0))

    def validate(result, window_id, status="running"):
        check(result["window_id"] == window_id and result["status"] == status,
              f"{window_id} 預期 {status}，取得 {result['window_id']} {result['status']}")
        check(result["backend"] == session.backend, "視窗切換至其他後端")
        if session.debug:
            check(result["device"]["debug"] is True, f"{window_id} 裝置未啟用驗證層")
            check(result["metrics"]["validation_errors"] == 0, f"{window_id} GPU 驗證錯誤")
        return result

    def inspect(window_id, status="running"):
        return validate(session.call("game.render.inspect", dict(window_id=window_id)), window_id, status)

    def resize(window_id, width, height):
        params = dict(action="resize", window_id=window_id, width=width, height=height)
        result = validate(session.call("game.render.window", params), window_id,
                          "running" if width else "minimized")
        check((result["width"], result["height"]) == (width, height), "視窗尺寸不符")
        return result

    def progress(window_id):
        before = inspect(window_id)["presented_frames"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            time.sleep(0.025)
            if inspect(window_id)["presented_frames"] > before:
                return
        raise AssertionError(f"另一視窗變動後 {window_id} 停止呈現")

    def close(window_id):
        result = session.call("game.render.window", dict(action="close", window_id=window_id))
        validate(result, window_id, "closed")
        check(result["allocated_bytes"] == 0, f"{window_id} 未釋放資源")
        released.append(window_id)

    for cycle in range(20):
        with ExitStack() as first, ExitStack() as second:
            windows = []
            for index, cleanup in enumerate((first, second)):
                opened = session.call("game.render.window", options)
                wid = opened["window_id"]
                check(wid not in windows and wid not in released, "重複使用視窗識別碼")
                cleanup.callback(close, wid)
                windows.append(wid)
                validate(opened, wid)
                check(opened["presented_frames"] > 0, "首幀未呈現")
                compare(opened, f"{cycle:02}-{index}-open")
            for index, wid in enumerate(windows):
                resize(wid, 272, 192)
                paused = resize(wid, 0, 0)["presented_frames"]
                progress(windows[1 - index])
                check(inspect(wid, "minimized")["presented_frames"] == paused, "最小化後仍在呈現")
                restored = resize(wid, 256, 256)
                check(restored["presented_frames"] > paused, "恢復後未重新呈現")
                compare(restored, f"{cycle:02}-{index}-restore")
            # 關閉其中一個後，另一個仍需可獨立呈現。
            first.close()
            progress(windows[1])
    return dict(cycles_per_window=20, closed_windows=len(released), comparisons=comparisons,
                subscription=subscription(session))


def subscription(session):
    """同一個實例的固定視角及追蹤視角必須各自讀取正確的提交。"""
    view = session.create("window_follow", 1)
    latest = {key: view[key] for key in ("world_id", "instance_id", "camera_id")}
    settings = dict(action="open", backend=session.backend, debug=session.debug, width=256,
                    height=256, background=True)
    with ExitStack() as cleanup:
        def open_window(binding, follow):
            result = session.call("render.window", dict(settings, view=binding, follow_latest=follow))
            wid = result["window_id"]
            cleanup.callback(session.call, "render.window", dict(window_id=wid, action="close"))
            check(result["snapshot_digest"] == view["snapshot_digest"], "首幀摘要不符")
            return dict(window_id=wid)

        fixed = open_window(view, False)
        live = open_window(latest, True)
        session.call("render.inspect", live, branch="other", error="PERMISSION_DENIED")
        targets = [view["instance_id"]]
        session.call("runtime.step", dict(expected_tick=0, ticks=3), targets=targets)
        head, = session.call("runtime.inspect", {}, targets=targets)["items"]
        deadline = time.monotonic() + 5
        while True:
            current = session.call("render.inspect", live)
            if current["tick"] == 3:
                break
            check(time.monotonic() < deadline, "追蹤視窗未讀取已提交快照")
            time.sleep(0.05)
        original = session.call("render.inspect", fixed)
        check(original["tick"] == 0 and original["snapshot_digest"] == view["snapshot_digest"],
              "固定視角被追蹤視角覆寫")
        check(head["tick"] == 3 and current["snapshot_digest"] == head["digest"],
              "追蹤視角未遵循模擬結果")
        return dict(fixed=original["snapshot_digest"], latest=current["snapshot_digest"])
