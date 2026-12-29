"""M18 三入口試玩、分析、離線網路錄製與私人 SDK 預覽。"""
from pathlib import Path
import re
import shutil


def read_record(workspace: Path, params: dict) -> dict:
    """無獨立 inspect 的記錄只讀取本次工作空間內指定種類。"""
    from b3d.game import data_root
    from b3d.m19state import load
    key = params["id"]
    if not re.fullmatch(r"(?:rp-[0-9a-f]{32}|(?:patch|island)-[0-9a-f]{64})", key):
        raise ValueError("非研究計畫、補丁或試玩記錄")
    folder = data_root(workspace, "main") / "trial"
    if folder.resolve() != folder or not folder.is_relative_to(workspace.resolve()):
        raise ValueError("研究記錄不在測試工作空間內")
    return load(folder, key)


def _network(ctx):
    instance = ["m18-delivery"]
    p = {"scenario": "A03", "seed": 42}
    recording = ctx.seed("game.net.test", instance, p)["items"][0]
    assert recording["passed"]
    ctx.add("game.net.test", instance, dict(p, seed=43))
    ctx.add("game.net.replay", instance, {"artifact_id": recording["artifact_id"]})
    for op in ("start", "inspect", "step", "join", "leave", "transfer", "watch", "benchmark", "stream", "stop"):
        ctx.skip("game.net." + op, "另由 network、transfer、stream、watch 或 benchmark 組啟動本機伺服器實測。")


def _trial(ctx):
    world = [ctx.world]
    suite = "key_contest_v1"
    params = dict(suite_id=suite, policy_id="driver_rules_v1", seeds=[42],
                  budget=dict(max_instances=1, max_ticks_per_case=600, max_wall_seconds=60))
    first, second = [ctx.seed("game.trial.plan", world, params)["items"][0] for _ in range(2)]
    baseline = ctx.seed("game.trial.run", [first["trial_plan_id"]], {})
    assert baseline["items"][0]["pass_rate"] == 1, baseline["items"]
    ctx.add("game.trial.plan", world, dict(params, seeds=[43]),
            read=("game.trial.inspect", ["$result.items.0.trial_id"], {"fields": ["plan"]}))
    ctx.add("game.trial.run", [second["trial_plan_id"]], {})
    ctx.add("game.trial.inspect", [second["trial_id"]],
            {"fields": ["counts", "world_id", "pass_rate", "arrival_ticks", "coverage", "reasons"]})
    ctx.add("game.trial.compare", [first["trial_id"]], {"candidate_trial_id": second["trial_id"]})
    ctx.add("game.trial.island", world, {"suite_id": suite, "seed": 42},
            read=("m18.record", [], {"id": "$result.replay_id"}))
    ctx.skip("game.trial.revoke", "另由 revoke 組撤銷執行中試玩的有效租約。")


def _research(ctx):
    analyzer = ["m18_door@1"]
    ctx.add("game.research.analyzer.register", analyzer, {"min_ticks": 8},
            read=("game.research.analyzer.list", [], {}))
    ctx.add("game.research.analyzer.list", [], {})
    ctx.add("game.research.analyzer.run", analyzer, {"samples": [
        {"tick": 1, "checkpoint": "door"}, {"tick": 10, "checkpoint": "door"},
        {"tick": 11, "checkpoint": "exit"}]})
    name = "game/trial/query.hpp"
    for rel in (name, "game/trial/benchmark.cpp", "scripts/build_m6.ps1"):
        dest = ctx.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ctx.repo / rel, dest)
    base = ["baseline"]
    params = {"paths": [name], "modules": ["trial"]}
    source = ctx.seed("game.research.source", base, params)
    file = source["files"][0]
    edit = dict(action="replace", path=name, old_digest=file["digest"],
                content=file["content"] + "\n// M18 private source comparison\n")
    patch = dict(modules=["trial"], source_digest=source["source_digest"], changes=[edit])
    stored = ctx.seed("game.research.patch", base, patch)
    ctx.add("game.research.source", base, params)
    ctx.add("game.research.patch", base, dict(patch, changes=[dict(edit, content=edit["content"]+"\n")]),
            read=("m18.record", [], {"id": "$result.patch_id"}))
    ctx.add("game.research.plan", base, dict(source_digest=source["source_digest"],
            patch_id=stored["patch_id"], hypothesis="註解變更應保持查詢結果一致", suite_id="collision_v1",
            budget={"max_wall_seconds": 60}, gates={"pairs": 3}),
            read=("m18.record", [], {"id": "$result.research_plan_id"}))
    for op in ("build", "inspect", "validate", "promote", "rollback"):
        ctx.skip("game.research." + op, "另由 research 組針對已授權的來源摘要實測。")


