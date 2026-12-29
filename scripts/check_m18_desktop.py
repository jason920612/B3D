"""M18-A06、A07 的本機桌面探針。建立隔離資料，無須 Blender。"""
from time import perf_counter, sleep
started = perf_counter()
import argparse
import json
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import multiprocessing

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from game.editor.desktop import create_window, PANELS
from b3d import m8_store, m8_compile
from b3d.game_commands_m10 import COMMANDS


def node(i):
    x, y = (i % 20)*2, (i // 20)*2
    return {"name": "Door" if not i else "Tower %06d" % i, "matrix":[1,0,0,x, 0,1,0,y, 0,0,1,y, 0,0,0,1],
            "mesh": None, "materials": [], "visible": True, "parent":None, "source":{}, "components":{}}


class Probe:
    """本機顯示測試以記憶體取代服務傳輸。寫入及試玩另由整合驗收。"""
    actions = [{"operation":"game.play.start","panels":["play"], **COMMANDS["game.play.start"]}]

    def __init__(self):
        self.play = []
        self.drafts = []

    def scene(self, world):
        return {"nodes": {f"n{i}": node(i) for i in range(100000 if world=="city" else 1)}}

    def checkpoint(self, changes, **kwargs):
        self.drafts.append(changes)
        return {"success":True, "result":{"items":[{"checkpoint_id":"in-memory"}]}}

    def run(self, op, targets, parameters, **kwargs):
        self.play.append((op, targets, parameters))
        return {"success":True, "result":{"items":[]}}
    

def summary(samples):
    ordered = sorted(samples)
    return {k:round(v, 3) for k, v in dict(min=min(samples), median=statistics.median(samples),
                                          p95=ordered[(len(ordered)*95+99)//100-1], max=max(samples)).items()}


def compile_fixture(tmp):
    folder = tmp / "assets"
    scene = dict(nodes={f"n{i}": node(i) for i in range(192)}, meshes={}, materials={}, textures={})
    path = tmp / "source.json"
    path.write_text(json.dumps(scene), encoding="utf-8")
    asset = m8_store.publish(folder, "coast", scene, path, {"format":"gltf"}, None)
    params = {"sources":[{"asset_id":"coast","revision":asset["revision"]}], "private":True}
    return lambda: m8_compile.compile_assets(folder, "city", params)


def compile_loop(folder, ready, stop, result):
    """與 GUI 分開 Python 直譯器，符合實際編譯工作者的排程方式。"""
    jobs = []
    try:
        compile_asset = compile_fixture(Path(folder))
        while not stop.is_set():
            ready.set()
            t0 = perf_counter()
            reply = compile_asset()
            assert reply["manifest_digest"]
            jobs.append((perf_counter()-t0)*1000)
        result.send((jobs, None))
    except Exception as exc:
        result.send((jobs, repr(exc)))
    finally:
        ready.set()
        result.close()


def check(opts):
    ui_errors, probe = [], Probe()
    app = create_window(dict(targets=["city","harbor"],workspace="M18 desktop probe",panel="level"), probe)
    app.report_callback_exception = lambda typ, val, tb: ui_errors.append(str(val))
    initial = perf_counter()
    def flush():
        deadline = perf_counter()+180
        while any(d.pending for d in app.docs):
            app.update()
            sleep(.005)
            assert perf_counter()<deadline
        app.update()
        assert not ui_errors, ui_errors
    flush()
    loaded = perf_counter()
    print("loaded", loaded-started, file=sys.stderr, flush=True)
    assert len(app.doc.resources)==100000 and len(app.assets.get_children())==96
    assert app.doc.world=="city"
    app.worlds.select(1)
    app.update()
    assert app.doc.world=="harbor"
    for i in range(len(PANELS)):
        app.panel.current(i)
        app.change_panel()
        app.update()
    app.worlds.select(0)
    app.update()
    assert app.doc.world=="city" and app.doc.panel=="level"
    print("panels", perf_counter()-started, file=sys.stderr, flush=True)
    studio = app.studio
    studio.scale = 32.
    studio.dual.set(True)
    studio.draw()
    app.update()
    assert studio.views==2 and len(studio.centers)>=2
    if opts.out:
        from PIL import ImageGrab
        opts.out.mkdir(parents=True,exist_ok=True)
    def preview(name):
        if opts.out:
            app.update()
            try:
                shot = ImageGrab.grab(window=app.winfo_id())
            except TypeError:
                raise RuntimeError("截圖需 Pillow 11.2.1 以上")
            shot.save(opts.out / (name+".png"))
    app.focus_force()
    app.update()
    app.event_generate("<Control-f>")
    app.update()
    assert app.focus_get()==app.find, app.focus_get()
    for key in "door":
        app.find.event_generate(f"<KeyPress-{key}>")
    app.find.event_generate("<Return>")
    app.update()
    assert app.doc.selection==("n0",), app.doc.selection
    app.event_generate("<Control-e>")
    app.update()
    assert app.focus_get()==app.value
    app.value.event_generate("<Control-a>")
    for key in ("bracketleft", "1", "comma", "0", "comma", "0", "bracketright"):
        app.value.event_generate("<KeyPress-"+key+">")
    app.value.event_generate("<Control-Return>")
    flush()
    assert probe.drafts and probe.drafts[-1][0]["value"]==[1,0,0], (app.value.get("1.0","end"),probe.drafts)
    app.event_generate("<F5>")
    flush()
    assert probe.play[-1][0]=="game.play.start"
    app.event_generate("<F8>")
    app.update()
    assert app.focus_get()==app.errors
    app.filter.set("")
    app.filter_rows()
    app.bottom.select(1)
    app.update()
    preview("studio")
    print("keyboard", perf_counter()-started, file=sys.stderr, flush=True)
    samples, drag = [], []
    with tempfile.TemporaryDirectory(prefix="m18-perf-") as folder:
        ctx = multiprocessing.get_context("spawn")
        ready, stop = ctx.Event(), ctx.Event()
        reader, writer = ctx.Pipe(duplex=False)
        worker = ctx.Process(target=compile_loop, args=(folder,ready,stop,writer))
        worker.start()
        writer.close()
        try:
            while not ready.wait(.03):
                app.update()
                assert worker.is_alive(), worker.exitcode
            for i in range(opts.count):
                if i % 50 == 0:
                    print("iteration", i, perf_counter()-started, file=sys.stderr, flush=True)
                rid = ("n0","n2")[i % 2]
                x, y = studio.centers[rid]
                t0 = perf_counter()
                studio.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
                app.update_idletasks()
                samples.append(1000*(perf_counter()-t0))
                assert studio.selection == rid and studio.drag
                t0 = perf_counter()
                studio.canvas.event_generate("<B1-Motion>", x=x+14, y=y+12)
                app.update_idletasks()
                drag.append(1000*(perf_counter()-t0))
                assert studio.canvas.find_withtag("preview")
                studio.cancel()
                app.update()
                assert not studio.drag
        finally:
            stop.set()
            jobs, failure = reader.recv()
            reader.close()
            worker.join()
        assert not failure, failure
        assert jobs
    scales = []
    for i in (0,2,3):
        app.zoom.current(i)
        app.scale_ui()
        app.update()
        scales.append([app.zoom.get(), app.studio.winfo_width(), app.studio.winfo_height()])
        preview("scale-"+app.zoom.get()[:-1])
    flush()
    report = {"platform":platform.platform(), "python":platform.python_version(), "tk":app.tk.call("info","patchlevel"),
              "screen_px":[app.winfo_screenwidth(),app.winfo_screenheight()],
              "startup_ms":round((initial-started)*1000,2), "loaded_ms":round((loaded-started)*1000,2),
              "nodes":100000,"views":studio.views,"samples":opts.count,"selection_ms":summary(samples),
              "drag_preview_ms":summary(drag),"asset_compiles":len(jobs),"asset_compile_ms":summary(jobs),
              "panel_switches":len(PANELS),"scales_and_viewport_px":scales,
              "keyboard":["Ctrl+F","door","Return","Ctrl+E","[1,0,0]","Ctrl+Return","F5","F8"],
              "scope":"Tk events and idle redraw, private M8 background compile, in-memory scene/checkpoint/play service"}
    try:
        import psutil
        report["peak_working_set_bytes"] = getattr(psutil.Process().memory_info(),"peak_wset",None)
    except ImportError:
        pass
    app.close_window()
    if opts.out:
        (opts.out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--count",type=int,default=200)
    parser.add_argument("--out",type=Path)
    check(parser.parse_args())

