"""以 Windows 編輯器原封副本重驗三入口的海島專服及逐步推送。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event
import time

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
sys.path.insert(0, str(SCRIPT.parent))
from m18_harbor_snapshot import tree
from m18_matrix import Batch, WORLD, SURFACES, call, execute, load, result, test_module, write
from m18_set_harbor import SCRIPT as UI, require

SERVER = ".runtime/game/build/b3d-server.exe"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def monitor(path, image, finished):
    # 直接保留程序控制代碼，避免以 PID 再利用或端點檔案刪除推斷停服。
    deadline = time.monotonic() + 150
    while not path.exists():
        if finished.wait(.03) or time.monotonic() > deadline:
            raise TimeoutError("沒有發現測試專服")
    info = load(path)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    kernel.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
    kernel.GetExitCodeProcess.argtypes = (w.HANDLE, c.POINTER(w.DWORD))
    kernel.CloseHandle.argtypes = (w.HANDLE,)
    process = kernel.OpenProcess(0x100000 | 0x1000, False, info["pid"])
    if not process:
        raise c.WinError(c.get_last_error())
    try:
        buf = c.create_unicode_buffer(32768)
        size = w.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(process, 0, buf, c.byref(size)):
            raise c.WinError(c.get_last_error())
        require(Path(buf.value).resolve(strict=True) == image, "啟動的專服不在本次原封副本")
        require(kernel.WaitForSingleObject(process, 0) == 258, "專服過早結束")
        require(finished.wait(240), "入口未結束")
        require(kernel.WaitForSingleObject(process, 15000) == 0, "專服未退出")
        code = w.DWORD()
        require(kernel.GetExitCodeProcess(process, c.byref(code)) and code.value == 0, "專服異常結束")
        return info
    finally:
        kernel.CloseHandle(process)


def exercise(out, group, surface, cases, blender):
    from b3d.game import data_root
    from collab_demo import isolated
    from m18_live import bind
    workspace = out / surface
    shutil.copytree(out / "baseline", workspace, ignore=shutil.ignore_patterns("*.lock"))
    endpoint = data_root(workspace, "main") / "network/endpoint.json"
    require(not endpoint.exists(), "不可重用既有伺服器")
    if surface == "blender":
        folder = out / "probe"
        folder.mkdir()
        config = result(call(workspace, "game.editor.attach", [WORLD], {"panel": "play"}))["config"]
        config.update(blender=str(blender), surface="blender", journal=str(folder), ready=str(folder / "ready"))
        write(folder / "config.json", config)
    if surface == "standalone":
        folder = out / "desktop-probe"
        folder.mkdir()
    finished = Event()
    with ThreadPoolExecutor(1) as pool:
        active = pool.submit(monitor, endpoint, out / "kit" / SERVER, finished)
        try:
            with (test_module(group).session(workspace) if group == "stream" else nullcontext({})) as packets:
                batch = [bind(case, packets) for case in cases]
                if surface == "cli":
                    execute(out, group, batch)
                else:
                    path = folder / "cases.json" if surface == "blender" else out / "standalone-cases.json"
                    write(path, batch)
                    isolated(folder, UI, timeout=175)
        except Exception:
            if group == "network" and endpoint.exists():
                info = load(endpoint)
                if info["endpoint"].startswith("127.0.0.1:"):
                    result(call(workspace, "game.net.stop", cases[0]["targets"],
                                dict(endpoint=info["endpoint"], authority_epoch=info["authority_epoch"],
                                     drain_ticks=1), persistent=True))
            raise
        finally:
            finished.set()
        info = active.result()
    require(not endpoint.exists(), "端點檔仍然存在")
    rows = load(out / "probe/trace.json")["cases"] if surface == "blender" else load(out / (surface + ".json"))
    items = [result(row) for row in rows]
    summary = dict(embedded_image=SERVER, exit_code=0, endpoint_removed=True)
    if group == "stream":
        steps = load(workspace / "stream-steps.json")
        items.extend((result(rows[0]["setup"]["alice"]), result(rows[0]["reading"]), steps["shutdown"]))
        sample = items[0]["items"][0]
        same_view = sample["view"] == items[2]["items"][0]["packet"]["snapshot"]
        require(same_view, "推送內容與重新取得的完整狀態不一致")
        summary.update(frames=sample["frames"], last_tick=sample["last_tick"], full_snapshot_match=same_view,
                       visible_digest=sample["samples"][-1]["applied_digest"],
                       frame_digests=[s["server_digest"] for s in sample["samples"]])
    else:
        summary.update(last_tick=items[-2]["items"][0]["tick"], handshake=items[0]["items"][0]["handshake"])
    require(items[-1]["shutdown"] and all(
        row["server_pid"] == info["pid"] and row["authority_epoch"] == info["authority_epoch"]
        and row["endpoint"] == info["endpoint"] for row in items), "回覆與內嵌專服不符")
    return summary


def verify_rejection(out, case):
    from b3d.game import data_root
    rejected = {}
    for name in ("authority_epoch", "snapshot"):
        broken = out / ("negative-" + name)
        shutil.copytree(out / "baseline", broken, ignore=shutil.ignore_patterns("*.lock"))
        path = data_root(broken, "main") / "editor/evidence" / ("cli-" + case["case_id"] + ".json")
        bad = load(path)
        if name == "authority_epoch":
            bad["request"]["parameters"][name] = "old"
        else:
            result(bad["reading"])["items"][0]["packet"]["snapshot"] = {}
        write(path, bad)
        view, = result(call(broken, "game.editor.parity", [WORLD], dict(panels=["play"])))["items"]
        reasons = [issue["reason"] for issue in view["issues"] if issue["operation"] == case["operation"]]
        require("invalid_setup" in reasons and case["operation"] not in view["passed"], "錯誤證據未被拒絕")
        rejected[name] = reasons
    return rejected


def bundled(out, group, blender):
    kit = out / "kit"
    sys.path.insert(0, str(kit))
    from b3d import game
    from game.editor import actions, parity
    from m18_verify import compare
    require(__debug__ and Path(sys.executable).resolve() == kit / "python/python.exe", "未使用隨附 Python")
    require(all(Path(m.__file__).resolve().is_relative_to(kit) for m in (game, actions, parity)),
            "未使用隨附 CLI 或編輯器")
    require((kit / SERVER).is_file(), "未封裝專服")
    ctx = Batch(out, group, kit / ".runtime/game/build", blender)
    ctx.seed("game.asset.import", [WORLD], dict(format="gltf", path=str(kit / "game/editor/sample.gltf")))
    test_module(group).build(ctx)
    if group == "network":
        # 發行索引記錄預設海島的交握。開發組的 lighthouse 世界及 seed=7 會產生不同摘要。
        require(ctx.cases[0]["operation"] == "game.net.start", "缺少專服啟動案例")
        ctx.cases[0]["parameters"] = dict(listen="127.0.0.1:0")
    # 表單由同一個外層 session 綁定，避免 UI 內再起第二個伺服器。
    for case in ctx.cases:
        case["case_id"] = "headland-" + case["case_id"]
    write(out / "cases.json", ctx.cases)
    write(out / "skipped.json", ctx.skipped)
    caps = json.loads(subprocess.check_output([kit / "b3d-editor.exe", "capabilities", "--json"], cwd=kit, timeout=45))
    cli = result(call(ctx.path, "game.editor.actions", [], {}))
    require(cli["items"] == caps["items"] == load(out / "actions.json")
            and cli["digest"] == caps["digest"] == ctx.lock["catalog"], "目錄不一致")
    surfaces = {s: exercise(out, group, s, ctx.cases, blender) for s in SURFACES}
    compare(out, group)
    report = load(out / "report.json")
    ui = load(out / "probe/trace.json")
    require(ui["windows"] > 0 and not ui["background"], "沒有互動 Blender 視窗")
    require(report["matched"] == len(ctx.cases), "三入口對等未通過")
    if group == "stream":
        require(len({tuple(row["frame_digests"]) for row in surfaces.values()}) == 1, "逐步可見狀態不同")
        report["rejected"] = verify_rejection(out, ctx.cases[0])
    report.update(surfaces=surfaces, registered_operations=len(cli["items"]), python=sys.version.split()[0])
    write(out / "checked.json", report)


def main():
    sys.path.append(str(ROOT))
    from b3d import m20_archive, m20_stage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--name", required=True, help="新建 .runtime/m18/ 下的短名稱")
    parser.add_argument("--blender", type=Path, default=ROOT / ".runtime/blender/blender.exe")
    args = parser.parse_args()
    require(args.name.isascii() and args.name.isalnum(), "驗收名稱只能含英數字")
    path = args.index.resolve(strict=True)
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == args.sha256, "索引摘要不符")
    index = json.loads(raw)
    editor, = [p for p in index["packages"] if p["product"] == "editor" and p["platform"] == "windows-x64"]
    server, = [p for p in index["packages"] if p["product"] == "server" and p["platform"] == "windows-x64"]
    separate = m20_archive.verify(path.parent / server["filename"], server)
    binary, = [f["sha256"] for f in separate["files"] if f["path"] == "b3d-server.exe"]
    proof = dict(release_id=index["release_id"], index_sha256=args.sha256, platform="windows-x64",
                 editor_sha256=editor["artifact_id"], server_sha256=binary, groups={})
    for group in ("network", "stream"):
        out = ROOT / ".runtime/m18" / (args.name + "-" + group)
        out.mkdir(parents=True, exist_ok=False)
        kit = out / "kit"
        m20_stage.stage(path, args.sha256, editor, path.parent / editor["filename"], kit)
        require(digest(kit / SERVER) == binary, "編輯器內嵌專服與同版獨立專服不符")
        original = tree(kit)
        require(proof.setdefault("tree_sha256", original) == original, "兩份編輯器內容不同")
        python = kit / "python/python.exe"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "B3D_"))}
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", B3D_M18_PYTHON=str(python))
        subprocess.run([python, "-B", "-X", "utf8", SCRIPT, "--bundled", out, group, args.blender.resolve(strict=True)],
                       cwd=kit, env=env, check=True, timeout=600)
        require(tree(kit) == original, "驗收改動了原封副本")
        proof["groups"][group] = load(out / "checked.json")
    require(all(row["handshake"] == index["compatibility"]["network"]
                for row in proof["groups"]["network"]["surfaces"].values()), "網路契約不同")
    require(digest(path) == args.sha256 and digest(path.parent / editor["filename"]) == editor["artifact_id"],
            "驗收期間索引或封包改變")
    write(out / "headland.json", dict(proof, unchanged=True))
    print(out / "headland.json")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--bundled":
        bundled(Path(sys.argv[2]).resolve(strict=True), sys.argv[3], Path(sys.argv[4]))
    else:
        main()
