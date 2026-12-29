"""M18 專案視圖。所有手勢只產生私有草稿或可檢視的領域請求。"""
from itertools import islice
from math import floor, hypot, log2
import tkinter as tk
from tkinter import ttk, simpledialog

if __package__:
    from .widgets_tracks import Tracks
    from .widgets_mesh import MeshPreview
else:
    from widgets_tracks import Tracks
    from widgets_mesh import MeshPreview

BG, CARD, FG, FAINT = "#10141b", "#191f29", "#edf3f8", "#a6b4c6"
MINT, GOLD = "#51ddbf", "#ffc86d"
ID = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
XYZ = (3, 7, 11)


def product(a, b):
    return [sum(a[i+k] * b[k*4+j] for k in range(4)) for i in (0, 4, 8, 12) for j in range(4)]


def inverse(m):
    """含非均勻縮放與鏡射的仿射反轉。"""
    a, b, c, x, d, e, f, y, g, h, i, z = m[:12]
    det = a*(e*i-f*h) + b*(f*g-d*i) + c*(d*h-e*g)
    if abs(det) < 1e-15:
        raise ValueError("父級的矩陣無法反轉")
    rows = [(e*i-f*h, c*h-b*i, b*f-c*e), (f*g-d*i, a*i-c*g, c*d-a*f),
            (d*h-e*g, b*g-a*h, a*e-b*d)]
    return [v/det for u, t, w in rows for v in (u, t, w, -(u*x+t*y+w*z))] + [0, 0, 0, 1]


