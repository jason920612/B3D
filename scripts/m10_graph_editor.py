"""離線維修圖編輯器。輸入 graph.read 的 JSON，輸出 graph.plan 請求。"""
import argparse
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk


def document(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    data = data.get("result", data)
    if "items" in data:
        data = data["items"][0]
    return data


def proposal(item, workspace, branch):
    graph = item["source"]
    return {"protocol": "1.0", "request_id": "graph-edit", "operation": "game.graph.plan",
            "workspace": workspace, "branch": branch, "base_revision": item["revision"],
            "targets": [graph["graph_id"]], "parameters": {"changes": [{"op": "import", "source": graph}]}}


class Editor:
    def __init__(self, app, item, workspace, branch):
        self.app, self.item, self.graph = app, item, item["source"]
        self.workspace, self.branch = workspace, branch
        self.selected = self.drag = self.wire = None
        app.title(f'B3D    /    {self.graph["graph_id"]}    /    {item["revision"][:12]}')
        bar = ttk.Frame(app, padding=10)
        bar.pack(fill="x")
        self.types = ttk.Combobox(bar, state="readonly", values=list(item["types"]), width=14)
        self.types.current(0)
        self.types.pack(side="left", padx=6)
        for title, method in [("新增節點", self.add), ("修改屬性", self.edit), ("刪除", self.delete),
                              ("圖註解", self.comments), ("匯出規劃", self.save)]:
            ttk.Button(bar, text=title, command=method).pack(side="left", padx=4)
        ttk.Label(app, text="拖曳標題移動節點。從右側輸出埠拖至左側輸入埠連線。按線條再刪除即可斷線。",
                  padding=8).pack(anchor="w")
        self.canvas = tk.Canvas(app, bg="#101923", width=1040, height=590)
        self.canvas.pack(fill="both", expand=True)
        for key, fn in [("<ButtonPress-1>", self.down), ("<B1-Motion>", self.motion),
                        ("<ButtonRelease-1>", self.up)]:
            self.canvas.bind(key, fn)
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.hot = {}
        self.ports = {}
        self.nodes = {n["node_id"]: n for n in self.graph["nodes"]}
        for index, (key, node) in enumerate(self.nodes.items()):
            x, y = self.graph["layout"].setdefault(key, [20 + index * 20, 420])
            color = "#ffd787" if self.selected == ("node", key) else "#52d6bc"
            ids = [c.create_rectangle(x, y, x+183, y+96, fill="#20344a", outline=color),
                   c.create_text(x+10, y+16, anchor="w", fill=color, text=key),
                   c.create_text(x+10, y+36, anchor="w", fill="white", text=node["type"])]
            for oid in ids:
                self.hot[oid] = ("node", key)
            for side in ("in", "out"):
                for i, port in enumerate(self.item["types"].get(node["type"], {}).get(side, {})):
                    a, b = (x if side == "in" else x+183), y+58+i*20
                    self.ports[key, side, port] = (a, b)
                    self.hot[c.create_oval(a-6, b-6, a+6, b+6, fill=color)] = (side, key, port)
                    c.create_text(a+(10 if side=="in" else -10), b, text=port, fill="white",
                                  anchor="w" if side=="in" else "e")
        for edge in self.graph["edges"]:
            start, end = edge["from"], edge["to"]
            a = self.ports.get((start["node_id"], "out", start["port_id"]))
            b = self.ports.get((end["node_id"], "in", end["port_id"]))
            if a and b:
                tag = ("edge", edge["edge_id"])
                oid = c.create_line(*a, *b, width=3, arrow="last",
                                    fill="#ffd787" if self.selected == tag else "#84abc4")
                self.hot[oid] = tag
                c.tag_lower(oid)

    def hit(self, event):
        for oid in reversed(self.canvas.find_overlapping(event.x-3, event.y-3, event.x+3, event.y+3)):
            if oid in self.hot:
                return self.hot[oid]

    def down(self, event):
        self.selected = self.hit(event)
        if self.selected and self.selected[0] == "node":
            x, y = self.graph["layout"][self.selected[1]]
            self.drag = event.x-x, event.y-y
        elif self.selected and self.selected[0] == "out":
            self.wire = self.selected
        self.draw()

    def motion(self, event):
        if self.drag:
            width = self.canvas.winfo_width()
            height = self.canvas.winfo_height()
            if width <= 1 or height <= 1:
                width, height = self.canvas.winfo_reqwidth(), self.canvas.winfo_reqheight()
            self.graph["layout"][self.selected[1]] = [
                max(10, min(width-195, event.x-self.drag[0])),
                max(10, min(height-100, event.y-self.drag[1]))]
            self.draw()
        if self.wire:
            self.canvas.delete("temp")
            _, key, port = self.wire
            self.canvas.create_line(*self.ports[key, "out", port], event.x, event.y,
                                    fill="white", width=2, tags="temp")

    def up(self, event):
        target = self.hit(event)
        if self.wire and target and target[0] == "in":
            end = {"node_id": target[1], "port_id": target[2]}
            start = {"node_id": self.wire[1], "port_id": self.wire[2]}
            edges = self.graph["edges"]
            prev = next((edge for edge in edges if edge["to"] == end), None)
            if prev:
                prev["from"] = start
            else:
                key = simpledialog.askstring("新增連線", "edge_id")
                if key and all(e["edge_id"] != key for e in edges):
                    edges.append({"edge_id": key, "from": start, "to": end})
        self.drag = self.wire = None
        self.draw()

    def add(self):
        key = simpledialog.askstring("新增節點", "node_id")
        if key and key not in self.nodes:
            self.graph["nodes"].append({"node_id": key, "type_version": 1,
                                        "type": self.types.get(), "parameters": {}})
            self.selected = ("node", key)
            self.draw()
            self.edit()

    def change(self, obj, field):
        text = simpledialog.askstring("JSON", field, initialvalue=json.dumps(obj[field], ensure_ascii=False))
        if text:
            try:
                value = json.loads(text)
                if type(value) is not type(obj[field]):
                    raise ValueError("JSON 型別錯誤")
                obj[field] = value
            except ValueError as exc:
                messagebox.showerror("格式錯誤", str(exc))

    def edit(self):
        if self.selected and self.selected[0] == "node":
            self.change(self.nodes[self.selected[1]], "parameters")

    def comments(self):
        self.change(self.graph, "comments")

    def delete(self):
        if not self.selected:
            return
        edges = self.graph["edges"]
        key = self.selected[1]
        if self.selected[0] == "node":
            self.graph["nodes"].remove(self.nodes[key])
            self.graph["layout"].pop(key, None)
            edges[:] = [e for e in edges if key not in (e["from"]["node_id"], e["to"]["node_id"])]
        if self.selected[0] == "edge":
            edges[:] = [e for e in edges if e["edge_id"] != key]
        self.selected = None
        self.draw()

    def save(self):
        out = filedialog.asksaveasfilename(defaultextension=".json", initialfile="graph-plan.json")
        if out:
            payload = proposal(self.item, self.workspace, self.branch)
            Path(out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()
    window = tk.Tk()
    Editor(window, document(args.source), args.workspace, args.branch)
    window.mainloop()
