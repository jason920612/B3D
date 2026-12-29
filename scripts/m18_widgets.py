"""M18 圖形元件的手勢與請求測試，使用透明的實際 Tk 視窗，無專案寫入。"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tkinter as tk
from game.editor.widgets import Studio
from game.editor.desktop import scene_rows, setup_style
from b3d.m8_exchange import import_asset


def screenshot(window, path):
    """只擷取測試建立的 Tk HWND，避免其他桌面資料進入驗收圖。"""
    import ctypes as ct
    from PIL import Image
    window.update_idletasks()
    width, height = window.winfo_width(), window.winfo_height()
    api, g = ct.windll.user32, ct.windll.gdi32
    hwnd = window.winfo_id()
    screen = api.GetDC(hwnd)
    mem = g.CreateCompatibleDC(screen)
    bmp = g.CreateCompatibleBitmap(screen, width, height)
    prev = g.SelectObject(mem, bmp)
    try:
        assert api.PrintWindow(hwnd, mem, 3)
        raw = ct.create_string_buffer(4 * width * height)
        assert g.GetBitmapBits(bmp, len(raw), raw)
        Image.frombytes("RGB", (width, height), raw.raw, "raw", "BGRX").save(path)
    finally:
        g.SelectObject(mem, prev)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        api.ReleaseDC(hwnd, screen)
def fail(kind, exc, tb):
    errors.append(exc)

errors = []
root = tk.Tk()
setup_style(root)
root.report_callback_exception = fail
root.geometry("800x600")
root.attributes("-alpha",0)
changes, actions, selected, issues = [], [], [], []
s = Studio(root, selected.append, changes.extend, lambda a,b: actions.append((a,b)), issues.append)
s.pack(fill="both", expand=True)
root.update()
r = [{"resource_id":"door","parent":"pillar","field":"position","value":[1,0,0]}, {"resource_id":"pillar","matrix":[0,-1,0,0,1,0,0,0,0,0,1,0,0,0,0,1]}]
s.show("level", "A", r, revision="test")
root.update()
s.dual.set(True)
s.draw()
def gesture(x,y,u,v,cancel=False):
    c = s.canvas
    c.event_generate("<ButtonPress-1>", x=int(x),y=int(y))
    c.event_generate("<B1-Motion>", x=int(u),y=int(v))
    if cancel: s.cancel()
    c.event_generate("<ButtonRelease-1>", x=int(u),y=int(v))
    root.update()
x,y = s.centers["door"]
gesture(x,y,x+40,y,True)
assert not changes
gesture(x,y,x+40,y)
assert changes[-1]["value"] == [1,-1,0],changes
s.key(SimpleNamespace(keysym='Up'))
assert changes[-1]['value'] == [1.25,0,0]
assert selected[-1]=="door"
s.space.set("局部")
gesture(x,y,x+40,y)
assert changes[-1]["value"] == [2,0,0],changes
for p in ("assets","project","level","prefab","lighting","physics","navigation","ui","terrain","gameplay","material","audio","procedural","animation","cinematic","effects","play","profile"):
    s.show(p,"A",r)
    root.update()
    if p=="terrain":
        gesture(150,150,270,170)
        assert actions[-1][0]=="game.world.plan"
    if p=="material":
        s.graph_request()
        assert actions[-1][0]=="game.material.compile"
    if p=="procedural":
        s.swap_terrain()
        s.graph_request()
        assert actions[-1][1]["parameters"]["graph"]["terrain"]["op"]=="island.lowlands@1.0.0"
s.show("gameplay","A",r,data={"source":{"nodes":[{"node_id":k,"type":"n"} for k in "abc"],"edges":[]},"types":{"n":{"in":{"t":"tick"},"out":{"s":"tick"}}}})
root.update()
x,y,_ = s.ports[("a","out","s")]
u,v,_ = s.ports[("b","in","t")]
gesture(x,y,u,v)
assert len(s.edges)==1
s.wire("b","s","a","t")
assert len(s.edges)==1 and len(issues)==1
s.graph_request()
assert actions[-1][1]["changes"][0]["source"]["edges"][0]["to"]["node_id"]=="b"
s.show("audio","A",r,data={"source":{"buses":{"master":{"to":"","gain_db":0},"sfx":{"to":"master","gain_db":-3}}}})
s.graph_request()
assert actions[-1][1]["changes"]["buses"]["sfx"]["gain_db"]==-3
s.show("profile","A",r,data={"timeline":{"events":[{"tick":6,"action":"shoot","divergence":True}]}})
s.next_event()
assert s.tick==6
s.show("cinematic","A",r)
s.seek(30)
with patch("tkinter.simpledialog.askstring", side_effect=["camera", '"wide"']):
    s.add_key()
assert actions[-1][0]=="game.animation.compile"
assert actions[-1][1]["sequence_ref"]["tracks"][0]["keys"] == [{"tick":30,"value":"wide"}]
s.show("animation","A",r,data=actions[-1][1])
s.seek(12)
with patch("tkinter.simpledialog.askstring", return_value="step"):
    s.add_marker()
assert actions[-1][1]["graph_ref"]["markers"] == [{"id":"step", "tick":12}]
sample = Path(__file__).resolve().parents[1]/"game"/"editor"/"sample.gltf"
resources = scene_rows(import_asset(sample, {"format":"gltf"}))
s.dual.set(False)
s.space.set("世界")
s.scale = 40.
s.pan = [0.,0.,0.]
s.show("level","harbor",resources)
root.update()
assert s.has_mesh and len(s.canvas.find_withtag("mesh"))>100
assert s.centers["door"] != s.centers["roof"]
x,y = s.centers["door"]
gesture(x,y,x,y)
assert selected[-1]=="door", selected
if "--snapshot" in sys.argv:
    folder = Path(".runtime/m18/widgets")
    folder.mkdir(parents=True,exist_ok=True)
    root.attributes("-alpha",1)
    root.update()
    screenshot(root,folder/"single.png")
s.dual.set(True)
s.draw()
assert set(hit[1] for hit in s.hits.values())=={0,1}
if "--snapshot" in sys.argv:
    screenshot(root,folder/"dual.png")
before=s.scale
s.focus_object()
assert s.scale>before
if "--snapshot" in sys.argv:
    screenshot(root,folder/"door.png")
s.zoom(SimpleNamespace(delta=-120))
s.angle.set("俯視")
s.frame_mesh()
assert s.angle_for(0)=="俯視"
root.geometry("330x560")
root.update()
controls=s.toolbar.winfo_children()
assert len({w.winfo_y() for w in controls})>1
assert all(w.winfo_x()+w.winfo_width()<=s.toolbar.winfo_width() for w in controls)
assert all(w.winfo_y()+w.winfo_height()<=s.toolbar.winfo_height() for w in controls)
assert not errors, errors
print("PASS", len(changes), "local drafts,", len(actions), "requests, 1 rejected cycle")
root.destroy()
