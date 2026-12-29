"""領域時間軸與視覺化圖表，與播放器時鐘隔離。"""
import json
from tkinter import simpledialog
from copy import deepcopy
from math import ceil, log10
from uuid import uuid4

MINT, GOLD, FG, FAINT = "#51ddbf", "#ffc86d", "#edf3f8", "#a6b4c6"


def item(data):
    obj = data.get("result", data)
    if not isinstance(obj, dict):
        return {}
    items = obj.get("items", [])
    return items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else obj


class Tracks:
    def setup_tracks(self):
        self.mode = "tracks"
        self.first_tick = 0
        self.tick_scale = 4.
        self.tick = 0
        self.timeline = {}
        self.timeline_doc = deepcopy(item(self.data))
        data = self.timeline_doc
        seq = data.get("sequence_ref", data.get("sequence", data.get("timeline", data)))
        if not isinstance(seq, dict):
            seq = {}
        self.rate = seq.get("timebase", data.get("timebase"))
        if isinstance(data.get("graph_ref"), dict):
            self.timeline["markers"] = data["graph_ref"].get("markers", [])
        if isinstance(data.get("clip_refs"), list):
            for i, clip in enumerate(data["clip_refs"]):
                if isinstance(clip, dict) and "samples" in clip:
                    self.timeline[f"clip {i+1}"] = clip["samples"]
        for track in seq.get("tracks", []):
            if isinstance(track, dict):
                self.timeline[str(track.get("channel", "track"))] = list(track.get("keys", []))
        for key in ("events", "samples", "notifications", "frames", "steps"):
            if isinstance(seq.get(key), list):
                for evt in seq[key]:
                    if isinstance(evt, dict):
                        self.timeline.setdefault(str(evt.get("track", evt.get("type", key))), []).append(evt)
        for channel in ("cpu", "gpu", "network", "memory"):
            if isinstance(seq.get(channel), list):
                self.timeline[channel] = seq[channel]
        self.button("◀", lambda: self.seek(self.tick-1))
        self.button("▶", lambda: self.seek(self.tick+1))
        self.button("定位", self.goto)
        self.button("下個事件", self.next_event)
        if self.panel == "cinematic":
            self.button("加關鍵格", self.add_key)
        elif self.panel == "animation":
            self.button("標記事件", self.add_marker)
            self.button("取樣", lambda: self.on_action("game.animation.inspect", {
                "tick": self.tick, "entity_ids": data.get("entity_ids") or list(self.marked) or ["guard"]}))

    def add_marker(self):
        doc = deepcopy(self.timeline_doc)
        if not isinstance(doc.get("graph_ref"), dict) or not doc.get("clip_refs"):
            return self.on_status("請先選取 game.animation.compile 並載入 graph_ref 和 clip_refs")
        name = simpledialog.askstring("事件識別碼", "ID", initialvalue=f"footstep_{self.tick}", parent=self)
        if not name:
            return
        events = doc["graph_ref"].setdefault("markers", [])
        if any(m["id"] == name for m in events):
            return self.on_status(f"事件 ID 已存在  {name}")
        events.append({"id": name, "tick": self.tick})
        events.sort(key=self.when)
        self.on_action("game.animation.compile", doc)

    @staticmethod
    def when(evt):
        return int(next((evt[k] for k in ("tick", "time", "seq", "frame")
                         if isinstance(evt.get(k), (int, float))), 0))

    def seek(self, tick):
        self.tick = max(0, int(tick))
        if not self.first_tick <= self.tick <= self.first_tick+(self.w-98)/self.tick_scale:
            self.first_tick = max(0, self.tick-30)
        self.draw()

    def goto(self):
        n = simpledialog.askinteger("時間軸", "本機預覽 tick", minvalue=0, parent=self)
        if n is not None:
            self.seek(n)

    def next_event(self):
        ticks = [self.when(evt) for events in self.timeline.values() for evt in events if isinstance(evt, dict)]
        self.seek(min((t for t in ticks if t > self.tick), default=0))

    def add_key(self):
        channel = simpledialog.askstring("新增關鍵格", "軌道名稱", initialvalue="camera", parent=self)
        if not channel:
            return
        raw = simpledialog.askstring("關鍵格", "值（JSON）", initialvalue='"camera_01"', parent=self)
        if raw is None:
            return
        try:
            value = json.loads(raw)
        except ValueError as err:
            return self.on_status(str(err))
        doc = {k: deepcopy(v) for k, v in self.timeline_doc.items() if k in (
            "skeleton_ref", "clip_refs", "binding_ref", "graph_ref", "face_ref",
            "sequence_ref", "physics_ref", "compression")}
        if "sequence_ref" in doc and not isinstance(doc["sequence_ref"], dict):
            return self.on_status("請先載入具體的 sequence_ref 以編輯關鍵格")
        sequence = doc.setdefault("sequence_ref", {"duration_ticks": self.tick+120, "tracks": []})
        sequence["duration_ticks"] = max(sequence.get("duration_ticks", 0), self.tick+1)
        tracks = sequence.setdefault("tracks", [])
        track = next((t for t in tracks if t["channel"] == channel), None)
        if track is None:
            track = {"channel": channel, "keys": []}
            tracks.append(track)
        track["keys"] = [e for e in track["keys"] if self.when(e) != self.tick]
        track["keys"].append({"tick": self.tick, "value": value})
        track["keys"].sort(key=self.when)
        doc.setdefault("skeleton_ref", {"bones": [{"id": "root"}]})
        doc.setdefault("binding_ref", {})
        doc.setdefault("graph_ref", {})
        doc.setdefault("clip_refs", [{"timebase": 30, "samples": [
            {"seq": 0, "bones": {"root": {"translation": [0, 0, 0]}}}]}])
        self.on_action("game.animation.compile", doc)

    def draw_tracks(self):
        c = self.canvas
        factor, start = self.tick_scale, self.first_tick
        project = lambda t: 92+(t-start)*factor
        step = 10**max(0, ceil(log10(37/factor)))
        if step*factor > 110:
            step //= 2
        step = max(1, step)
        for t in range(int(start//step)*step, int(start+self.w/factor)+1, step):
            x = project(t)
            if x >= 92:
                c.create_line(x, 24, x, self.h, fill="#273342")
                c.create_text(x, 15, text=str(t), fill=FAINT)
        matching = []
        for i, (track, events) in enumerate(self.timeline.items()):
            y = 56+i*46
            c.create_rectangle(3, y-20, self.w-3, y+20, fill="#191f29", outline="")
            c.create_text(9, y, text=track[:10], anchor="w", fill=FG)
            for evt in events:
                if not isinstance(evt, dict):
                    continue
                t = self.when(evt)
                x = project(t)
                if t == self.tick:
                    matching.append(str(evt.get("action", evt.get("value", track))))
                if x >= 90 and x <= self.w:
                    color = "#fb897d" if evt.get("divergence") else MINT
                    c.create_polygon(x-6, y, x, y-7, x+6, y, x, y+7, fill=color)
        if not self.timeline:
            c.create_text(self.w/2, self.h/2, text="等待時間軸資料  ·  拖動游標可先定位", fill=FAINT)
        x = project(self.tick)
        c.create_line(x, 26, x, self.h, fill=GOLD, width=2)
        c.create_polygon(x-6, 22, x+6, 22, x, 31, fill=GOLD)
        rate = f"  ·  {self.rate} Hz" if isinstance(self.rate, (float, int)) else ""
        self.footer.configure(text=f"本機預覽    tick {self.tick}{rate}     " + "   ".join(matching))

    def setup_graph(self):
        self.mode = "graph"
        self.shift, self.graph_scale = [12, 15], .85
        self.connect = None
        self.nodes, self.layout, self.edges, self.types = {}, {}, [], {}
        self.graph_doc = data = deepcopy(item(self.data))
        source = data.get("source", data)
        if not isinstance(source, dict):
            source = {}
        self.source = source
        if self.panel == "gameplay":
            self.types = data.get("types", {})
            self.nodes = {n["node_id"]: n for n in source.get("nodes", [])
                          if isinstance(n, dict) and "node_id" in n}
            self.layout = deepcopy(source.get("layout", {}))
            self.edges = source.get("edges", [])
            self.button("讀取圖", lambda: self.on_action("game.graph.read", {}))
            self.button("新增", self.add_node)
        elif self.panel == "audio":
            self.nodes = source.get("buses", {})
            self.button("讀取混音", lambda: self.on_action("game.audio.read", {}))
            for key, bus in self.nodes.items():
                self.types[key] = {"in": {"in": "audio"}, "out": {"to": "audio"} if key != "master" else {}}
                if bus.get("to"):
                    self.edges.append(link(key, "to", bus["to"], "in"))
        elif self.panel == "procedural":
            params = source.setdefault("parameters", {})
            for field, label, default, maximum in (("seed", "種子", 42, 4294967295), ("population", "人口", 1000, 2000)):
                def edit(k=field, name=label, value=default, cap=maximum):
                    n = simpledialog.askinteger(name, name, minvalue=0, maxvalue=cap, initialvalue=params.get(k, value), parent=self)
                    if n is not None:
                        params[k] = n
                        self.draw()
                self.button(label, edit)
            self.button("切換地形", self.swap_terrain)
            self.nodes = {k: {"type": k} for k in ("terrain", "roads", "homes", "vegetation", "compile")}
            for origin, dest in (("terrain","roads"), ("roads","homes"), ("terrain","vegetation"),
                                 ("roads","vegetation"), ("homes","compile"), ("vegetation","compile"), ("roads","compile")):
                self.edges.append(link(origin, "out", dest, "in"))
            self.layout = dict(terrain=[0,90], roads=[180,90], homes=[360,0], vegetation=[360,175], compile=[540,90])
        else:
            self.setup_material()
        self.button("產生請求", self.graph_request)
        self.button("全圖", self.fit)
        for index, key in enumerate(self.nodes):
            self.layout.setdefault(key, [190*(index%3)+12, 155*(index//3)+20])

    def setup_material(self):
        doc = self.graph_doc
        if not doc.get("materials") or not isinstance(doc["materials"], dict):
            doc = self.graph_doc = {"material_ids": ["road"], "profiles": ["cpu"], "materials": {
                "road": {"nodes": [{"id":"wetness", "type":"scalar", "op":"parameter", "value":.25},
                                  {"id":"out", "op":"surface", "roughness":"wetness"}]}}}
        self.mat_id = next(iter(doc["materials"]))
        mat = doc["materials"][self.mat_id]
        if "nodes" not in mat:
            # 與 M11 的簡式材質使用相同欄位，保留參數名供覆寫辨識。
            output = {"id": "out", "op": "surface"}
            mat["nodes"] = []
            for field in ("base_color", "emission", "roughness", "metallic", "opacity", "ior"):
                if field in mat:
                    typ = "color" if field in ("base_color", "emission") else "scalar"
                    mat["nodes"].append({"id": field, "type": typ, "op": "parameter",
                                         "value": mat.pop(field)})
                    output[field] = field
            mat["nodes"].append(output)
        self.nodes = {n["id"]: n for n in mat.get("nodes", []) if isinstance(n, dict) and "id" in n}
        for key, node in self.nodes.items():
            op = node.get("op")
            typ = node.get("type", "scalar")
            inputs = {}
            if op == "surface":
                inputs = dict(base_color="color", emission="color", normal="normal", roughness="scalar",
                              metallic="scalar", opacity="scalar", ior="scalar")
            elif op in ("add", "multiply", "mix"):
                inputs = dict(a=typ, b=typ)
                if op == "mix":
                    inputs["factor"] = "scalar"
            self.types[key] = {"in": inputs, "out": {} if op == "surface" else {"value": typ}}
            for port in inputs:
                if port in node:
                    self.edges.append(link(node[port], "value", key, port))
        self.button("新增", self.add_node)

    def swap_terrain(self):
        terrain = self.source["parameters"].setdefault("graph", {}).setdefault("terrain", {})
        terrain["op"] = ("island.terrain@1.0.0" if terrain.get("op") == "island.lowlands@1.0.0"
                         else "island.lowlands@1.0.0")
        self.draw()

    def fit(self):
        self.graph_scale = max(.2, min(1., (self.w-24)/max((p[0]+164 for p in self.layout.values()), default=1),
                                          (self.h-24)/max((p[1]+140 for p in self.layout.values()), default=1)))
        self.shift = [12, 12]
        self.draw()

    def graph_request(self):
        if self.panel == "gameplay" and self.nodes:
            self.source["layout"] = deepcopy(self.layout)
            self.on_action("game.graph.plan", {"changes": [{"op": "import", "source": deepcopy(self.source)}]})
        elif self.panel == "audio" and self.nodes:
            self.on_action("game.audio.plan", {"changes": {"buses": deepcopy(self.nodes)}})
        elif self.panel == "material":
            self.on_action("game.material.compile", deepcopy(self.graph_doc))
        elif self.panel == "procedural":
            self.on_action("game.world.plan", {k: deepcopy(v) for k,v in self.source.items()
                                               if k in ("cells", "parameters", "graph_ref", "layers")})
        else:
            self.on_status("先讀取指定版本的來源")

    def add_node(self):
        if self.panel == "gameplay" and not self.types:
            return self.on_status("先讀取來源圖與可用型別")
        key = simpledialog.askstring("新增節點", "節點 ID", parent=self)
        if not key or key in self.nodes:
            return
        if self.panel == "material":
            node = {"id": key, "op":"parameter", "type":"scalar", "value":.5}
            mat = self.graph_doc["materials"][self.mat_id]
            if "nodes" not in mat:
                return self.on_status("請先選擇 nodes 格式的材質圖")
            mat["nodes"].append(node)
            self.types[key] = {"in": {}, "out": {"value": "scalar"}}
        else:
            typ = simpledialog.askstring("新增節點", "  ".join(self.types), parent=self)
            if typ not in self.types:
                return
            node = {"node_id":key, "type":typ, "type_version":1, "parameters":{}}
            self.source["nodes"].append(node)
        self.nodes[key] = node
        self.layout[key] = [30, 30]
        self.draw()

    def draw_graph(self):
        c, s = self.canvas, self.graph_scale
        self.ports, self.node_hits = {}, {}
        for key, node in self.nodes.items():
            px, py = self.layout[key]
            x, y = px*s+self.shift[0], py*s+self.shift[1]
            name = node.get("type") if self.panel == "gameplay" else key
            spec = self.types.get(name, {"in":{"in":"data"}, "out":{"out":"data"}})
            width = 155*s
            count = max(len(spec["in"]), len(spec["out"]), 1)
            box = c.create_rectangle(x, y, x+width, y+(42+21*count)*s, fill="#202c39", outline="#526579")
            self.node_hits[box] = key
            c.create_rectangle(x, y, x+width, y+26*s, fill="#264242", outline="")
            title = str(key)[:16]
            c.create_text(x+8*s,y+13*s,anchor="w", text=title, fill=FG, font=("Segoe UI", max(6,int(10*s)), "bold"))
            for side in ("in","out"):
                for i,(port,typ) in enumerate(spec[side].items()):
                    u, v = x+(width if side=="out" else 0), y+(46+i*21)*s
                    self.ports[(key,side,port)] = (u,v,typ)
                    color = GOLD if side=="out" else MINT
                    c.create_oval(u-5,v-5,u+5,v+5,fill=color,outline="")
                    c.create_text(u+(9 if side=="in" else -9)*s, v, text=port, fill=FAINT,
                                  anchor="w" if side=="in" else "e", font=("Consolas",max(6,int(10*s))))
        for edge in self.edges:
            a, b = edge["from"], edge["to"]
            src = self.ports.get((a["node_id"], "out", a["port_id"]))
            dst = self.ports.get((b["node_id"], "in", b["port_id"]))
            if src and dst:
                x,y = src[:2]
                u,v = dst[:2]
                curve = c.create_line(x,y,x+65*s,y,u-65*s,v,u,v,smooth=True,fill="#65a6ae",width=2,arrow="last")
                c.tag_lower(curve)
        if not self.nodes:
            c.create_text(self.w/2,self.h/2, text="請讀取含節點的來源圖", fill=FAINT)
        hint = "拖曳節點排版    黃點連至綠點    右鍵編輯    中鍵平移"
        if self.panel == "procedural":
            p = self.source["parameters"]
            terrain = p.get("graph", {}).get("terrain", {}).get("op", "沿用來源")
            hint = f"種子 {p.get('seed','沿用')}    人口 {p.get('population','沿用')}    地形 {terrain}"
        self.footer.configure(text=hint)

    def hit(self, e):
        for uid in reversed(self.canvas.find_overlapping(e.x,e.y,e.x,e.y)):
            if uid in self.node_hits:
                return self.node_hits[uid]

    def graph_press(self, e):
        for k, (x, y, _) in self.ports.items():
            if abs(e.x-x)<9 and abs(e.y-y)<9 and k[1]=="out" and self.panel!="procedural":
                self.drag = ("link", k, x, y)
                return
        key = self.hit(e)
        if key:
            self.drag = ("node", key, e.x, e.y)

    def graph_motion(self, e):
        kind,key,x,y = self.drag
        self.canvas.delete("preview")
        if kind == "link":
            self.canvas.create_line(x,y,e.x,e.y,fill=GOLD,width=2,tags="preview")
        else:
            u,v = self.layout[key]
            a,b = u*self.graph_scale+self.shift[0]+e.x-x, v*self.graph_scale+self.shift[1]+e.y-y
            self.canvas.create_rectangle(a,b,a+155*self.graph_scale,b+62*self.graph_scale,
                                         outline=GOLD,width=2,tags="preview")

    def graph_release(self, e, start):
        kind,key,x,y = start
        self.canvas.delete("preview")
        if kind == "node":
            a,b = self.layout[key]
            self.layout[key] = [round(a+(e.x-x)/self.graph_scale), round(b+(e.y-y)/self.graph_scale)]
        else:
            for dest,(u,v,typ) in self.ports.items():
                if dest[1]=="in" and abs(e.x-u)<9 and abs(e.y-v)<9:
                    if self.ports[key][2] != typ:
                        return self.on_status(f"{dest[0]}.{dest[2]} 需要 {typ}")
                    self.wire(key[0],key[2],dest[0],dest[2])
                    break
        self.draw()

    def wire(self, a, out, b, port):
        audio = self.panel == "audio"
        old = next((e for e in self.edges if (e["from"]["node_id"] == a if audio else
                    e["to"] == {"node_id":b, "port_id":port})), None)
        edge = link(a,out,b,port)
        if old:
            edge["edge_id"] = old["edge_id"]
        others = [e for e in self.edges if e is not old]
        pending, seen = [b], set()
        while pending:
            node = pending.pop()
            if node in seen or (self.panel=="gameplay" and self.nodes[node].get("type")=="delay"):
                continue
            if node == a:
                return self.on_status(f"循環連線  {a} → {b}")
            seen.add(node)
            pending.extend(e["to"]["node_id"] for e in others if e["from"]["node_id"] == node)
        self.edges[:] = others+[edge]
        if audio:
            self.nodes[a]["to"] = b
        elif self.panel == "material":
            self.nodes[b][port] = a

    def graph_menu(self,e):
        key = self.hit(e)
        if not key or self.panel=="procedural":
            return
        node = self.nodes[key]
        field = {"gameplay":"parameters","audio":"gain_db","material":"value"}[self.panel]
        if field not in node:
            return
        raw = simpledialog.askstring(str(key),field,initialvalue=json.dumps(node[field], ensure_ascii=False),parent=self)
        if raw is not None:
            try:
                value = json.loads(raw)
                if field == "parameters" and not isinstance(value,dict):
                    raise ValueError("需要 JSON 物件")
                node[field] = value
                self.footer.configure(text=f"{key}  ·  {field} = {raw}")
            except ValueError as err:
                self.on_status(str(err))


def link(a,out,b,port):
    return {"edge_id": uuid4().hex, "from":{"node_id":a,"port_id":out}, "to":{"node_id":b,"port_id":port}}
