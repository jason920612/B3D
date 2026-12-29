"""M18 三入口的物理、特效、演出、導航與群體操作。"""


def build(ctx):
    def params(name, **updates):
        return {**ctx.spec("game." + name)["params"], **updates}

    def add(name, target, **options):
        ctx.add("game." + name, [target], options.pop("parameters", params(name)), **options)

    for verb in ("configure", "intent", "inspect", "query"):
        add("physics." + verb, "sim-physics")

    runtime = ctx.seed("game.runtime.create", [ctx.world], {"fixture": "counter", "seed": 42})
    fx = runtime["items"][0]["instance_id"]
    inspect_fx = ("game.effects.inspect", [fx], {"inputs": True})
    add("effects.configure", fx, read=inspect_fx)
    add("effects.trigger", fx, read=inspect_fx)
    add("effects.step", fx, read=inspect_fx)
    add("effects.inspect", fx)
    add("effects.restore", fx, read=inspect_fx)

    sequence = dict(duration_ticks=20, tracks=[dict(channel="camera", keys=[
        dict(tick=0, value="wide"), dict(tick=8, value="close")])])
    clip = params("animation.compile", graph_ref={"duration_ticks": 4}, sequence_ref=sequence)
    compiled = ctx.seed("game.animation.compile", [ctx.world], clip)["items"][0]
    start = params("animation.play", graph_digest=compiled["graph_digest"])
    for panel in ("animation", "cinematic"):
        shot = "sim-" + panel
        inspect = ("game.animation.inspect", [shot], params("animation.inspect"))
        add("animation.capture", shot, panel=panel)
        add("animation.compile", shot, parameters=clip, panel=panel)
        add("animation.play", shot, parameters=start, panel=panel, read=inspect)
        add("animation.inspect", shot, panel=panel, read=inspect)
        add("animation.ragdoll", shot, panel=panel, read=inspect)

    ctx.seed("game.animation.play", ["sim-shot"], start)
    control = params("cinematic.control", sequence_digest=compiled["sequence_digest"])
    ctx.seed("game.cinematic.control", ["sim-shot"], control)
    add("cinematic.control", "sim-shot", parameters=dict(control, action="seek", time=9),
        read=("game.animation.inspect", ["sim-shot"], params("animation.inspect")))

    nav = ctx.seed("game.nav.build", ["sim-profile"], params("nav.build"))["items"][0]
    add("nav.build", "sim-coast")
    path = params("nav.path", profile_digest=nav["profile_digest"])
    add("nav.path", "sim-coast", parameters=path, read=("game.nav.path", ["sim-coast"], path))
    add("npc.compile", "sim-coast")
    add("npc.control", "sim-npc", parameters=params("npc.control", source_id="sim-coast"),
        read=("game.npc.inspect", ["sim-npc"], params("npc.inspect")))
    add("npc.step", "sim-npc", parameters=params("npc.step", targets=[
        dict(entity_id="player", position_m=[4, 0, 0])]))
    add("npc.inspect", "sim-npc", parameters=params("npc.inspect", tick=1))

    member = dict(entity_id="walker", position_m=[0, 0, 0], group_id="coast")
    add("crowd.configure", "sim-crowd", parameters=params("crowd.configure", members=[member]),
        read=("game.npc.inspect", ["sim-crowd"], dict(entity_ids=["walker"], tick=0,
                                                     channels=["group_id", "position_m"])))
    # 沒有通行權查詢指令。僅在專用實例推進一次仲裁，驗證保存的門權能否擋住
    # 同時起跑時會因識別字排序取得優先權的另一名角色。
    agent = dict(entity_id="guard", position_m=[0, 0, 0], desired_mps=[1, 0, 0],
                 passage=dict(id="arch", direction=1))
    rival = dict(entity_id="archer", position_m=[5, 0, 0], desired_mps=[-1, 0, 0],
                 passage=dict(id="arch", direction=-1))
    add("crowd.steer", "sim-gate", parameters=dict(tick=1, agents=[agent]),
        read=("game.crowd.steer", ["sim-gate"], dict(tick=2, agents=[rival, agent])))
    add("crowd.simulate", "sim-city")


