"""以互動 Blender 面板執行共用案例，保存實際 CLI 封包及獨立操作軌跡。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    stage = path.with_suffix(".tmp")
    stage.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")
    # Windows 檢閱工具仍持有上一個檢查點時，保留完整新檔並稍後再換名。
    for attempt in range(30):
        try:
            stage.replace(path)
            break
        except PermissionError:
            if attempt == 29:
                raise
            time.sleep(.1)


def probe(out):
    import bpy

    wm = bpy.context.window_manager
    studio = bpy.app.driver_namespace["b3d_m18"]
    cases = read(out / "cases.json")
    catalog = cases is None
    if catalog:
        cases = sorted((dict(panel=p, operation=name) for name, spec in studio.actions.items()
                        for p in spec["panels"]), key=lambda case: case["panel"])
        write(out / "cases.json", cases)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    config = studio.client.config
    workspace = Path(config["workspace"])
    os.environ["B3D_M18_PYTHON"] = config["python"]
    trace = dict(surface="blender", build=bpy.app.build_hash.decode(), version=bpy.app.version_string,
                 background=bpy.app.background, windows=len(wm.windows), cases=[])
    journal = out / "blender.jsonl"
    if trace["background"] or not trace["windows"] or not hasattr(bpy.types, "B3D_PT_editor"):
        raise RuntimeError("Blender 面板尚未啟動")

    def redraw():
        studio.drawn_actions = None
        for area in wm.windows[0].screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
        deadline = time.monotonic() + 2
        while studio.drawn_actions is None:
            if time.monotonic() >= deadline:
                raise TimeoutError("Blender 未繪製 B3D 面板")
            yield
        panel, query, page, buttons, form = studio.drawn_actions
        if (panel, query, page) != (wm.ge_panel, wm.ge_search, wm.ge_page):
            raise RuntimeError("面板頁面與控制項不符")
        return buttons, form

    def submit(case, row, index):
        name, panel = case["operation"], case["panel"]
        start = time.monotonic()
        if name not in studio.actions:
            raise ValueError(f"未登錄動作 {name}")
        wm.ge_panel = panel
        wm.ge_search = name
        if catalog or "case_id" in case:
            wm.ge_search = ""
            names = [key for key, spec in studio.actions.items() if panel in spec["panels"]]
            wm.ge_page = names.index(name) // 8
            buttons, _ = yield from redraw()
            if name not in buttons:
                raise RuntimeError(f"面板缺少動作 {name}")
        if "FINISHED" not in bpy.ops.b3d.editor(action=name):
            raise RuntimeError(studio.status)
        if wm.ge_action != name or wm.ge_panel != panel:
            raise RuntimeError(f"未選取 {name}")
        interaction = dict(panel=wm.ge_panel, operator="b3d.editor", actions=[name],
                           search=wm.ge_search, window=wm.windows[0].scene.name, index=index)
        row.update(interaction=interaction)
        if catalog or "case_id" in case:
            buttons, form = yield from redraw()
            if name not in buttons or form != name:
                raise RuntimeError(f"表單或動作未顯示 {name}")
            interaction.update(page=wm.ge_page, buttons=buttons, selected_operation=form)
        if catalog:
            row.update(selected=True)
            return
        wm.ge_params = json.dumps(case["parameters"], ensure_ascii=False, allow_nan=False)
        wm.ge_targets = ",".join(case.get("targets", []))
        wm.ge_base = case.get("base_revision") or ""
        offset = journal.stat().st_size if journal.exists() else 0
        if "FINISHED" not in bpy.ops.b3d.editor(action="run") or not studio.job:
            raise RuntimeError(studio.status)
        interaction["actions"].append("run")
        yield
        response = studio.reply
        with journal.open("rb") as stream:
            stream.seek(offset)
            rows = [json.loads(line) for line in stream if line.strip()]
        request, = [v["request"] for v in rows if v.get("request", {}).get("operation") == name]
        row.update(request=request, response=response)
        interaction.update(status=studio.status, elapsed_ms=round((time.monotonic()-start)*1000, 2))
        if (request["request_id"] != response.get("request_id") or request["parameters"] != case["parameters"]
                or request.get("targets", []) != case.get("targets", [])):
            raise ValueError(f"{name} 請求或回覆不符")
        if "case_id" in case:
            from m18_matrix import record
            record(workspace, case, row)

    def drive(cases):
        for index, case in enumerate(cases):
            row = dict(panel=case["panel"], operation=case["operation"])
            if catalog:
                row["selected"] = False
            if "case_id" in case:
                row["case_id"] = case["case_id"]
            if "setup" in case:
                row["setup"] = case["setup"]
            try:
                yield from submit(case, row, index)
            except Exception as exc:
                if not catalog and "case_id" not in case:
                    raise
                row["driver_error"] = repr(exc)
            trace["cases"].append(row)
            if row["operation"] == "game.editor.open" and "driver_error" in row:
                write(out / "trace.json", trace)
                break
            if index % 10 == 0 or index == len(cases)-1 or "case_id" not in case and not catalog:
                write(out / "trace.json", trace)
            if index in (0, len(cases)-1):
                bpy.ops.screen.screenshot(filepath=str(out / f"case-{index:02}.png"))

    def run():
        from m18_live import live
        with live(workspace,cases) as batch:
            yield from drive(batch)

    steps = run()

    def tick():
        try:
            if not studio.job:
                with bpy.context.temp_override(window=wm.windows[0]):
                    next(steps)
            return .03 if not studio.job else .1
        except StopIteration:
            pass
        except Exception:
            (out / "probe-error.txt").write_text(traceback.format_exc(), encoding="utf8")
        bpy.ops.wm.quit_blender()

    bpy.app.timers.register(tick, first_interval=.75)


def launch(out):
    config = read(out / "config.json")
    binary = config.get("blender") or ROOT / ".runtime/blender/blender.exe"
    cmd = [str(binary), "--factory-startup", "--disable-autoexec", "--threads", "2",
           "--window-geometry", "0", "0", "980", "700", "--python-exit-code", "1",
           "--python", str(ROOT / "game/editor/blender.py"), "--python", str(Path(__file__).resolve()),
           "--", str(out / "config.json")]
    env = {k:v for k,v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
    env.update(BLENDER_USER_RESOURCES=str(out / "prefs"), TEMP=str(out), TMP=str(out))
    with (out / "blender.log").open("wb") as log:
        subprocess.run(cmd, cwd=out, env=env, check=True, timeout=885, stdout=log, stderr=log)
    if (out / "probe-error.txt").exists():
        raise RuntimeError((out / "probe-error.txt").read_text(encoding="utf8"))
    if len(read(out / "trace.json")["cases"]) != len(read(out / "cases.json")):
        raise ValueError("未完成所有案例")


def main():
    from collab_demo import isolated
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cases", type=Path)
    mode.add_argument("--catalog-mode", action="store_true", help="逐項選取工作區內的動作，不執行表單")
    for key in ("config", "output"):
        parser.add_argument("--"+key, required=True, type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("輸出目錄必須為空")
    config = read(args.config)
    config.update(journal=str(out), surface="blender", ready=str(out / "ready"))
    config.setdefault("python", sys.executable)
    write(out / "config.json", config)
    cases = None if args.catalog_mode else read(args.cases)
    if not args.catalog_mode and (not isinstance(cases, list) or not cases):
        parser.error("cases 必須為非空陣列")
    write(out / "cases.json", cases)
    isolated(out, Path(__file__).resolve(), timeout=900)
    print(out / "trace.json")
    rows = read(out / "trace.json")["cases"]
    if args.catalog_mode:
        return int(not rows or any(row.get("selected") is not True for row in rows))
    return int(any("driver_error" in row or row.get("response", {}).get("success") is not True
                   for row in rows if "case_id" in row))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        probe(Path(sys.argv[sys.argv.index("--")+1]).parent)
    elif len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1])
        try:
            launch(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
    else:
        raise SystemExit(main())
