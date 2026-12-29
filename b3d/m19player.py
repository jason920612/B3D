"""以 M10 公開動作驅動隔離玩家，以獨立的唯讀裁判驗證 M10 與 M15 實際事件。"""
import hashlib
import math
import platform
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import B3DError
from .m19state import digest, directory, encoded, file_digest, load, save


ROUTE = ["accepted", "fuse", "city", "disembark", "stairs", "repair"]
SUITES = {"lighthouse_route_v1": ROUTE, "lighthouse_layout_v1": ROUTE, "lighthouse_rain_blocked_v1": ROUTE,
          "key_contest_v1": ["single_winner", "reconnected", "replayed"]}
POLICIES = ["driver_rules_v1"]
LANDMARKS = dict(zip(["accepted", "fuse", "city", "tower_parking", "tower_entry", "completed"], ROUTE))


def _native(exe, parameters, timeout):
    from .game import _invoke
    envelope = dict(protocol="1.0", request_id=uuid4().hex, workspace="trial", branch="main",
                    operation="game.trial.island", targets=[parameters["world_id"]], parameters=parameters)
    with TemporaryDirectory(prefix="island-") as tmp:
        code, reply = _invoke(["--root", tmp], encoded(envelope) + b"\n", timeout=timeout, binary=exe)
    if reply.get("request_id") != envelope["request_id"] or not reply.get("success") or code:
        error = reply.get("error", {})
        raise B3DError(error.get("code", "EXECUTION_FAILED"), error.get("message", "未取得完整試玩結果。"),
                       error.get("details", {}))
    return reply["result"]


def _contest(report):
    original, replay = report["original"], report["replay"]
    events = []
    claims = [e for e in original["events"] if e.get("target") == "lighthouse_key"]
    winners = [e["player_id"] for e in claims if e["result"] == "success"]
    if (len(claims) == 2 and winners == [original["winner"]] and
            {e["player_id"] for e in claims} == {"alice", "bob"} and
            len({e["tick"] for e in claims}) == 1 and any(e["result"] == "rejected" for e in claims)):
        events.append("single_winner")
    if original["reconnected"]:
        events.append("reconnected")
    if original == replay and original["external_writes"] == 0:
        events.append("replayed")
    ok = events == SUITES["key_contest_v1"]
    return dict(events=events, ticks=max((e.get("tick", 0) for e in original["events"]), default=0),
                verdict="pass" if ok else "fail", reason="consistent" if ok else "contest_mismatch",
                inputs=[row["1"]["input"] for row in original["verdicts"].values()], observations=[original, replay])


def _judge(report):
    authority = report["authority"]
    last = report["last"]
    reached = [e for e in authority if e["type"] == "landmark.reached" and e["target"] in LANDMARKS]
    events = [LANDMARKS[e["target"]] for e in reached]
    rewards = [e for e in authority if e["type"] == "ability.resolved" and e["result"] == "success"]
    blocked = next((e for e in authority if e.get("reason") == "door_sealed" and
                    e["target"] == "warehouse_door" and e["result"] == "rejected"), None)
    steps = [e for e in authority if e["type"] == "character.stepped" and e["position_m"][0] > 600]
    verdict, reason = "fail", report["stop_reason"]
    if len(rewards) > 1 or last["rewards"] > 1:
        reason = "duplicate_reward"
    elif blocked:
        reason = "door_sealed"
    elif events != ROUTE[:len(events)]:
        reason = "checkpoint_order"
    elif reason == "frames_exhausted":
        verdict = "inconclusive"
    elif events == ROUTE and len(rewards) == 1 and last["rewards"] == 1 and last["fuses"] == 0 and last["beacon"]:
        climbed = dict.fromkeys(e["target"] for e in steps
                                if reached[3]["tick"] <= e["tick"] <= reached[4]["tick"])
        if list(climbed) != ["step/1", "step/2", "step/3"]:
            reason = "stairs_skipped"
        elif last["returned"]:
            verdict, reason = "pass", "returned"
    elif reason == "returned":
        reason = "missing_checkpoint_or_reward"
    return dict(events=events, checkpoints=reached, verdict=verdict, reason=reason, failure_event=blocked,
                reward_count=len(rewards), stair_events=steps)


def _exe(case):
    from .game import runtime_binary
    exe = Path(case.get("executable") or runtime_binary("game.trial.island")).resolve()
    if not exe.is_file():
        raise B3DError("CAPABILITY_UNAVAILABLE", "請先建置含 trial 與 play 或 network 的原生宿主。")
    return exe


def _timeline(report, divergence):
    rows = []
    relevant = {e["tick"] for e in report["authority"]}
    if divergence:
        relevant.add(divergence["tick"])
    for state, command in zip(report["states"], report["inputs"]):
        tick = state[0]
        if tick in relevant or tick % 120 == 0 or tick == report["ticks"]:
            rows.append(dict(tick=tick, action=",".join(a["action"] for a in command["actions"]) or "wait",
                             state=dict(zip(report["state_fields"], state)),
                             divergence=bool(divergence and divergence["tick"] == tick)))
    return {"events": rows}


def _difference(original, actual):
    for a, b in zip(original["states"], actual["states"]):
        if a != b:
            fields = original["state_fields"]
            key = next((i for i in range(2, len(fields)) if a[i] != b[i]), 1)
            return dict(tick=b[0], entity="p1", field=fields[key], expected=a[key], actual=b[key])
    if original["ticks"] != actual["ticks"]:
        return dict(tick=min(original["ticks"], actual["ticks"]) + 1, entity="p1", field="ticks",
                    expected=original["ticks"], actual=actual["ticks"])