def compare(case, result, reading):
    name = case["operation"]
    a, b = result["items"][0], reading["items"][0]
    request = case["parameters"]
    if name == "game.physics.intent":
        assert a["accepted"] == 1 and a["tick"] == 60
        assert a == b  # task.get 應保留原始量測，僅跨入口比較時去除。
        return ({k: v for k, v in a.items() if k != "step_us"},
                {k: v for k, v in b.items() if k != "step_us"})
    if name == "game.physics.query":
        assert a["results"][0]["hit"] and a["results"][0]["complete"]
    if name.startswith("game.effects."):
        # 儲存版本包含每次量測的耗時。先在單一入口核實版本，再跨入口比較世界摘要。
        assert a["revision"] == b["revision"]
        state = b["state"]
        if name == "game.effects.inspect":
            assert a["snapshot"] == b["snapshot"]
            assert a["state"]["tick"] == 1
            return a["state"], state
        if name == "game.effects.configure":
            return a["state"], {k: v for k, v in state.items() if k != "total_systems"}
        if name == "game.effects.trigger":
            assert b["inputs"][a["accepted_key"]] == request
            assert a["scheduled_tick"] == request["tick"]
        if name == "game.effects.restore":
            assert a["tick"] == 0
        if name == "game.effects.step":
            assert a["tick"] == 1
        return (a["instance_id"], a["tick"], a["digest"]), (b["instance_id"], state["tick"], state["digest"])
    if name == "game.animation.play":
        actor, saved = a["actors"]["guard"], b["actors"]["guard"]
        assert actor["playback_id"] and actor["playback_id"] == saved["playback_id"]
        assert actor["action"] == "start" and saved["playing"]
        return (actor["tick"], actor["action"] == "start", request["graph_digest"]), (
            b["tick"], saved["playing"], saved["graph_digest"])
    if name == "game.animation.inspect":
        assert a == b
        def pose(item):
            return {k: v for k, v in item["actors"]["guard"].items() if k != "playback_id"}
        return pose(a), pose(b)
    if name == "game.animation.ragdoll":
        actor = b["actors"]["guard"]
        rag = actor["ragdoll"]
        assert actor["owner"] == "physics" and not actor["controller_enabled"]
        return a["actors"]["guard"], dict(owner=actor["owner"], status=rag["status"], ledger=rag["ledger"])
    if name == "game.cinematic.control":
        assert a["time"] == 9 and a["channels"]["camera"] == "close"
        return {k: v for k, v in a.items() if k not in ("target", "tick", "status")}, b["cinematic"]
    if name == "game.nav.path":
        assert a["status"] == "complete" and a["corridor"]
    if name == "game.npc.control":
        receipt, actor = a["receipts"][0], b["actors"][0]
        assert actor["active"] and receipt["action"] == "start"
        return (receipt["entity_id"], receipt["effective_tick"], receipt["action"] == "start"), (
            actor["entity_id"], b["tick"], actor["active"])
    if name == "game.crowd.configure":
        assert a["member_count"] == a["group_count"] == 1
        members = [dict(m, position_m=list(map(float, m["position_m"]))) for m in request["members"]]
        return (a["target"], a["tick"], a["member_count"], a["group_count"], members), (
            b["target"], b["tick"], len(b["actors"]), len({m["group_id"] for m in b["actors"]}), b["actors"])
    if name == "game.crowd.steer":
        saved = {row["entity_id"]: row for row in b["items"]}
        assert a["tick"] == 1 and b["tick"] == 2 and a["items"][0]["granted"]
        assert not saved["archer"]["granted"] and saved["archer"]["status"] == "queue"
        def permit(row):
            return {k: row[k] for k in ("entity_id", "granted", "expired", "wait_ticks", "status")}
        return permit(a["items"][0]), permit(saved["guard"])
    if name == "game.crowd.simulate":
        return result["items"], reading["items"]
    return result, reading
