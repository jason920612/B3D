"""三入口各自執行試玩、模組切換、分岔與重播，僅共用起始版本。"""
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory


def build(ctx):
    def seed(op, target, base=None, **params):
        return ctx.seed("game." + op, [target], params, base)["items"][0]

    def counter():
        return seed("runtime.create", ctx.world, fixture="counter", seed=42)["instance_id"]

    # 只在另份副本預算內容識別。三個入口都必須先寫出有效計畫，後續才能套用。
    from b3d import game
    module = counter()
    candidate = dict(candidate="counter.v2")
    with TemporaryDirectory() as tmp:
        probe = copytree(ctx.path, Path(tmp) / "probe", ignore=ignore_patterns("*.lock"))
        request = dict(protocol="1.0", request_id="module-preview", branch="main",
                       operation="game.module.plan", targets=[module], parameters=candidate)
        planned = game.execute(probe, request)["items"][0]["plan_id"]
    inspect = ("game.module.inspect", [module], {})
    ctx.add("game.module.plan", [module], candidate, read=inspect)
    ctx.cases[-1]["defer"] = True  # 套用後才能透過 module_switches 核對原計畫。
    ctx.add("game.module.apply", [module], dict(plan_id=planned), read=inspect)
    ctx.add(*inspect)

    read = ("game.runtime.inspect", ["$result.items.0.instance_id"], {})
    for panel in ("play", "profile"):
        live, halted = counter(), counter()
        ctx.add("game.runtime.create", [ctx.world], dict(fixture="counter", seed=7), panel=panel, read=read)
        ctx.add("game.runtime.step", [live], dict(ticks=4, expected_tick=0), panel=panel, read=read)
        ctx.add("game.runtime.inspect", [live], dict(include=["state", "events"]), panel=panel)
        ctx.add("game.runtime.stop", [halted], {}, panel=panel, read=read)

    history = counter()
    seed("runtime.step", history, expected_tick=0, ticks=2)
    fork = seed("snapshot.save", history)["snapshot_id"]
    seed("runtime.step", history, expected_tick=2, ticks=4,
         inputs=[dict(tick=3, source="ai", sequence=1, add=7)])
    replay = dict(instance_id=history, end_tick=6)
    ctx.add("game.snapshot.save", [history], dict(tick=4),
            read=("game.replay.verify", ["$result.items.0.snapshot_id"], replay))
    ctx.add("game.snapshot.restore", [fork], {}, read=read)
    ctx.add("game.replay.verify", [fork], replay)

    world = ctx.world
    source = str(ctx.root / "game/editor/sample.gltf")
    base = seed("asset.import", world, format="gltf", path=source)["revision"]

    def compile_scene(revision):
        sources = [dict(asset_id=world, revision=revision)]
        return seed("asset.compile", world, sources=sources)["manifest_digest"]

    original = compile_scene(base)
    change = dict(world_id=world, resource_id="door", layer="override",
                  field="base_color", value=[.8, .25, .5, 1])
    plan = seed("editor.plan", world, base, changes=[change])
    revised = seed("editor.apply", world, base, plan_id=plan["plan_id"])["revision"]
    updated = compile_scene(revised)
    assert original != updated
    start = dict(mode="headless", seed=42, manifest_digest=original)
    binding = dict(player_id="p1", controller="cli", until_tick=60)
    packet = dict(player_id="p1", input_seq=1, target_tick=1,
                  actions=[dict(action="interact", value=True)])
    for panel in ("gameplay", "play"):
        live, bot = [seed("play.start", world, **start)["instance_id"] for _ in range(2)]
        snapshot = seed("play.save", live)["snapshot_id"]
        controls = "ui" if panel == "gameplay" else panel
        ctx.add("game.play.start", [world], start, panel=panel)
        ctx.add("game.play.restore", [snapshot], dict(mode="headless"), panel=panel)
        ctx.add("game.player.bind", [live], binding, panel=controls)
        ctx.add("game.input.submit", [live], packet, panel=panel)
        ctx.add("game.play.update", [live], dict(target_tick=1, manifest_digest=updated), panel=panel)
        ctx.add("game.play.step", [live], dict(ticks=1, expected_tick=0), panel=panel)
        ctx.add("game.player.observe", [live], dict(player_id="p1", input_seq=1), panel=controls)
        ctx.add("game.play.entities", [live], dict(entity_ids=["door"], expected_tick=1), panel=panel)
        ctx.add("game.play.capture", [live], dict(scene_id=world, tick=1, entities=["door"],
                fields=["position", "velocity"]), base=revised, panel=panel)
        ctx.add("game.play.save", [live], {}, panel=panel)
        ctx.add("game.play.run", [bot], dict(ticks=3, trace=False), panel=panel)
        ctx.add("game.play.stop", [bot], {}, panel=panel)
    player = seed("play.start", world, **start)["instance_id"]
    seed("player.bind", player, **binding)
    ctx.add("game.input.submit", [player], packet, panel="ui")