def play(root, request, case):
    suite = case["suite_id"]
    if suite not in SUITES or case["policy_id"] not in POLICIES:
        raise B3DError("INVALID_ARGUMENT", "未知的試玩套件或策略。")
    exe = _exe(case)
    budget = case["budget"]
    params = dict(world_id=case["world_id"], suite_id=suite, seed=case["seed"],
                  max_ticks=min(36000, budget.get("max_ticks_per_case", 36000)))
    if suite == "lighthouse_rain_blocked_v1":
        params.update(weather="rain", sealed_door=True)
    if case.get("external_frames") is not None:
        params["external_frames"] = case["external_frames"]
    binary = file_digest(exe)
    report = _native(exe, params, budget.get("max_wall_seconds", 120))
    if file_digest(exe) != binary:
        raise B3DError("PLAN_EXPIRED", "試玩期間建置已變更。")
    if suite == "lighthouse_layout_v1":
        # Earlier native hosts silently ran the built-in route for unknown suites.
        initial = report["initial"]
        world, seed = params["world_id"], params["seed"]
        weather = "rain" if hashlib.sha256(world.encode()).hexdigest()[0] < "8" else "clear"
        slot = int(hashlib.sha256(f"{world}:{seed}".encode()).hexdigest()[:4], 16) % 11
        center = initial.get("door_bindings", {}).get("warehouse_door", {}).get("center_m")
        if (initial.get("world_id") != world or initial.get("seed") != seed or
                initial.get("weather") != weather or not center or center[1:] != [32, 1.3] or
                not math.isclose(center[0], -7 + (slot - 5) * .1, rel_tol=0, abs_tol=1e-10)):
            raise B3DError("CAPABILITY_UNAVAILABLE", "宿主未產生指定的燈塔配置，請重建 play 和 trial。")
    report["lock"] = dict(binary=binary, build_id=case.get("build_id"), policy_id=case["policy_id"],
                          parameters={k:v for k,v in params.items() if k != "external_frames"})
    report["environment"] = {"platform": platform.platform(), "machine": platform.machine(), "tick_hz": 60}
    if suite == "key_contest_v1":
        report.update(_contest(report))
    else:
        for observation in report["observations"]:
            observation.pop("instance_id", None)
        report.update(_judge(report))
        report["timeline"] = _timeline(report, None)
    report["visual"] = "unverified"
    return report


def execute(root, request):
    d = directory(root, request)
    p = request["parameters"]
    world = request["targets"][0]
    prior = None
    if "replay_id" in p:
        prior = ({k:v for k,v in p["recording"].items() if k != "replay_id"}
                 if "recording" in p else load(d, p["replay_id"]))
        if "island-" + digest(prior) != p["replay_id"]:
            raise B3DError("PLAN_EXPIRED", "回放證據與摘要不同。")
        try:
            return _run(d, root, request, p, world, prior)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise B3DError("INVALID_ARGUMENT", "回放證據缺欄或格式不符。") from exc
    return _run(d, root, request, p, world, prior)


def _run(d, root, request, p, world, prior):
    if prior is not None:
        if (prior["lock"]["binary"] != file_digest(_exe({}))
                or prior["environment"]["platform"] != platform.platform()):
            raise B3DError("PLAN_EXPIRED", "回放證據或執行檔已變更。")
        source = prior["lock"]["parameters"]
        if world != source["world_id"]:
            raise B3DError("PLAN_EXPIRED", "回放世界與原鎖不同。")
        frames = [r["actions"] for r in prior["inputs"]] if "states" in prior else None
        if "replace" in p:
            change = p["replace"]
            if not frames or change["tick"] > len(frames):
                raise B3DError("INVALID_ARGUMENT", "替代動作超出原回放範圍。")
            frames[change["tick"] - 1] = change["actions"]
    else:
        source = p
        frames = p.get("external_frames")
    case = dict(world_id=world, seed=source.get("seed", 42), suite_id=source.get("suite_id", "lighthouse_route_v1"),
                policy_id=POLICIES[0], external_frames=frames,
                budget={"max_ticks_per_case": source.get("max_ticks", 36000)})
    report = play(root, request, case)
    if prior is not None:
        if "states" in prior:
            for key, value in prior["initial"].items():
                if key != "instance_id" and report["initial"].get(key) != value:
                    raise B3DError("PLAN_EXPIRED", "起始快照無法由原鎖重建。", {"field": key})
            diff = _difference(prior, report)
            report["first_divergence"] = diff
            report["timeline"] = _timeline(report, diff)
            report["reproduced"] = diff is None and prior["authority"] == report["authority"]
        else:
            report["reproduced"] = prior["original"] == report["replay"]
        report["parent_id"] = p["replay_id"]
    elif report.get("failure_event"):
        event = report["failure_event"]
        prefix = [r["actions"] for r in report["inputs"][:event["tick"]]]
        reduced = play(root, request, dict(case, external_frames=prefix))
        if reduced["failure_event"] == event and reduced["reason"] == report["reason"]:
            reduced_id = "island-" + digest(reduced)
            save(d, reduced_id, reduced)
            report["reduced"] = {"replay_id": reduced_id, "ticks": reduced["ticks"], "method": "first_rejection"}
    evidence = "island-" + digest(report)
    save(d, evidence, report)
    return dict(report, replay_id=evidence)
