"""B3D 獨立工作區。Tk 僅負責呈現與輸入，資料操作交由同一份 CLI 目錄。"""
from __future__ import annotations

import json
import sys
import threading
import queue
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime

if __package__:
    from .widgets import Studio
else:
    from widgets import Studio

PANELS = dict(zip(
    "project assets level terrain procedural prefab material lighting physics effects animation cinematic gameplay ui audio navigation play profile".split(),
    "專案 資產 關卡 地形 生成 預製 材質 燈光 物理 特效 動畫 過場 玩法 介面 音訊 導航 試玩 效能".split()))
BG, CARD, SUB, BORDER = "#10141b", "#191f29", "#222b37", "#344050"
FG, MUTED, ACCENT, GOLD = "#edf3f8", "#a6b4c6", "#51ddbf", "#ffc86d"
PAGE = 96
POSITION = "transform.local.translation_m"


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)


def text_area(parent, height=5, editable=False):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    box = tk.Text(frame, bd=0, padx=8, pady=6, undo=editable, width=12, height=height,
                  font="B3DCode", wrap="char", background=BG, foreground=FG,
                  highlightcolor=GOLD, highlightbackground=BORDER, insertbackground=FG,
                  state="normal" if editable else "disabled", takefocus=True)
    bar = ttk.Scrollbar(frame, command=box.yview)
    box.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    box.pack(fill="both", expand=True)
    box.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus_set(), "break")[1])
    box.bind("<Shift-Tab>", lambda e: (e.widget.tk_focusPrev().focus_set(), "break")[1])
    return box


def replace(box, value):
    state = box["state"]
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("1.0", value)
    box.configure(state=state)


def row(parent, side="top"):
    frame = ttk.Frame(parent)
    frame.pack(side=side, fill="x", pady=3)
    return frame


def button(parent, label, command, accent=False, **kwargs):
    btn = ttk.Button(parent, text=label, command=command, width=0, takefocus=True,
                     style="Accent.TButton" if accent else "TButton")
    btn.pack(side="left", padx=2, **kwargs)
    return btn


def tree(parent, **kwargs):
    frame = ttk.Frame(parent)
    frame.pack(expand=True, fill="both")
    view = ttk.Treeview(frame, **kwargs)
    scroll = ttk.Scrollbar(frame, command=view.yview)
    view.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    view.pack(fill="both", expand=True)
    return view


def tab(notebook, label):
    frame = ttk.Frame(notebook, padding=5)
    notebook.add(frame, text=label)
    return frame


def setup_style(root):
    root.configure(bg=BG)
    root.ui_font = tkfont.Font(root=root, name="B3DUI", family="Microsoft JhengHei UI", size=10)
    root.code_font = tkfont.Font(root=root, name="B3DCode", family="Consolas", size=10)
    root.option_add("*Font", "B3DUI")
    root.option_add("*Listbox.background", SUB)
    root.option_add("*Listbox.foreground", FG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=CARD, foreground=FG, bordercolor=BORDER, lightcolor=CARD,
                    darkcolor=CARD, focuscolor=GOLD, font="B3DUI")
    style.configure("TEntry", fieldbackground=BG, insertcolor=FG, padding=5)
    style.configure("TCombobox", fieldbackground=BG, arrowcolor=FG, padding=4)
    style.map("TCombobox", fieldbackground=[("readonly", BG)], foreground=[("readonly", FG)])
    style.configure("Treeview", background=BG, fieldbackground=BG, rowheight=26)
    style.map("Treeview", background=[("selected", "#245451")], foreground=[("selected", FG)])
    style.configure("TNotebook", background=BG, tabmargins=0)
    style.configure("TNotebook.Tab", padding=(10, 6), foreground=MUTED, background=CARD)
    style.map("TNotebook.Tab", background=[("selected", SUB)], foreground=[("selected", ACCENT)])
    style.configure("TButton", background=SUB, padding=(8, 5))
    style.configure("Accent.TButton", background=ACCENT, foreground=BG)
    style.map("TButton", background=[("active", "#3c4c60")],
              foreground=[("disabled", MUTED), ("active", FG)])
    style.configure("TScrollbar", background=BORDER, troughcolor=CARD, arrowcolor=FG)
    for name in ("Treeview", "TEntry", "TCombobox"):
        style.map(name, bordercolor=[("focus", GOLD)])
    style.configure("TPanedwindow", background=BG)
    style.configure("Sash", sashthickness=6, gripcount=0)


@dataclass
class Document:
    world: str
    session: str
    panel: str
    revision: str
    resources: dict = field(default_factory=dict)
    draft: dict = field(default_factory=dict)
    selection: tuple = ()
    result: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    plan: str = ""
    edit: str = ""
    redo: str = ""
    manifest: str = ""
    instance: str = ""
    instance_version: str = ""
    checkpoint: str = ""
    scene: str = ""
    asset_revision: str = ""
    mounts: dict = field(default_factory=dict)
    mount: str = ""
    sources: dict = field(default_factory=dict)
    domains: dict = field(default_factory=dict)
    viewport: dict = field(default_factory=dict)
    command: tuple = ()
    generation: int = 0
    pending: list = field(default_factory=list)
    jobs: queue.Queue = field(default_factory=queue.Queue)


def scene_rows(asset):
    resources = {}
    meshes, materials = asset.get("meshes", {}), asset.get("materials", {})
    for key, node in asset.get("nodes", {}).items():
        matrix = node.get("matrix") or []
        xyz = [matrix[i] for i in (3, 7, 11)] if len(matrix) == 16 else node.get("position", [0, 0, 0])
        source = asset.get("source_map", {}).get(key, {})
        resources[key] = dict(node, resource_id=key, name=node.get("name") or key, field=POSITION,
                              geometry=meshes.get(node.get("mesh")), material_table=materials,
                              value=xyz, fields=source.get("fields", {}), source=source.get("source", node.get("source")))
    return resources