def compare(case, result, reading):
    op = case["operation"]
    a, b = result["items"][0], reading["items"][0]

    def project(row, fields):
        return {k: row[k] for k in fields}

    if op in ("game.runtime.create", "game.runtime.step", "game.runtime.stop", "game.snapshot.restore"):
        fields = ["instance_id", "world_id", "generation", "revision", "counter", "digest",
                  "event_cursor", "tick", "step", "status", "module_lock"]
        assert a["instance_id"] == b["instance_id"]
        if op == "game.snapshot.restore":
            fields += ["parent_instance_id", "parent_generation", "fork_tick"]
            assert a["instance_id"] != a["parent_instance_id"] and a["fork_tick"] == a["tick"] == 2
        elif op == "game.runtime.step":
            assert a["committed"] == a["tick"] == a["counter"] == 4
        elif op == "game.runtime.stop":
            assert a["status"] == "stopped"
        return project(a, fields), project(b, fields)
    if op in ("game.module.plan", "game.module.apply"):
        change, = b["module_switches"]
        assert b["module_lock"] == change["after_lock"]
        assert a["after_lock"]["candidate"] == "counter.v2"
        if op == "game.module.apply":
            assert a["plan_id"] == case["parameters"]["plan_id"] and a["pending_writers"] == 0
            return project(a, ["change", "module_lock"]), dict(change=change, module_lock=b["module_lock"])
        fields = ["before_lock", "after_lock", "input_boundary", "tick", "event_cursor"]
        return project(a, fields), project(change, fields)
    if op in ("game.snapshot.save", "game.replay.verify"):
        assert b["passed"] and b["first_divergence"] is None and b["counter"] == 13
        if op == "game.snapshot.save":
            assert a["snapshot_id"] == "snap-" + a["digest"]
            return (project(a, ["instance_id", "snapshot_id", "tick"]),
                    dict(instance_id=b["instance_id"], snapshot_id=b["snapshot_id"], tick=b["start_tick"]))
    if op in ("game.module.inspect", "game.runtime.inspect", "game.replay.verify"):
        # 獨立讀取會重新分配工作程序與租約，僅比較該實例的全部持久內容。
        def state(row):
            data = {k: v for k, v in row.items() if k not in ("lease_id", "worker_pid")}
            if op == "game.runtime.inspect":
                metrics = row["state"]["metrics"]
                data["state"] = dict(row["state"], metrics={
                    k: v for k, v in metrics.items() if k not in ("system_ns", "tick_ns")})
            return data

        if op == "game.runtime.inspect":
            assert a["state"] == b["state"]  # 同一副本重讀時，連逐步耗時也應保持原值。
        return state(a), state(b)
    if op == "game.play.save":
        # 每次試玩存檔產生新 UUID。先驗證任務與回應引用相同存檔，才比較跨副本的內容摘要。
        assert a["snapshot_id"] == b["snapshot_id"] == result["snapshot_id"] == reading["snapshot_id"]
        assert a["snapshot_id"].startswith("save-") and a["digest"]

        def save(row):
            item = dict(row["items"][0], snapshot_id="save")
            return dict(row, items=[item], snapshot_id="save")

        return save(result), save(reading)
    if op == "game.player.observe":
        assert a["dialogue"] and a["input_seq"] == a["tick"] == 1
    if op == "game.play.capture":
        assert a["changes"][0]["field"] == "position" and a["excluded"][0]["field"] == "velocity"
    return result, reading