def _release(ctx):
    # M20 內建的 coast 可直接封裝 SDK，無須編譯或更動 lighthouse。
    world = ["coast"]
    inputs = ctx.repo / ".runtime/m20/breakwater-input/windows"
    if not (inputs / "sdk-dist/b3d-sdk.exe").is_file() or not (inputs / "b3d-install.exe").is_file():
        for op in ("plan", "build", "verify", "inspect", "promote", "rollback"):
            ctx.skip("game.release." + op, "缺少 Breakwater 的 Windows SDK 與安裝工具輸入。")
        return
    private = ctx.path / "m18-sdk"
    shutil.copytree(ctx.repo / "game/vendor/nlohmann", ctx.root / "game/vendor/nlohmann")
    shutil.copytree(inputs / "sdk-dist", private / "sdk-dist")
    shutil.copyfile(inputs / "b3d-install.exe", private / "b3d-install.exe")
    params = dict(products=["sdk"], platforms=["windows-x64"],
                  build_dirs={"windows-x64": private.name})

    def candidate(notes):
        plan = ctx.seed("game.release.plan", world, dict(params, notes=notes))
        return ctx.seed("game.release.build", world, {"plan_id": plan["plan_id"]})["release_id"]

    def switch(release, generation, previous):
        return dict(channel="preview", release_id=release, expected_generation=generation,
                    expected_release_id=previous)

    a, b = candidate("M18 A"), candidate("M18 B")
    assert a != b
    ctx.seed("game.release.verify", world, {"release_id": a})
    ctx.seed("game.release.promote", world, switch(a, 0, None))
    for i, panel in enumerate(("project", "profile")):
        plan = ctx.seed("game.release.plan", world, dict(params, notes="M18 build " + panel))
        ctx.add("game.release.plan", world, dict(params, notes="M18 plan " + panel), panel=panel)
        ctx.add("game.release.build", world, {"plan_id": plan["plan_id"]}, panel=panel)
        ctx.add("game.release.verify", world, {"release_id": b}, panel=panel)
        ctx.add("game.release.inspect", world, {"release_id": b, "section": "packages"}, panel=panel)
        ctx.add("game.release.promote", world, switch(b, 1+i*2, a), panel=panel)
        ctx.add("game.release.rollback", world, switch(a, 2+i*2, b), panel=panel)


def build(ctx):
    _network(ctx)
    _trial(ctx)
    _research(ctx)
    _release(ctx)


def compare(case, result, reading):
    from b3d.m19state import digest
    op = case["operation"]
    if op == "game.research.analyzer.register":
        return result, next(item for item in reading["items"] if item["analyzer_id"] == result["analyzer_id"])
    if op == "game.trial.island":
        return result, dict(reading, replay_id="island-" + digest(reading))
    if op == "game.trial.plan":
        result, reading = result["items"][0], reading["items"][0]["plan"]
    assert result == reading, (op, "重讀不一致")

    def stable(value):
        row = value.copy()
        if op in ("game.net.test", "game.net.replay"):
            item, = row["items"]
            assert item["passed"] and item["first_divergence"] is None
            if op == "game.net.test":
                row["items"] = [{k: v for k, v in item.items() if k not in ("artifact_id", "elapsed_clock_ms")}]
        elif op == "game.trial.plan":
            assert row["trial_id"] == "trial_" + row["trial_plan_id"][3:]
            for key in ("batch", "trial_id", "trial_plan_id"):
                del row[key]
        elif op == "game.trial.run":
            assert row["items"][0]["pass_rate"] == 1
            row["metrics"] = {k: v for k, v in row["metrics"].items() if k not in ("samples", "bytes", "deadline")}
        elif op == "game.trial.compare":
            assert row["items"][0]["paired"] and row["items"][0]["first_divergence"] is None
        elif op == "game.research.plan":
            del row["research_plan_id"]
        elif op == "game.release.build":
            path = Path(row["index_path"])
            assert path.parent.name == row["release_id"] and path.name == "index.json"
            row["index_path"] = str(path.relative_to(path.parent.parent))
        elif op == "game.release.verify":
            assert row["report"]["preview"] and not row["report"]["stable"]
            row["report"] = {k: v for k, v in row["report"].items() if k != "time"}
        elif op in ("game.release.promote", "game.release.rollback"):
            event = row["event"]
            assert event["channel"] == "preview" and event["release_id"] == case["parameters"]["release_id"]
            row["event"] = {k: v for k, v in event.items() if k not in ("time", "report_digest")}
        return row

    return stable(result), stable(reading)