class Desktop(tk.Tk):
    def __init__(self, config, client):
        super().__init__()
        self.config_data, self.client = config, client
        self.actions = {a["operation"]: a for a in client.actions}
        self.results = queue.Queue()
        self.docs = []
        self.page = 0
        self.visible_ids = []
        self.focus_job = None
        self.search_job = None
        self.operation = ""
        self.title("B3D  /  Game Studio    ·    " + str(config["workspace"]))
        self.geometry(f"{min(self.winfo_screenwidth()-40, 1480)}x{min(self.winfo_screenheight()-90, 930)}+12+12")
        self.minsize(820, 520)
        setup_style(self)
        self.base_scale = float(self.tk.call("tk", "scaling"))
        self.protocol("WM_DELETE_WINDOW", self.close_window)
        self._toolbar()
        self.panes = ttk.Panedwindow(self, orient="horizontal")
        self.panes.pack(fill="both", expand=True)
        self.left, self.middle, self.right = [ttk.Frame(self.panes, padding=5) for _ in range(3)]
        for box, weight in zip((self.left, self.middle, self.right), (1, 5, 2)):
            self.panes.add(box, weight=weight)
        self._browser()
        self._center()
        self._inspector()
        self._shortcuts()
        for i, world in enumerate(config["targets"]):
            ids = config.get("editor_session_ids", [])
            session = ids.get(world, "") if isinstance(ids, dict) else ids[i] if i < len(ids) else ""
            rev = config.get("revision", "")
            doc = Document(world, session, config.get("panel", "level"),
                           rev.get(world, "") if isinstance(rev, dict) else rev)
            self.docs.append(doc)
            self.worlds.add(ttk.Frame(self.worlds), text=world)
            threading.Thread(target=self._worker, args=(doc,), daemon=True).start()
        self.doc = self.docs[0]
        self.worlds.bind("<<NotebookTabChanged>>", self.activate)
        self.activate()
        self.after(20, self._poll)
        for item in config.get("recovered", []):
            self.recover(item)
        for doc in self.docs:
            self.reload_scene(doc)

    def _toolbar(self):
        top = ttk.Frame(self, padding=(9, 6))
        top.pack(fill="x")
        ttk.Label(top, text="B3D", foreground=ACCENT, font=("Segoe UI", 15, "bold")).pack(side="left", padx=6)
        ttk.Label(top, text=self.config_data.get("branch", "main"), width=9, foreground=MUTED).pack(side="left")
        self.panel = ttk.Combobox(top, state="readonly", width=16,
                                  values=[f"{i:02}   {v}   /   {k}" for i, (k, v) in enumerate(PANELS.items(), 1)])
        self.panel.pack(side="left", padx=7)
        self.panel.bind("<<ComboboxSelected>>", self.change_panel)
        button(top, "搜尋  Ctrl K", self.search)
        button(top, "預覽差異", self.plan)
        button(top, "提交", self.apply, True)
        button(top, "撤銷", self.undo)
        button(top, "重做", lambda: self.undo(True))
        button(top, "▶ 試玩", self.play)
        button(top, "重排", self.reset_layout)
        self.zoom = ttk.Combobox(top, state="readonly", values=["100%", "125%", "150%", "200%"], width=5)
        self.zoom.current(0)
        self.zoom.bind("<<ComboboxSelected>>", self.scale_ui)
        self.zoom.pack(side="right")
        self.worlds = ttk.Notebook(self, height=1)
        self.worlds.pack(fill="x")
        self.message = ttk.Label(self, padding=(10, 4), foreground=GOLD, anchor="w")
        self.message.pack(fill="x", side="bottom")
        self.version = ttk.Label(self, padding=(10, 3), foreground=MUTED)
        self.version.pack(fill="x", side="bottom")

    def _browser(self):
        heading = row(self.left)
        ttk.Label(heading, text="場景資源", foreground=ACCENT).pack(side="left")
        button(heading, "重新讀取", lambda: self.reload_scene(self.doc))
        self.mounts = ttk.Combobox(self.left, width=12, state="readonly")
        self.mounts.pack(fill="x", pady=2)
        self.mounts.bind("<<ComboboxSelected>>", self.switch_mount)
        self.filter = tk.StringVar()
        self.find = ttk.Entry(self.left, textvariable=self.filter, width=15)
        self.find.pack(fill="x", pady=4)
        self.filter.trace_add("write", self.filter_soon)
        self.find.bind("<Return>", self.first_resource)
        page = row(self.left, "bottom")
        button(page, "‹", lambda: self.turn(-1))
        self.count = ttk.Label(page, foreground=MUTED, anchor="center")
        self.count.pack(side="left", expand=True)
        button(page, "›", lambda: self.turn(1))
        self.assets = tree(self.left, show="tree", selectmode="extended", height=6)
        self.assets.column("#0", width=150, minwidth=20)
        self.assets.bind("<<TreeviewSelect>>", self.tree_select)
        self.assets.bind("<Return>", lambda _: self.edit_field())

    def _center(self):
        self.split = ttk.Panedwindow(self.middle, orient="vertical")
        self.split.pack(fill="both", expand=True)
        self.studio = Studio(self.split, self.select, self.stage, self.populate, self.status)
        self.bottom = ttk.Notebook(self.split)
        self.split.add(self.studio, weight=4)
        self.split.add(self.bottom, weight=1)
        self.output = text_area(tab(self.bottom, "結果"))
        self.diff = text_area(tab(self.bottom, "待提交"))
        self.events = text_area(tab(self.bottom, "事件"))
        tasks = tab(self.bottom, "任務")
        button(row(tasks, "bottom"), "取消排隊中的動作", self.cancel_pending)
        self.tasks = text_area(tasks)
        self.errors = text_area(tab(self.bottom, "診斷"))
        self.bottom.enable_traversal()

    def _inspector(self):
        self.tools = ttk.Notebook(self.right)
        self.tools.pack(fill="both", expand=True)
        inspect = tab(self.tools, "屬性")
        actions = tab(self.tools, "動作")
        self.form = tab(self.tools, "請求")
        guide = tab(self.tools, "說明")
        self.tools.enable_traversal()
        self.identity = ttk.Label(inspect, foreground=ACCENT, anchor="w")
        self.identity.pack(fill="x", pady=6)
        self.prop = ttk.Combobox(inspect, width=15)
        self.prop.pack(fill="x")
        self.prop.bind("<<ComboboxSelected>>", self.read_property)
        self.prop.bind("<Return>", self.read_property)
        self.layer = ttk.Combobox(inspect, state="readonly", values=("override", "source"), width=12)
        self.layer.current(0)
        self.layer.pack(fill="x", pady=4)
        self.unit = ttk.Label(inspect, text="值  /  JSON", foreground=MUTED)
        self.unit.pack(fill="x")
        self.value = text_area(inspect, 3, True)
        controls = row(inspect)
        button(controls, "加入草稿", self.edit, True)
        button(controls, "移除欄位", self.unstage)
        self.info = text_area(inspect)
        self.query = tk.StringVar()
        self.prompt = ttk.Entry(actions, textvariable=self.query)
        self.prompt.pack(fill="x", pady=4)
        self.prompt.bind("<Return>", self.first_action)
        self.query.trace_add("write", lambda *_: self.action_list())
        self.all_ops = tk.BooleanVar()
        ttk.Checkbutton(actions, text="搜尋全部工作區", variable=self.all_ops, command=self.action_list).pack(anchor="w")
        self.registry = tree(actions, show="tree", selectmode="browse")
        self.registry.column("#0", width=180)
        self.registry.bind("<Return>", self.choose)
        self.registry.bind("<Double-Button-1>", self.choose)
        self.registry.bind("<<TreeviewSelect>>", self.describe)
        self.caption = ttk.Label(actions, foreground=MUTED, wraplength=220)
        self.caption.pack(fill="x", pady=5)
        self.choose_button = button(row(actions), "編輯請求  ↵", self.choose, True)
        self.name = ttk.Label(self.form, foreground=ACCENT, wraplength=240)
        self.name.pack(fill="x", pady=4)
        self.target_label = ttk.Label(self.form, foreground=MUTED)
        self.target_label.pack(fill="x")
        self.target = ttk.Entry(self.form)
        self.target.pack(fill="x")
        ttk.Label(self.form, text="基準版本  /  留空使用預設", foreground=MUTED).pack(fill="x", pady=2)
        self.base = ttk.Entry(self.form)
        self.base.pack(fill="x", pady=2)
        buttons = row(self.form, "bottom")
        self.execute_button = button(buttons, "執行", self.execute, True)
        button(buttons, "欄位", self.edit_parameters)
        button(buttons, "複製 JSON", self.copy_request)
        button(buttons, "規格", self.schema)
        self.params = text_area(self.form, 6, True)
        self.help = text_area(guide)
        replace(self.help, """Ctrl K    搜尋全部動作
Ctrl F    搜尋名稱、類型、標籤
Enter     選取第一項
Ctrl E    編輯所選欄位
Ctrl S    預覽草稿範圍
Ctrl Enter 執行已編輯請求
F5        試玩目前編譯包或示範島
F8        定位診斷
F6        切換右側分頁
Ctrl Tab  下一個工作區
Ctrl 0    重設配置
Shift Tab 回到上一控制項

屬性使用 JSON 值。多選會一起修改選定欄位。選取 source 前請先檢視共用範圍。
工作區提供相關動作，搜尋全部可跨區執行。檢查目標和範例參數再執行。提交只使用最後預覽的計畫。
背景任務按世界分開排隊。關閉編輯器不會停止已啟動的試玩。""")

    def _shortcuts(self):
        for key, method in {
            "<Control-k>": self.search, "<Control-f>": self.find.focus_set, "<Control-e>": self.edit_field,
            "<Control-s>": self.plan, "<F5>": self.play, "<F8>": self.diagnose,
            "<Control-Return>": lambda: self.execute() if self.tools.index("current") == 2 else self.edit(),
            "<F6>": lambda: self.tools.select((self.tools.index("current") + 1) % 4),
            "<Control-Tab>": self.next_panel, "<Control-0>": self.reset_layout,
        }.items():
            self.bind(key, lambda e, fn=method: (fn(), "break")[1])
        self.bind("<Configure>", self.keep_visible, add=True)
        self.value.bind("<Control-Return>", lambda _: (self.edit(), "break")[1])
        self.params.bind("<Control-Return>", lambda _: (self.execute(), "break")[1])

    def keep_visible(self, event):
        if event.widget is not self or self.state() != "normal":
            return
        if self.focus_job:
            self.after_cancel(self.focus_job)
        self.focus_job = self.after(300, self.fit_window)

    def fit_window(self):
        self.focus_job = None
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            monitor = ctypes.windll.user32.MonitorFromWindow
            monitor.argtypes = [wintypes.HWND, wintypes.DWORD]
            monitor.restype = wintypes.HANDLE
            if not monitor(self.winfo_id(), 0):
                self.geometry("+12+12")

    def scale_ui(self, _=None):
        factor = float(self.zoom.get()[:-1])/100
        self.tk.call("tk", "scaling", self.base_scale * factor)
        for name in tkfont.names(self):
            font = tkfont.nametofont(name, self)
            font.configure(size=font.cget("size"))
        # Tk 8.6 會保留舊字型的像素快取。依最初 DPI 明確重算。
        for font in (self.ui_font, self.code_font):
            font.configure(size=-round(10*self.base_scale*factor))
        ttk.Style(self).configure("Treeview", rowheight=int(26 * factor))
        self.caption.configure(wraplength=int(220*min(factor, 1.5)))
        self.reset_layout()
        self.studio.reflow()

    def reset_layout(self):
        self.update_idletasks()
        width = self.panes.winfo_width()
        if width < 100:
            self.after(50, self.reset_layout)
            return
        extra = (float(self.zoom.get()[:-1])/100)-1
        self.panes.sashpos(0, max(155, int(width * (.18+.025*extra))))
        self.panes.sashpos(1, width - max(245, int(width * (.24+.09*extra))))
        self.update_idletasks()
        self.split.sashpos(0, int(self.split.winfo_height() * .72))

    def recover(self, item):
        for index, d in enumerate(self.docs):
            if d.world != item["world_id"]:
                continue
            d.session = item["editor_session_id"]
            ids = self.config_data["editor_session_ids"]
            ids[d.world if isinstance(ids, dict) else index] = d.session
            d.panel = item.get("panel", d.panel)
            d.revision = item["revision"]
            d.selection = tuple(item.get("selection", []))
            d.draft = {(c["resource_id"],c["field"]): c for c in item["changes"]}
            d.plan = d.edit = d.redo = ""
            d.generation += 1
            d.checkpoint = item.get("checkpoint_id", "")
            if d is self.doc:
                self.panel.current(list(PANELS).index(d.panel))
                self.action_list()
                self.show_diff()
                self.bottom.select(1)
            return d

    def status(self, message):
        self.message.configure(text=str(message).replace("\n", " ")[:280])

    def versions(self):
        d = self.doc
        self.version.configure(text=f"來源  {str(d.revision or '—')[:14]}      編譯包  {d.manifest[:14] or '—'}"
                               f"      實例  {d.instance[:16] or '—'}   /   {d.instance_version[:14] or '—'}"
                               f"      草稿  {len(d.draft)}     檢查點  {d.checkpoint[:14] or '—'}      任務  {len(d.pending)}")
        replace(self.tasks, "\n".join(f"{doc.world}   {i+1}   {job[0]}" for doc in self.docs
                                     for i, job in enumerate(doc.pending)) or "無待處理任務")

    def activate(self, _=None):
        if self.studio.mode == "scene":
            self.doc.viewport = {"pan": self.studio.pan.copy(), "scale": self.studio.scale,
                                 "dual": self.studio.dual.get(), "axis": self.studio.axis.get(),
                                 "snap": self.studio.snap.get(), "space": self.studio.space.get()}
            if hasattr(self.studio, "angle"):
                self.doc.viewport["angle"] = self.studio.angle.get()
        if self.operation:
            self.doc.command = self.operation, self.target.get(), self.params.get("1.0", "end-1c"), self.base.get()
        self.doc = d = self.docs[self.worlds.index("current")]
        self.studio.pan = d.viewport.get("pan", [0., 0., 0.]).copy()
        self.studio.scale = d.viewport.get("scale", 40.)
        for key, default in (("dual",False),("axis","自由"),("snap","0.25"),("space","世界")):
            getattr(self.studio, key).set(d.viewport.get(key, default))
        if hasattr(self.studio, "angle"):
            self.studio.angle.set(d.viewport.get("angle", "斜視"))
        self.panel.current(list(PANELS).index(d.panel))
        self.operation = ""
        replace(self.params, "")
        self.name.configure(text="請先從動作頁選擇指令")
        self.target.delete(0, "end")
        self.base.delete(0, "end")
        self.target_label.configure(text="")
        if d.command:
            self.populate(d.command[0], {})
            self.target.delete(0, "end")
            self.target.insert(0, d.command[1])
            replace(self.params, d.command[2])
            self.base.insert(0, d.command[3])
        self.filter.set("")
        self.action_list()
        self.refresh()
        self.show_log()
        self.status(f"{d.world}  /  {PANELS[d.panel]}    ·    Ctrl K 搜尋動作    ·    F6 切換工具    ·    F8 診斷")

    def next_panel(self):
        self.panel.current((self.panel.current()+1) % len(PANELS))
        self.change_panel()

    def change_panel(self, _=None):
        self.doc.panel = list(PANELS)[self.panel.current()]
        self.all_ops.set(False)
        self.query.set("")
        self.tools.select(1)
        self.show_studio()
        if self.doc.session and "game.editor.layout" in self.actions:
            self.run("game.editor.layout", [self.doc.session], {"panel": self.doc.panel})

    def refresh(self):
        if self.doc.draft:
            self.preview_rows({rid for rid, _ in self.doc.draft})
        self.mounts.configure(values=list(self.doc.mounts))
        self.mounts.set(self.doc.mount or self.doc.scene or self.doc.world)
        self.filter_rows()
        self.show_studio()
        self.select_many(self.doc.selection)
        self.versions()
        self.show_diff()

    def show_studio(self, data=None):
        d = self.doc
        selected = d.selection[0] if d.selection else None
        self.studio.show(d.panel, d.world, d.resources, selected,
                         revision=d.revision, data=d.result if data is None else data)

    def filter_soon(self, *_):
        if self.search_job:
            self.after_cancel(self.search_job)
        self.search_job = self.after(180, self.filter_rows)

    def filter_rows(self):
        if self.search_job:
            self.after_cancel(self.search_job)
            self.search_job = None
        query = self.filter.get().strip().casefold()
        self.visible_ids = [k for k, v in self.doc.resources.items()
                            if not query or query in f"{k} {v['name']} {v.get('type','')} {v.get('tags','')}".casefold()]
        self.page = 0
        self.turn(0)

    def turn(self, by):
        end = max(0, (len(self.visible_ids)-1)//PAGE)
        self.page = min(end, max(0, self.page+by))
        self.count.configure(text=f"{self.page+1}/{end+1} · {len(self.visible_ids)}")
        self.assets.delete(*self.assets.get_children())
        selected = []
        for key in self.visible_ids[self.page*PAGE:(self.page+1)*PAGE]:
            node = self.doc.resources[key]
            prefix = "↳  " if node.get("parent") else "◇  "
            self.assets.insert("", "end", key, text=prefix + node["name"])
            if key in self.doc.selection:
                selected.append(key)
        if selected:
            self.assets.selection_set(selected)

    def first_resource(self, _):
        self.filter_rows()
        if self.visible_ids:
            key = self.visible_ids[0]
            self.assets.selection_set(key)
            self.assets.focus(key)
            self.assets.focus_set()

    def tree_select(self, _):
        selection = self.assets.selection()
        if selection and set(selection) != {i for i in self.doc.selection if self.assets.exists(i)}:
            self.select_many(selection)

    def select(self, key):
        if key not in self.doc.resources:
            return
        marked = self.studio.marked
        ids = (key, *sorted(marked-{key})) if key in marked else (key,)
        self.select_many(ids)
        if self.assets.exists(key):
            self.assets.selection_set([i for i in ids if self.assets.exists(i)])
            self.assets.see(key)

    def select_many(self, ids):
        d = self.doc
        d.selection = tuple(i for i in ids if i in d.resources)
        if not d.selection:
            self.identity.configure(text="請選取場景資源")
            self.prop.set("")
            replace(self.info, "")
            replace(self.value, "")
            self.tools.select(1)
            return
        key = d.selection[0]
        item = d.resources[key]
        self.studio.select(key)
        self.tools.select(0)
        self.identity.configure(text=item["name"] if len(ids)==1 else f"多選  ·  {len(ids)} 個資源")
        self.prop.configure(values=list(dict.fromkeys([POSITION, *item["fields"]])))
        self.prop.set("light" if item.get("light") and d.panel=="lighting" else POSITION)
        self.read_property()
        self.bridge("selection", {"world_id": d.world, "resource_id": key})

    def read_property(self, _=None):
        d, name = self.doc, self.prop.get()
        if not d.selection:
            return
        def value(key):
            item = d.resources[key]
            if (key, name) in d.draft:
                return d.draft[key, name]["value"]
            if name in (POSITION, "position"):
                return item["value"]
            if name == "base_color" and item.get("materials"):
                return item.get("material_table",{}).get(item["materials"][0],{}).get("base_color")
            return item.get(name, item["fields"].get(name, {}).get("value"))
        key = d.selection[0]
        item = d.resources[key]
        attr = item["fields"].get(name, {})
        selected = value(key)
        mixed = any(value(i) != selected for i in d.selection[1:])
        unit = "m" if name in (POSITION, "position") else attr.get("unit", "")
        if name=="light" and not mixed and isinstance(selected,dict) and selected.get("unit")=="cd":
            unit="cd  ·  線性 RGB"
        if name=="base_color":
            unit="線性 RGBA"
        self.unit.configure(text=f"{'混合值' if mixed else '欄位值'}  /  JSON   {unit}")
        replace(self.value, "" if mixed else dump(selected))
        replace(self.info, dump({"resource_id": key, "parent": item.get("parent"), "source": item.get("source"),
                                 "field": attr, "matrix": item.get("matrix")}))
    
    def edit_field(self):
        self.tools.select(0)
        self.value.focus_set()
        self.value.tag_add("sel", "1.0", "end-1c")

    def edit(self):
        if not self.doc.selection or not self.prop.get():
            return self.status("請選取資源與欄位")
        try:
            value = json.loads(self.value.get("1.0", "end"))
            dump(value)
        except ValueError as exc:
            return self.error(f"欄位 JSON 有誤  {exc}")
        self.stage([{"world_id": self.doc.world, "resource_id": key, "field": self.prop.get(),
                     "layer": self.layer.get(), "value": value} for key in self.doc.selection])

    def unstage(self):
        for key in self.doc.selection:
            self.doc.draft.pop((key, self.prop.get()), None)
        self.preview_rows(self.doc.selection)
        self.read_property()
        self.checkpoint()

    def stage(self, changes):
        for change in changes:
            d = self.doc
            change = dict(change)
            if len(d.mounts) > 1:
                change.update(scene_id=d.scene, mount_id=d.mount)
            rid, name = change["resource_id"], change["field"]
            if name == "matrix":
                d.draft.pop((rid, POSITION), None)
                d.draft.pop((rid, "position"), None)
            elif name in (POSITION, "position"):
                d.draft.pop((rid, "position" if name == POSITION else POSITION), None)
                if (rid, "matrix") in d.draft and isinstance(change["value"], list) and len(change["value"])==3:
                    matrix = list(d.draft[rid, "matrix"]["value"])
                    matrix[3], matrix[7], matrix[11] = change["value"]
                    name = "matrix"
                    change.update(field=name, value=matrix)
            d.draft[rid, name] = change
        self.preview_rows({change["resource_id"] for change in changes})
        self.read_property()
        self.checkpoint()

    def preview_rows(self, ids):
        d = self.doc
        for key in ids:
            if key not in d.sources:
                continue
            node = d.resources[key] = dict(d.sources[key])
            for (rid, name), change in d.draft.items():
                if rid != key:
                    continue
                value = change["value"]
                if name in ("position", POSITION) and isinstance(value, list) and len(value)==3:
                    if all(type(v) in (float, int) for v in value):
                        node["value"] = value
                elif name == "matrix" and isinstance(value, list) and len(value)==16:
                    if all(type(v) in (float, int) for v in value):
                        node["matrix"], node["value"] = value, [value[i] for i in (3,7,11)]
                elif name == "parent" and (value is None or isinstance(value, str)):
                    node["parent"] = value
                elif name=="light" and isinstance(value,dict):
                    node["light"]=value
                elif name=="base_color" and isinstance(value,list) and len(value)==4:
                    if all(type(v) in (float,int) and 0<=v<=1 for v in value):
                        node["base_color"]=value
        self.studio.cache.clear()
        self.studio.draw()

    def show_diff(self):
        replace(self.diff, dump(list(self.doc.draft.values())) if self.doc.draft else "尚無草稿")

    def checkpoint(self):
        d = self.doc
        d.plan = ""
        d.generation += 1
        self.show_diff()
        self.bottom.select(1)
        self.versions()
        changes = list(d.draft.values())
        state = {"selection": list(d.selection)}
        if d.revision:
            state["revision"] = d.revision
        self.submit(d, "checkpoint", lambda: self.client.checkpoint(changes, world_id=d.world, **state))
    
    def plan(self):
        if not self.doc.draft:
            return self.status("尚無草稿，請先修改欄位或拖曳物件")
        self.run("game.editor.plan", [self.doc.world], {"changes": list(self.doc.draft.values())})

    def apply(self):
        if not self.doc.plan:
            return self.status("請先預覽最新草稿並檢查差異")
        self.run("game.editor.apply", [self.doc.world], {"plan_id": self.doc.plan})

    def undo(self, redo=False):
        ref = self.doc.redo if redo else self.doc.edit
        if not ref:
            return self.status("此分頁尚無可操作的編輯紀錄")
        self.run("game.editor.redo" if redo else "game.editor.undo", [self.doc.world], {"edit_id": ref})

    def play(self):
        d = self.doc
        source = {"manifest_digest": d.manifest} if d.manifest else {"scenario_id": "island.relight"}
        self.run("game.play.start", [d.world], {**source, "mode":"windowed"})

    def search(self):
        self.tools.select(1)
        self.all_ops.set(True)
        self.query.set("")
        self.prompt.focus_set()

    def action_list(self):
        self.registry.delete(*self.registry.get_children())
        words = self.query.get().casefold().split()
        for op, a in sorted(self.actions.items()):
            if not self.all_ops.get() and self.doc.panel not in a.get("panels", []):
                continue
            if all(word in f"{op} {a['description']}".casefold() for word in words):
                self.registry.insert("", "end", op, text=op.removeprefix("game."))
        self.caption.configure(text=f"{len(self.registry.get_children())} 個動作  ·  Enter 選取")

    def first_action(self, _):
        items = self.registry.get_children()
        if items:
            self.registry.selection_set(items[0])
            self.choose()

    def describe(self, _):
        if self.registry.selection():
            self.caption.configure(text=self.actions[self.registry.selection()[0]]["description"])

    def choose(self, _=None):
        if self.registry.selection():
            op = self.registry.selection()[0]
            self.populate(op, self.actions[op].get("params", {}))
            self.params.focus_set()

    def populate(self, operation, parameters):
        if operation not in self.actions:
            return self.error(f"未登錄動作  {operation}")
        self.operation = operation
        self.base.delete(0, "end")
        self.tools.select(2)
        a = self.actions[operation]
        d = self.doc
        self.name.configure(text=operation)
        target = a.get("target")
        self.target_label.configure(text=f"{target or '無目標'}    ·    {'寫入' if a.get('writes') else '唯讀'}")
        self.target.delete(0, "end")
        default = {"world": d.world, "scene": d.scene or d.world, "editor_session": d.session, "instance": d.instance}
        self.target.insert(0, default.get(target, a.get("example_target")) or "")
        if operation == "game.asset.compile" and d.scene and d.asset_revision:
            parameters = {"sources":[{"asset_id":d.scene, "revision":d.asset_revision}]}
        domain, _, verb = operation.rpartition(".")
        if domain in d.domains and verb in ("plan", "apply"):
            ref = d.domains[domain]
            self.target.delete(0, "end")
            self.target.insert(0, ref["target"])
            if verb == "apply" and ref.get("plan_id"):
                parameters = {"plan_id": ref["plan_id"]}
        replace(self.params, dump(parameters))
        if d.panel in ("gameplay", "audio", "material", "animation", "cinematic", "procedural"):
            self.show_studio(parameters)

    def request_parts(self):
        if not self.operation:
            raise ValueError("請先選擇動作")
        payload = json.loads(self.params.get("1.0", "end"))
        if not isinstance(payload, dict):
            raise ValueError("參數應為 JSON 物件")
        targets = [v.strip() for v in self.target.get().split(",") if v.strip()]
        return self.operation, targets, payload

    def execute(self):
        try:
            self.run(*self.request_parts(), base_revision=self.base.get().strip() or None)
        except ValueError as exc:
            self.error(str(exc))

    def copy_request(self):
        try:
            op, targets, params = self.request_parts()
            body = self.client.request(op, targets, params, base_revision=self.base.get().strip() or self.revision_for(op, targets))
            self.clipboard_clear()
            self.clipboard_append(dump(body))
            self.status("已複製完整 CLI 請求")
        except Exception as exc:
            self.error(str(exc))

    def schema(self):
        if self.operation:
            replace(self.output, dump(self.actions[self.operation]))
            self.bottom.select(0)

    def edit_parameters(self):
        """直接用登錄契約編輯具名欄位，回填保留未修改欄位的參數。"""
        try:
            op, _, params = self.request_parts()
        except ValueError as exc:
            return self.error(str(exc))
        entry = self.actions[op]
        fields = entry.get("schema", {})
        if not fields:
            return self.status("此動作不需要參數")
        popup = tk.Toplevel(self, bg=BG)
        popup.title(op)
        popup.transient(self)
        popup.geometry(f"{min(860,self.winfo_screenwidth()-48)}x{min(560,self.winfo_screenheight()-94)}")
        popup.minsize(490,320)
        popup.bind("<Escape>", lambda _: popup.destroy())
        toolbar = ttk.Frame(popup, padding=6)
        toolbar.pack(side="bottom",fill="x")
        ttk.Label(popup, text=entry["description"], wraplength=740, padding=10).pack(fill="x")
        split = ttk.Panedwindow(popup, orient="horizontal")
        split.pack(expand=True, fill="both")
        side, main = ttk.Frame(split, padding=6), ttk.Frame(split, padding=6)
        split.add(side, weight=1)
        split.add(main, weight=3)
        names = tree(side, show="tree", selectmode="browse")
        names.column("#0", width=190)
        required = set(entry.get("required", ()))
        for name in fields:
            names.insert("", "end", name, text=("＊ " if name in required else "    ")+name)
        title = ttk.Label(main, foreground=ACCENT)
        title.pack(fill="x", pady=5)
        note = ttk.Label(main, wraplength=430, foreground=MUTED)
        note.pack(fill="x", pady=5)
        choice = ttk.Combobox(main, state="readonly")
        input_box = text_area(main, 3, True)
        selected = [None]

        def display(_=None):
            if not names.selection():
                return
            name = selected[0] = names.selection()[0]
            spec = fields[name]
            kind = spec.get("type", "JSON")
            options = spec.get("enum", [])
            if kind == "boolean":
                options = [True, False]
            if "const" in spec:
                options = [spec["const"]]
            value = params.get(name, spec.get("default", spec.get("const")))
            unit = entry.get("units", {}).get(name, "")
            title.configure(text=f"{name}    ·    {kind}  {unit}")
            limits = "   ".join(f"{k} {spec[k]}" for k in ("minimum","maximum","minItems","maxItems") if k in spec)
            note.configure(text=" ".join((spec.get("description", ""),limits,
                "必填" if name in required else "選填",
                "數值、物件及陣列請使用 JSON" if not options and kind!="string" else "")))
            if options:
                input_box.master.pack_forget()
                choice.configure(values=[dump(x) for x in options])
                choice.set(dump(value) if value in options else "")
                choice.pack(fill="x")
            else:
                choice.pack_forget()
                input_box.master.pack(fill="both", expand=True)
                replace(input_box, "" if value is None else value if kind=="string" else dump(value))

        def save(remove=False):
            name = selected[0]
            if name is None:
                return
            if remove:
                if name in required:
                    return note.configure(text="必填參數無法移除")
                params.pop(name, None)
            else:
                raw = choice.get() if choice.winfo_manager() else input_box.get("1.0", "end-1c")
                kind = fields[name].get("type")
                try:
                    value = raw if kind=="string" and not choice.winfo_manager() else json.loads(raw)
                    types = {"number":(int,float), "object":(dict,), "array":(list,), "integer":(int,), "boolean":(bool,)}
                    if isinstance(kind, str) and kind in types and type(value) not in types[kind]:
                        raise ValueError(f"需要 {kind}")
                    dump(value)
                except ValueError as exc:
                    return note.configure(text=f"欄位格式有誤  {exc}")
                params[name] = value
            replace(self.params, dump(params))
            display()
            note.configure(text=f"{name}    已回填至請求，尚未執行")

        names.bind("<<TreeviewSelect>>", display)
        names.selection_set(next(iter(fields)))
        names.focus_set()
        button(toolbar, "回填目前欄位", save, True)
        button(toolbar, "移除選填值", lambda: save(True))
        button(toolbar, "回到請求", popup.destroy)
        popup.grab_set()

    def bridge(self, kind, data):
        if not self.config_data.get("blender_bridge"):
            return
        try:
            if __package__:
                from . import blender_channel
            else:
                import blender_channel
            blender_channel.send(self.config_data, kind, data)
        except OSError as exc:
            self.status(f"Blender 通道無法寫入  {exc}")

    def error(self, message):
        self.status(f"⚠  {message}")
        self.bottom.select(4)
        replace(self.errors, str(message))
        self.bridge("error", {"message": str(message)})

    def diagnose(self):
        self.bottom.select(4)
        self.errors.focus_set()

    def switch_mount(self, _):
        d = self.doc
        if d.draft or d.pending:
            self.mounts.set(d.mount)
            return self.status("切換場景前請先處理草稿與排隊操作，或另開工作副本。")
        mount = self.mounts.get()
        self.reload_scene(d, mount)

    def reload_scene(self, doc, mount=None):
        requested = doc.mount if mount is None else mount
        selected = doc.mounts.get(requested, requested)
        def read():
            record = self.client.scene(doc.world, selected) if selected else self.client.scene(doc.world)
            return record, scene_rows(record), requested
        self.submit(doc, "scene", read)

    def revision_for(self, op, targets):
        domain, _, verb = op.rpartition(".")
        if domain in ("game.audio", "game.graph") and verb == "plan":
            ref = self.doc.domains.get(domain, {})
            if targets == [ref.get("target")]:
                return ref.get("revision")
        if self.actions[op].get("base_revision") == "required":
            if targets == [self.doc.world]:
                return self.doc.revision
            return self.config_data.get("revision")
        return None

    def run(self, op, targets, params, base_revision=None):
        if op not in self.actions:
            return self.error(f"此建置未登錄  {op}")
        d = self.doc
        rev = base_revision or self.revision_for(op, targets)
        self.submit(d, op, lambda: self.client.run(op, targets, params, base_revision=rev), targets, params)

    def submit(self, doc, op, work, targets=None, params=None):
        job = [op, "queued", doc.generation, targets, params]
        doc.pending.append(job)
        doc.jobs.put((job, work))
        self.versions()
        self.status(f"○  {doc.world}    ·    {op}    ·    等待結果")

    def cancel_pending(self):
        for job in self.doc.pending:
            if job[1] == "queued" and job[0] != "checkpoint":
                job[1] = "cancelled"
        self.status("已取消未開始的操作，檢查點與已送出操作繼續執行")

    def _worker(self, doc):
        while True:
            pair = doc.jobs.get()
            if pair is None:
                return
            job, work = pair
            if job[1] == "cancelled":
                self.results.put((doc, job, None))
                continue
            job[1] = "running"
            try:
                result = work()
            except Exception as exc:
                result = {"success": False, "error": {"message": str(exc)}}
            self.results.put((doc, job, result))

    def _poll(self):
        try:
            for _ in range(12):
                d, job, reply = self.results.get_nowait()
                d.pending.remove(job)
                if reply is not None:
                    self.complete(d, job, reply)
                self.versions()
        except queue.Empty:
            pass
        finally:
            self.after(25, self._poll)

    def complete(self, d, job, reply):
        op, _, generation, targets, params = job
        if op == "scene" and isinstance(reply, tuple):
            record, d.sources, requested = reply
            d.resources = dict(d.sources)
            d.scene = record.get("scene_id", "")
            scenes = record.get("mounts", [])
            d.mounts = {(s if scenes.count(s)==1 else f"{s}#{scenes[:i].count(s)}"):s for i,s in enumerate(scenes)}
            d.mount = requested if requested in d.mounts else next((m for m in d.mounts if m==d.scene or m==d.scene+"#0"), d.scene)
            d.asset_revision = record.get("asset_revision", "")
            if record.get("revision") and not d.draft:
                d.revision = record["revision"]
            if d is self.doc:
                self.refresh()
                self.status(f"{d.world}    ·    {len(d.resources)} 個資源" if d.resources
                            else f"{d.world}    ·    未載入場景。按 Ctrl K 搜尋 game.asset.import 或 game.editor.scene")
            return
        ok = reply.get("success", False)
        result = reply.get("result") or {}
        item = next(iter(result.get("items") or []), {})
        if not isinstance(item, dict):
            item = {}
        timestamp = datetime.now().strftime("%H:%M:%S")
        d.history.append((timestamp, op, reply))
        d.history = d.history[-80:]
        if ok:
            domain, _, verb = op.rpartition(".")
            if domain in ("game.graph", "game.audio") and targets and verb in ("read","plan","apply"):
                ref = d.domains.setdefault(domain, {})
                if ref.get("target") != targets[0] or verb != "plan":
                    ref.clear()
                ref["target"] = targets[0]
                if verb == "plan":
                    ref["plan_id"] = item.get("plan_id", result.get("plan_id"))
                else:
                    ref["revision"] = item.get("revision", result.get("revision"))
            if op == "checkpoint":
                d.checkpoint = item.get("checkpoint_id", result.get("checkpoint_id", ""))
            elif op == "game.editor.recover":
                recovered = self.recover(item)
                if recovered:
                    self.reload_scene(recovered)
            elif op == "game.editor.plan" and generation == d.generation:
                if targets == [d.world] and params.get("changes") == list(d.draft.values()):
                    d.plan = result.get("plan_id", item.get("plan_id", ""))
            elif op in ("game.editor.apply", "game.editor.undo", "game.editor.redo") and targets == [d.world]:
                d.revision = result.get("revision") or item.get("revision") or d.revision
                if op == "game.editor.undo":
                    d.redo, d.edit = result.get("edit_id", item.get("edit_id", "")), ""
                else:
                    d.edit, d.redo = result.get("edit_id", item.get("edit_id", "")), ""
                if op == "game.editor.apply" and generation == d.generation and d.plan == params.get("plan_id"):
                    d.draft.clear()
                    self.submit(d, "checkpoint", lambda: self.client.checkpoint([], world_id=d.world))
                d.plan = ""
                self.reload_scene(d)
            elif op == "game.asset.compile" and targets == [d.world]:
                d.manifest = item.get("manifest_digest", result.get("manifest_digest", d.manifest))
            elif op == "game.play.start":
                d.instance = item.get("instance_id", result.get("instance_id", ""))
                d.instance_version = item.get("manifest_digest", params.get("manifest_digest", "island.relight"))
            elif op == "game.editor.scene":
                d.sources = scene_rows(item)
                d.resources = dict(d.sources)
                d.scene = item.get("scene_id", "")
                d.asset_revision = item.get("asset_revision", "")
                if d is self.doc:
                    self.refresh()
            if op not in ("checkpoint", "game.editor.layout"):
                d.result = item or result
        if d is self.doc:
            self.show_log()
            self.show_diff()
            if not ok:
                self.error(dump(reply.get("error", reply)))
            elif reply.get("journal_error"):
                self.error(f"操作完成，日誌寫入失敗    {reply['journal_error']}")
            else:
                self.status(f"✓  {timestamp}    ·    {op}    ·    {d.world}")
                if op not in ("checkpoint", "game.editor.layout"):
                    self.bottom.select(0)
                    if d.panel not in ("level", "assets", "project"):
                        self.show_studio()

    def show_log(self):
        history = self.doc.history
        replace(self.events, "\n".join(f"{t}   {'✓' if reply.get('success') else '⚠'}   {op}   "
                                       f"{(reply.get('result') or {}).get('task_id','')}"
                                       for t, op, reply in reversed(history)))
        last = next((reply for _, op, reply in reversed(history) if op not in ("checkpoint", "game.editor.layout")), {})
        errors = next((reply.get("error") for _, _, reply in reversed(history) if not reply.get("success")), None)
        replace(self.output, dump(last)[:100000] if last else "選取動作後可在此檢閱結果")
        replace(self.errors, dump(errors) if errors else "目前沒有錯誤")

    def close_window(self):
        if any(doc.pending for doc in self.docs):
            if not messagebox.askyesno("仍有待處理操作", "關閉會丟失未送出的草稿和操作，已啟動的程序仍可能完成。確定關閉？"):
                return
        for doc in self.docs:
            doc.jobs.put(None)
        self.destroy()


def create_window(config, client=None):
    if client is None:
        if __package__:
            from .client import Client
        else:
            from client import Client
        client = Client(config)
    root = Desktop(config, client)
    root.update_idletasks()
    root.reset_layout()
    if config.get("ready"):
        Path(config["ready"]).write_text("ok", encoding="utf-8")
    return root


if __name__ == "__main__":
    create_window(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))).mainloop()



