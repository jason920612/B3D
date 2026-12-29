"""M10-A04 實際 Tk 畫布、原生 CLI、版本鎖定及獨立播放器回放。"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edit(action, source, output):
    from unittest.mock import patch
    import m10_graph_editor as ui

    item = ui.document(source)
    expected = deepcopy(item["source"])
    app = ui.tk.Tk()
    try:
        editor = ui.Editor(app, item, "island", "main")
        app.update()
        canvas = editor.canvas
        expect(canvas.winfo_viewable() and editor.graph == expected, "畫布未顯示或載入時改寫圖")
        duration = editor.nodes["repair"]["parameters"]["duration_ticks"]
        if action == "wire":
            start = editor.ports["verify", "out", "result"]
            end = editor.ports["gate", "in", "condition"]
            edge = next(e for e in expected["edges"] if e["edge_id"] == "condition")
            expect(edge["from"]["node_id"] == "has_fuse", edge)
            edge["from"]["node_id"] = "verify"
        else:
            expect(duration == 150, "重開未見 CLI 修改")
            x, y = expected["layout"]["gate"]
            start, end = (x + 15, y + 15), (x + 37, y + 32)
            expected["layout"]["gate"] = [x + 22, y + 17]
        for event, point in [("<ButtonPress-1>", start), ("<B1-Motion>", end),
                             ("<ButtonRelease-1>", end)]:
            canvas.event_generate(event, x=point[0], y=point[1], state=0 if point == start else 256)
            app.update()
            if event == "<B1-Motion>" and action == "wire":
                expect(canvas.find_withtag("temp"), "拖線時未顯示連線")
        expect(editor.graph == expected, "拖曳結果不符")
        button = next(b for frame in app.winfo_children() for b in frame.winfo_children()
                      if isinstance(b, ui.ttk.Button) and b.cget("text") == "匯出規劃")
        with patch.object(ui.filedialog, "asksaveasfilename", return_value=str(output)):
            button.invoke()
        packet = json.loads(output.read_text(encoding="utf-8"))
        expect(packet["base_revision"] == item["revision"] and
               packet["parameters"]["changes"] == [{"op": "import", "source": expected}], packet)
        print(json.dumps(dict(action=action, tk=app.tk.call("info", "patchlevel"),
                              start=start, end=end, loaded_duration=duration)))
    finally:
        app.destroy()


def check(build, root):
    game, player = (build / name for name in ("b3d-game.exe", "b3d-island.exe"))
    report = {"case": "M10-A04", "sha256": {p.name: digest(p) for p in
              (game, player, build / "b3d_counter_v1.dll", build / "b3d_counter_bad.dll")},
              "gui": [], "versions": {}, "failures": {}, "runs": {}}
    graph_id = "island.repair"
    sequence = 0

    def send(packet, error=None):
        nonlocal sequence
        sequence += 1
        packet["request_id"] = f"roundtrip-{sequence}"
        run = subprocess.run([game, "--root", root], input=json.dumps(packet).encode() + b"\n",
                             capture_output=True, timeout=300)
        reply = json.loads(run.stdout)
        with (root / "protocol.jsonl").open("a", encoding="utf-8") as log:
            print(json.dumps(dict(request=packet, response=reply)), file=log)
        if error:
            expect(not reply["success"] and reply["error"]["code"] == error, reply)
            return reply["error"]["details"]
        expect(run.returncode == 0 and reply["success"], reply)
        return reply["result"]["items"][0]

    def call(op, target=graph_id, base=None, error=None, **params):
        packet = dict(protocol="1.0", workspace="island", branch="main", operation="game." + op,
                      targets=[target], parameters=params)
        if base:
            packet["base_revision"] = base
        return send(packet, error)

    def read(**params):
        return call("graph.read", preview={"has_fuse": True}, **params)

    def publish(name, plan, expected):
        result = call("graph.apply", plan_id=plan["plan_id"])
        item = read()
        expect(item["revision"] == result["revision"] and item["source"] == expected, item)
        record = {key: item[key] for key in ("revision", "semantic_digest", "layout_digest")}
        expect(all(record[k] == plan[k] for k in ("semantic_digest", "layout_digest")), plan)
        report["versions"][name] = dict(record, diff=plan["diff"])
        return item

    def gui(action, item):
        source, output = root / (action + ".read.json"), root / (action + ".plan.json")
        write(source, item)
        result = subprocess.run([sys.executable, __file__, "--ui", action, source, output],
                                stdout=subprocess.PIPE, timeout=45, check=True)
        report["gui"].append(json.loads(result.stdout))
        packet = json.loads(output.read_text(encoding="utf-8"))
        return publish(action, send(packet), packet["parameters"]["changes"][0]["source"])

    def setting(node, **params):
        return {"op": "set", "node_id": node, "parameters": params}

    original = read()
    wired = gui("wire", original)
    expect(wired["semantic_digest"] != original["semantic_digest"], "改線未影響語義")
    expect(wired["layout_digest"] == original["layout_digest"], "改線意外移動節點")
    old = call("play.start", "island", seed=42)["instance_id"]
    stale = call("graph.plan", base=wired["revision"], changes=[setting("repair", duration_ticks=175)])
    plan = call("graph.plan", base=wired["revision"], changes=[setting("repair", duration_ticks=150)])
    expected = deepcopy(wired["source"])
    next(n for n in expected["nodes"] if n["node_id"] == "repair")["parameters"]["duration_ticks"] = 150
    timed = publish("cli", plan, expected)
    final = gui("move", timed)
    for item in (wired, timed, final):
        expect(item["types"] == original["types"] and item["port_contract"] == original["port_contract"],
               "往返後型別或埠契約改變")
    expect(timed["semantic_digest"] != wired["semantic_digest"] and
           timed["semantic_digest"] == final["semantic_digest"] and
           timed["layout_digest"] != final["layout_digest"], "語義或版面摘要錯誤")
    report["source_map"] = final["source_map"]
    expect(any(row.get("script") == "repair.lua" and row["node_id"] == "verify" and row["line"] == 1
               for row in final["source_map"]), "缺少腳本來源行")
    report["published"] = final["source"]

    def reject(name, error, changes=None, **fields):
        details = (call("graph.apply", plan_id=stale["plan_id"], error=error) if changes is None else
                   call("graph.plan", base=final["revision"], changes=changes, error=error))
        candidate = details["candidate"]
        expect(candidate["graph_id"] == graph_id and candidate != final["source"] and
               all(details.get(k) == v for k, v in fields.items()), details)
        nodes = {n["node_id"]: n["parameters"] for n in candidate["nodes"]}
        if name == "stale":
            expect(nodes["repair"]["duration_ticks"] == 175, candidate)
        elif name == "cycle":
            edge = next(e for e in candidate["edges"] if e["edge_id"] == "interact")
            expect(dict(edge, op="reconnect") == changes[0], candidate)
        elif name == "abi":
            expect(nodes["count"]["candidate"] == "counter.bad", candidate)
        else:
            expect(nodes["verify"]["ref"] == fields["ref"], candidate)
        current = read()
        expect(current == final, "拒絕後發布版本改變")
        report["failures"][name] = dict(code=error, details=details, retained=current["revision"])

    reject("stale", "REVISION_CONFLICT", current=final["source"])
    reject("cycle", "INVALID_ARGUMENT", [{"op": "reconnect", "edge_id": "interact",
           "from": {"node_id": "gate", "port_id": "yes"},
           "to": {"node_id": "gate", "port_id": "pulse"}}], field="instant_cycle")
    for quota in ("instructions", "events", "memory", "host"):
        reject(quota, "RESOURCE_EXHAUSTED", [setting("verify", ref=f"test.{quota}.lua")],
               node_id="verify", line=1, limit="host_calls" if quota == "host" else quota,
               ref=f"test.{quota}.lua")
    native = [{"op": "add", "node": {"node_id": "count", "type": "native", "type_version": 1,
               "parameters": {"permission": "counter.write", "candidate": "counter.v1"}}},
              {"op": "connect", "edge": {"edge_id": "counting",
               "from": {"node_id": "inventory", "port_id": "value"},
               "to": {"node_id": "count", "port_id": "value"}}}]
    report["native_control"] = call("graph.plan", base=final["revision"], changes=native)["checks"]
    native[0]["node"]["parameters"]["candidate"] = "counter.bad"
    reject("abi", "CAPABILITY_UNAVAILABLE", native, expected_major=1, actual_major=2)
    expect(read(revision=wired["revision"]) == wired, "舊版無法讀回")
    new = call("play.start", "island", seed=42)["instance_id"]
    for label, instance, version, duration in [("old", old, wired, 120), ("new", new, final, 150)]:
        run = call("play.run", instance, trace=True)
        obs = run["observation"]
        expect(run["policy"]["done"] and obs["returned"] and obs["rewards"] == 1 and
               obs["repair_duration"] == duration, obs)
        trace = Path(run["trace"])
        with trace.open(encoding="utf-8") as stream:
            expect(json.loads(next(stream))["initial"]["graph"] == version["source"], label)
            expect(sum(1 for _ in stream) == run["tick"], "逐步記錄缺漏")
        replay = json.loads(subprocess.check_output([player, "--headless", "--replay", trace], timeout=300))
        # 獨立播放器會建立新的實例，該 ID 不屬於遊戲狀態。
        def state(result):
            return {k: v for k, v in result["observation"].items() if k != "instance_id"}

        expect(replay["replayed"] and state(replay) == state(run) and
               replay["tick"] == run["tick"] and replay["digest"] == run["digest"], replay)
        report["runs"][label] = dict(revision=version["revision"], trace_sha256=digest(trace),
                                     tick=run["tick"], digest=run["digest"], replayed=True,
                                     observation={k: obs[k] for k in ("stage", "repair_duration",
                                                  "returned", "rewards", "beacon", "fuses")})
    expect(report["runs"]["new"]["tick"] - report["runs"]["old"]["tick"] == 30,
           "通關時間差異與維修步數差異不符")
    write(root / "roundtrip.json", report)
    print("M10-A04 OK", sequence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=Path(".runtime/game/build"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/m10"))
    parser.add_argument("--ui", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.ui:
        edit(args.ui[0], Path(args.ui[1]), Path(args.ui[2]))
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="roundtrip-", dir=args.out.resolve()))
        print(folder, flush=True)
        check(args.build.resolve(strict=True), folder)