class Studio(Tracks, MeshPreview, ttk.Frame):
    def __init__(self, parent, on_select, on_change, on_action, on_status):
        super().__init__(parent)
        self.on_select, self.on_change = on_select, on_change
        self.on_action, self.on_status = on_action, on_status
        self.toolbar = ttk.Frame(self)
        self.toolbar.pack(fill="x")
        self.toolbar.pack_propagate(False)
        self.toolbar.bind("<Configure>", self.reflow)
        self.toolbar.bind("<<ThemeChanged>>", self.reflow)
        self.footer = tk.Label(self, bg=CARD, fg=FAINT, anchor="w", padx=8, pady=4, width=1)
        self.footer.pack(side="bottom", fill="x")
        c = self.canvas = tk.Canvas(self, bg=BG, highlightthickness=2, highlightcolor=GOLD,
                                    highlightbackground="#344050", takefocus=True, width=1, height=1)
        c.pack(expand=True, fill="both")
        self.dual = tk.BooleanVar(self, False)
        self.angle = tk.StringVar(self, "斜視")
        self.has_mesh = self.fit_single = False
        self.fit_size = self.scene_key = None
        self.auto_fit = True
        self.axis = tk.StringVar(self, "自由")
        self.snap = tk.StringVar(self, "0.25")
        self.space = tk.StringVar(self, "世界")
        self.width_m = tk.StringVar(self, "6")
        self.pan = [0., 0., 0.]
        self.scale = 40.
        self.panel = self.world = self.mode = ""
        self.cache = {}
        self.drag = self.panning = None
        self.centers = {}
        self.selection = None
        self.marked = set()
        self.frame = 0
        for event, callback in {
            "<Configure>": lambda e: self.draw(), "<ButtonPress-1>": self.press,
            "<B1-Motion>": self.motion, "<ButtonRelease-1>": self.release,
            "<MouseWheel>": self.zoom, "<Escape>": self.cancel, "<Key-f>": self.focus_object,
            "<Home>": lambda e: self.frame_mesh() if self.mode=="scene" else None,
            "<ButtonPress-2>": self.start_pan, "<B2-Motion>": self.move_pan,
            "<KeyPress>": self.key, "<Button-3>": self.context
        }.items():
            c.bind(event, callback)

    def button(self, text, callback):
        ttk.Button(self.toolbar, text=text, width=max(4, len(text)*2),
                   command=callback).pack(side="left", padx=1)

    def reflow(self, event=None):
        """窄視窗與字型放大時依控制項實際寬度換行。"""
        limit = self.toolbar.winfo_width()
        if limit < 10:
            limit = 520
        x = y = height = 0
        for w in self.toolbar.winfo_children():
            if w.winfo_manager() == "pack":
                w.pack_forget()
            width = min(limit, w.winfo_reqwidth()+2)
            if x and x+width > limit:
                x,y,height = 0,y+height+2,0
            w.place(x=x+1,y=y,width=max(1,width-2))
            x += width
            height = max(height,w.winfo_reqheight())
        total = max(1,y+height+1)
        if self.toolbar.winfo_reqheight()!=total:
            self.toolbar.configure(height=total)

    def choice(self, variable, values, width=5):
        ttk.Combobox(self.toolbar, state="readonly", width=width, textvariable=variable,
                     values=values).pack(side="left", padx=1)

    def show(self, panel, world_id, resources, selection=None, revision="", data=None):
        self.drag = self.panning = None
        self.panel, self.world, self.revision = panel, world_id, str(revision)
        self.data = data if isinstance(data, dict) else {}
        self.rows = resources if isinstance(resources, dict) else {r["resource_id"]: r for r in resources}
        self.cache.clear()
        self.selection = selection
        self.marked = {selection} if selection in self.rows else set()
        for w in self.toolbar.winfo_children():
            w.destroy()
        self.mode = "scene"
        self.has_mesh = False
        if panel == "terrain":
            self.mode = "brush"
            self.scale = 0.3
            self.pan = [0., 0., 0.]
            self.stroke = {}
            ttk.Label(self.toolbar, text="道路寬度 m").pack(side="left")
            self.choice(self.width_m, ("2", "4", "6", "8", "12", "24", "48"))
            self.button("清除", self.cancel)
        elif panel in ("gameplay", "material", "audio", "procedural"):
            self.setup_graph()
        elif panel in ("animation", "cinematic", "profile", "play", "effects", "trial"):
            self.setup_tracks()
        else:
            self.has_mesh = any(self.rows[k].get("geometry") for k in self.scene_ids())
            if self.has_mesh:
                key = (self.world,id(self.rows))
                if self.scene_key != key:
                    self.scene_key, self.fit_size = key, None
                    self.auto_fit = self.scale == 40. and self.pan == [0.,0.,0.]
                self.choice(self.angle, ("斜視","俯視","正視"), 4)
                self.toolbar.winfo_children()[-1].bind("<<ComboboxSelected>>", lambda e:self.frame_mesh())
                self.button("全景", self.frame_mesh)
            else:
                self.scale = max(self.scale, 4.)
            self.choice(self.space, ("世界", "局部"), 4)
            self.choice(self.axis, ("自由", "X", "Y", "Z"), 4)
            self.choice(self.snap, ("0", "0.01", "0.1", "0.25", "0.5", "1", "5"), 4)
            ttk.Checkbutton(self.toolbar, text="雙視口", variable=self.dual, command=self.draw).pack(side="left")
            self.button("聚焦", self.focus_object)
            self.button("父級", self.reparent)
        self.reflow()
        self.draw()

    def select(self, resource_id):
        if resource_id != self.selection:
            self.selection = resource_id
            self.marked = {resource_id} if resource_id in self.rows else set()
            if self.mode == "scene":
                self.focus_object() if resource_id not in self.centers else self.draw()

    def local(self, rid):
        r = self.rows[rid]
        m = list(r.get("matrix") or ID)
        p = r.get("position")
        if r.get("field") in ("position", "transform.local.translation_m"):
            p = r.get("value", p)
        if p is not None:
            for i, v in zip(XYZ, p):
                m[i] = v
        return m

    def matrix(self, rid):
        chain = []
        while rid and rid not in self.cache:
            if rid in chain or rid not in self.rows:
                raise ValueError("父級循環或未載入")
            chain.append(rid)
            rid = self.rows[rid].get("parent")
        m = self.cache.get(rid, ID)
        for key in reversed(chain):
            m = self.cache[key] = product(m, self.local(key))
        return m

    def change(self, rid, field, value):
        row = self.rows[rid]
        return dict(world_id=self.world, resource_id=rid, field=field, value=value, layer="override",
                    **{k: row[k] for k in ("scene_id", "mount_id") if row.get(k)})

    def reparent(self):
        if not self.marked:
            return self.on_status("請先選取物件，可按住 Shift 多選")
        parent = simpledialog.askstring("重設父級", "父物件 ID，留空解除。保留世界矩陣。", parent=self)
        if parent is None:
            return
        parent = parent.strip() or None
        try:
            inv = inverse(self.matrix(parent))
            ptr = parent
            while ptr:
                if ptr in self.marked:
                    raise ValueError("父物件不可指向自身或子孫")
                ptr = self.rows[ptr].get("parent")
            changes = []
            for rid in sorted(self.marked):
                changes.extend((self.change(rid, "parent", parent),
                                self.change(rid, "matrix", product(inv, self.matrix(rid)))))
            self.on_change(changes)
        except ValueError as err:
            self.on_status(str(err))

    def draw(self):
        if not self.mode:
            return
        c = self.canvas
        self.w, self.h = c.winfo_width(), c.winfo_height()
        self.frame += 1
        c.delete("all")
        self.hits = {}
        self.centers.clear()
        if self.mode == "graph":
            return self.draw_graph()
        if self.mode == "tracks":
            return self.draw_tracks()
        self.views = 2 if self.mode == "scene" and self.dual.get() else 1
        self.fit_mesh()
        for i in range(self.views):
            self.draw_view(i)
        if self.mode == "brush":
            hint = "拖曳選取重算區域  ·  256 m / 格  ·  放開預覽計畫"
        elif self.marked:
            hint = f"{self.selection}   × {len(self.marked)}    方向鍵微調   F 聚焦"
        else:
            hint = "Shift 多選    中鍵平移    滾輪縮放    方向鍵微調"
        self.footer.configure(text=hint)

    def origin(self, view):
        if self.has_mesh:
            return self.project((0,0,0),view)[:2]
        return ((view+.5)*self.w/self.views-self.pan[0]*self.scale,
                self.h/2+self.pan[view+1]*self.scale)

    def draw_view(self, view):
        c = self.canvas
        x0, x1 = self.w*view/self.views, self.w*(view+1)/self.views
        ox, oy = self.origin(view)
        step = 256 if self.mode == "brush" else 2**round(log2(48/self.scale))
        size = step*self.scale
        grid = ((0, x0, x1, ox), (1, 0, self.h, oy))
        if self.has_mesh and self.angle_for(view)=="斜視":
            self.slanted_grid(view,x0,x1,step)
            grid = ()
        for dim, lo, hi, off in grid:
            for n in range(floor((lo-off)/size)+1, floor((hi-off)/size)+1):
                p = off+n*size
                line = (p, 0, p, self.h) if not dim else (x0, p, x1, p)
                c.create_line(*line, fill="#222b37" if n else ("#375950", "#704043")[dim])
        if self.mode == "brush":
            for x, y in self.stroke:
                left, bottom = ox+x*size, oy-y*size
                c.create_rectangle(left, bottom-size, left+size, bottom, fill="#21564f", outline=MINT)
                if size > 42:
                    c.create_text(left+size/2, bottom-size/2, text=f"{x},{y}", fill=FG)
        else:
            covered = self.draw_mesh(view,x0,x1) if self.has_mesh else set()
            visible = dict.fromkeys(islice(self.rows, 512))
            for rid in sorted(self.marked):
                visible.pop(rid, None)
                visible[rid] = None
            for rid in visible:
                if rid in covered or not self.rows[rid].get("visible", True):
                    continue
                try:
                    m = self.matrix(rid)
                except ValueError:
                    continue
                x, y = round(ox+m[3]*self.scale), round(oy-m[7+view*4]*self.scale)
                if self.has_mesh:
                    x,y = map(round,self.project([m[j] for j in XYZ],view)[:2])
                if not (x0+8 <= x < x1-8 and 28 < y < self.h-8):
                    continue
                selected = rid in self.marked
                ink = GOLD if selected else MINT
                if not view:
                    self.centers[rid] = (x, y)
                icon = c.create_polygon(x, y-8, x+9, y-3, x+9, y+5, x, y+10, x-9, y+5, x-9, y-3,
                                        outline=ink, width=2, fill="#59452f" if selected else "#225751")
                self.hits[icon] = rid, view, self.frame
                if selected or len(visible) <= 16:
                    anchor = "e" if x > (x0+x1)/2 else "w"
                    c.create_text(x+(-13 if anchor == "e" else 13), y-3, anchor=anchor,
                                  text=str(self.rows[rid].get("name") or rid)[:16], fill=ink)
            if not visible:
                c.create_text((x0+x1)/2, self.h/2-26, text="尚未載入場景資源", fill=FAINT)
        c.create_rectangle(x0, 0, x1, 24, fill=CARD, outline="")
        angle = {"斜視":"斜視 30°", "俯視":"俯視 XY", "正視":"正視 XZ"}[self.angle_for(view)]
        c.create_text(x0+10, 12, anchor="w", fill=FG, text=f"{angle}   {step:g} m   {self.world}")
        if view:
            c.create_line(x0, 0, x0, self.h, fill="#4b5a69", width=2)

    def focus_object(self, event=None):
        if self.mode != "scene":
            return
        if self.has_mesh and self.rows.get(self.selection,{}).get("geometry"):
            return self.frame_mesh(True)
        try:
            m = self.matrix(self.selection)
            self.pan = [m[i] for i in XYZ]
            self.draw()
        except ValueError as err:
            self.on_status(str(err))

    def zoom(self, event):
        factor = 1.2 if event.delta > 0 else 1/1.2
        if self.mode == "tracks":
            self.tick_scale = min(100., max(.001, self.tick_scale*factor))
        elif self.mode == "graph":
            self.graph_scale = min(2., max(.25, self.graph_scale*factor))
        elif self.has_mesh:
            self.auto_fit = False
            self.scale = min(800., max(.000001,self.scale*factor))
        else:
            self.scale = min(2 if self.mode == "brush" else 800, max(.04, self.scale*factor))
        self.draw()

    def start_pan(self, e):
        self.panning = e.x, e.y

    def move_pan(self, e):
        if not self.panning:
            return
        dx, dy = e.x-self.panning[0], e.y-self.panning[1]
        self.start_pan(e)
        if self.mode == "graph":
            self.shift[0] += dx
            self.shift[1] += dy
        elif self.mode == "tracks":
            self.first_tick = max(0., self.first_tick-dx/self.tick_scale)
        elif self.has_mesh:
            self.auto_fit = False
            view = int(self.views == 2 and e.x >= self.w/2)
            delta = self.delta(-dx,dy,view)
            self.pan = [v+d/self.scale for v,d in zip(self.pan,delta)]
        else:
            self.pan[0] -= dx/self.scale
            self.pan[1+int(self.views == 2 and e.x >= self.w/2)] += dy/self.scale
        self.draw()

    def press(self, e):
        self.canvas.focus_set()
        self.drag = None
        if self.mode == "graph":
            return self.graph_press(e)
        if self.mode in ("tracks", "brush"):
            self.drag = (e.x, e.y)
            return self.motion(e)
        for item in reversed(self.canvas.find_overlapping(e.x-2, e.y-2, e.x+2, e.y+2)):
            if item in self.hits:
                rid, view, frame = self.hits[item]
                if frame != self.frame:
                    return self.draw()
                if e.state & 1:
                    self.marked.symmetric_difference_update({rid})
                elif rid not in self.marked:
                    self.marked = {rid}
                if rid in self.marked:
                    self.selection = rid
                    self.on_select(rid)
                    self.drag = (e.x, e.y, view)
                self.draw()
                return

    def motion(self, e):
        if not self.drag:
            return
        if self.mode == "graph":
            return self.graph_motion(e)
        if self.mode == "tracks":
            return self.seek(round(self.first_tick+(e.x-92)/self.tick_scale))
        if self.mode == "brush":
            ox, oy = self.origin(0)
            size = 256*self.scale
            x, y = self.drag
            # 滑鼠快速跨格時，仍保留中途經過的分區。
            steps = max(1, round(2*hypot(e.x-x, e.y-y)/size))
            for i in range(steps+1):
                u, v = x+(e.x-x)*i/steps, y+(e.y-y)*i/steps
                self.stroke[floor((u-ox)/size), floor((oy-v)/size)] = True
            self.drag = (e.x, e.y)
            return self.draw()
        self.translate(e.x-self.drag[0], self.drag[1]-e.y, self.drag[2], False)

    def release(self, e):
        if not self.drag:
            return
        start, self.drag = self.drag, None
        if self.mode == "graph":
            return self.graph_release(e, start)
        if self.mode == "tracks":
            return
        if self.mode == "brush":
            return self.on_action("game.world.plan", {"parameters": {"road_width": float(self.width_m.get())},
                                  "cells": [f"{x},{y}" for x, y in self.stroke]})
        dx, dy = e.x-start[0], start[1]-e.y
        self.canvas.delete("preview")
        if hypot(dx, dy) >= 2:
            self.translate(dx, dy, start[2], True)

    def translate(self, dx, dy, view, done):
        self.canvas.delete("preview")
        changes = []
        axis, snap = self.axis.get(), float(self.snap.get())
        for rid in sorted(self.marked):
            try:
                parent = self.rows[rid].get("parent")
                pm = self.matrix(parent)
                while parent and parent not in self.marked:
                    parent = self.rows[parent].get("parent")
                if parent:
                    continue
                m = list(self.matrix(rid)) if self.space.get() == "世界" else self.local(rid)
                move = self.delta(dx,dy,view) if axis=="自由" else (dx,dy,dy)
                for i, d in enumerate(move):
                    if d and axis in ("自由", "XYZ"[i]):
                        value = m[XYZ[i]] + d/self.scale
                        m[XYZ[i]] = round(value/snap)*snap if snap else value
                local = product(inverse(pm), m) if self.space.get() == "世界" else m
                pos = [round(local[k], 9) for k in XYZ]
                if pos == [round(self.local(rid)[k], 9) for k in XYZ]:
                    continue
                field = self.rows[rid].get("field")
                changes.append(self.change(rid, field if field == "transform.local.translation_m" else "position", pos))
                if not done:
                    world = product(pm, local)
                    for i in range(self.views):
                        ox, oy = self.origin(i)
                        x, y = ox+world[3]*self.scale, oy-world[7+4*i]*self.scale
                        if self.has_mesh:
                            x,y = self.project([world[j] for j in XYZ],i)[:2]
                        self.canvas.create_oval(x-11, y-11, x+11, y+11, outline=GOLD, width=2, tags="preview")
                    self.footer.configure(text=f"{rid}    局部 {pos} m    Esc 取消")
            except ValueError as err:
                return self.on_status(str(err))
        if done and changes:
            self.on_change(changes)

    def cancel(self, event=None):
        self.drag = None
        if self.mode == "brush":
            self.stroke.clear()
        if self.mode == "graph":
            self.connect = None
        self.draw()

    def key(self, e):
        if self.mode == "scene":
            if e.keysym.lower() in ("x", "y", "z"):
                self.axis.set(e.keysym.upper() if self.axis.get() != e.keysym.upper() else "自由")
            elif e.keysym in ("Left", "Right", "Down", "Up"):
                step = (float(self.snap.get()) or .01)*self.scale
                self.translate(step*((e.keysym=="Right")-(e.keysym=="Left")),
                               step*((e.keysym=="Up")-(e.keysym=="Down")), 0, True)
        elif self.mode == "tracks" and e.keysym in ("Left", "Right"):
            self.seek(self.tick + (1 if e.keysym == "Right" else -1))

    def context(self, e):
        if self.mode == "graph":
            self.graph_menu(e)
        else:
            self.cancel()
