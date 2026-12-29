"""依固定基準讀回實測，不以編輯器宣告或啟動成功替代操作證據。"""
from collections import defaultdict
from os.path import normcase, normpath

from b3d import B3DError
from b3d.cli import decode
from b3d.game_commands_m18 import PANELS
from b3d.game_editor_sync import revision
from .actions import actions, digest

SURFACES = ("standalone", "blender", "cli")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _load(folder, pairs):
    collected = defaultdict(list)
    invalid = []
    for path in sorted((folder / "evidence").glob("*.json")):
        try:
            if path.is_symlink() or path.resolve().parent != folder.resolve() / "evidence":
                raise ValueError
            trace = decode(path.read_bytes())
            if not isinstance(trace, dict):
                raise ValueError
            key = tuple(trace.get(k) for k in ("world_id", "panel", "operation"))
            if not all(map(_text, key)) or key[1:] not in pairs:
                raise ValueError
            collected[key].append((path.name, trace))
        except (B3DError, OSError, ValueError, RecursionError):
            invalid.append(path.name)
    return collected, invalid


def _interaction(trace):
    event = trace.get("interaction")
    if not isinstance(event, dict):
        return False
    if trace["surface"] == "cli":
        return event.get("entry") == "b3d execute --stdin"
    if event.get("panel") != trace["panel"]:
        return False
    if trace["surface"] == "blender":
        steps = event.get("actions")
        return (event.get("operator") == "b3d.editor" and isinstance(steps, list)
                and trace["operation"] in steps and "run" in steps)
    return (event.get("mapped") is True and event.get("selected_operation") == trace["operation"]
            and isinstance(event.get("events"), list) and "execute_button.invoke" in event["events"])


def _envelope(record, branch):
    if not isinstance(record, dict):
        return "invalid_envelope"
    req, reply = record.get("request"), record.get("response")
    if not isinstance(req, dict) or not isinstance(reply, dict):
        return "invalid_envelope"
    if not (req.get("protocol") == reply.get("protocol") == "1.0"
            and _text(req.get("operation")) and _text(req.get("workspace"))
            and req.get("branch") == branch and _text(req.get("request_id"))
            and req["request_id"] == reply.get("request_id")
            and isinstance(req.get("parameters"), dict) and isinstance(req.get("options", {}), dict)
            and isinstance(req.get("targets", []), list)):
        return "invalid_request"
    if reply.get("success") is not True or "error" in reply or not isinstance(reply.get("result"), dict):
        error = reply.get("error")
        if isinstance(error, dict) and error.get("code") == "CAPABILITY_UNAVAILABLE":
            return "unsupported"
        return "failed"


def _verify(trace, branch):
    issue = _envelope(trace, branch)
    if issue:
        return issue
    req = trace["request"]
    if req["operation"] != trace["operation"]:
        return "wrong_operation"
    if not _interaction(trace):
        return "invalid_interaction"
    reading = trace.get("reading")
    issue = _envelope(reading, branch)
    if issue:
        return "reading_" + issue
    read = reading["request"]
    if read["workspace"] != req["workspace"] or read["request_id"] == req["request_id"]:
        return "invalid_reading"
    if read["operation"] == "task.get":
        task = trace["response"]["result"].get("task_id")
        result = reading["response"]["result"]
        if (not _text(task) or read["parameters"].get("task_id") != task
                or result.get("task_id") != task or result.get("operation") != req["operation"]
                or result.get("status") != "succeeded" or result.get("next_cursor") is not None
                or not isinstance(result.get("result", {}), dict)):
            return "wrong_task"
        # 持久任務的同步回覆直接來自任務記錄，可逐欄核實而無須依賴投影摘要。
        inline = {"status": result["status"], **result.get("result", {}), "task_id": task}
        if digest(inline) != digest(trace["response"]["result"]):
            return "task_result_mismatch"
    if trace.get("semantic") is None or digest(trace["semantic"]) != digest(trace.get("reopened")):
        return "reopen_mismatch"


def _signature(req):
    # 各副本的路徑前綴及冪等鍵不同，資源 ID、引用順序和其他選項須一致。
    prefix = req["workspace"].rstrip("/\\")

    def relative(value):
        if isinstance(value, str) and (value == prefix or value.startswith((prefix + "/", prefix + "\\"))):
            return "$workspace" + value[len(prefix):]
        if isinstance(value, dict):
            return {k: relative(v) for k, v in value.items()}
        if isinstance(value, list):
            return [relative(v) for v in value]
        return value

    options = {k: v for k, v in req.get("options", {}).items() if k != "idempotency_key"}
    return digest(relative([req["operation"], req["branch"], req.get("targets", []),
                            req["parameters"], req.get("base_revision"), options]))


def _source(trace, key, operation, targets):
    packet = trace["setup"][key]
    action = trace["request"]
    if _envelope(packet, action["branch"]):
        raise ValueError
    req = packet["request"]
    if (req["operation"] != operation or req["workspace"] != action["workspace"]
            or req.get("targets") != targets):
        raise ValueError
    return req, packet["response"]["result"]


def _connection(trace):
    action = trace["request"]
    target, = action["targets"]
    req, source = _source(trace, "alice", "game.net.join", [target])
    player, = source["items"]
    result = trace["response"]["result"]
    item, = result["items"]
    params = action["parameters"]
    join = req["parameters"]
    epoch = source["authority_epoch"]
    if not (_text(target) and player["instance_id"] == target == item["instance_id"]
            and _text(epoch) and epoch == player["authority_epoch"] == result["authority_epoch"]
            == item["authority_epoch"] and source["endpoint"] == result["endpoint"]
            and player["ready"] is True and player["role"] == join["role"] == "player"
            and _text(join["caller"]) and join["caller"] == params["caller"]
            and _text(join["player_id"]) and join["player_id"] == player["player_id"]):
        raise ValueError
    if action["operation"] == "game.net.stream":
        _stream_reading(trace, player, item)
    elif action["operation"] != "game.net.leave" and params["player_id"] != player["player_id"]:
        raise ValueError
    return "connection_id", player["connection_id"], [req], [player["instance_id"], player["player_id"]]


def _stream_reading(trace, player, item):
    params = trace["request"]["parameters"]
    read = trace["reading"]["request"]
    reading = trace["reading"]["response"]["result"]
    observed, = reading["items"]
    expected = dict(caller=params["caller"], connection_id=player["connection_id"],
                    authority_epoch=player["authority_epoch"], resync=True)
    samples = item["samples"]
    if not (item["player_id"] == player["player_id"] and item["connection_id"] == player["connection_id"]
            and read["operation"] == "game.net.inspect" and read["targets"] == [item["instance_id"]]
            and read["parameters"] == expected and observed["instance_id"] == item["instance_id"]
            and params["authority_epoch"] == player["authority_epoch"] == reading["authority_epoch"]
            == observed["authority_epoch"] and reading["endpoint"] == trace["response"]["result"]["endpoint"]
            and len(samples) == params["ticks"] and item["last_tick"] == observed["tick"] == item["tick"] + len(samples)
            and all(s["tick"] == item["tick"] + i for i, s in enumerate(samples, 1))
            and samples[-1]["applied_tick"] == observed["tick"]
            and _text(samples[-1]["applied_digest"])
            and samples[-1]["applied_digest"] == samples[-1]["server_digest"] == observed["packet"]["visible_digest"]
            and item["view"] == observed["packet"]["snapshot"]):
        raise ValueError


def _attempt(trace):
    trial, = trace["request"]["targets"]
    req, source = _source(trace, "active", "game.trial.inspect", [trial])
    item, = source["items"]
    case, = item["cases"]
    first, = case["attempts"]
    result = trace["response"]["result"]
    reopened = trace["reading"]["response"]["result"]
    prior = reopened["attempts"][0]
    if not (_text(trial) and trial == item["trial_id"] and "result" not in case
            and _text(case["case_id"]) and case["case_id"] == result["case_id"] == reopened["case_id"]
            and first["attempt_id"] == case["active"] == prior["attempt_id"]
            and _text(first["task_id"]) and first["task_id"] == prior["task_id"]
            and first["generation"] == prior["generation"] and case["seed"] == reopened["seed"]
            and first["status"] == "running" and prior["status"] == "revoked" and result["revoked"] is True):
        raise ValueError
    sources = [req]
    if "run" in trace["setup"]:
        run, job = _source(trace, "run", "game.trial.run", ["tp_" + trial.removeprefix("trial_")])
        if job["task_id"] != first["task_id"] or run.get("options", {}).get("async") is not True:
            raise ValueError
        sources.append(run)
    return "attempt_id", case["active"], sources, [case["case_id"], case["seed"], first["generation"]]


def _request_checks(op, rows):
    # 僅把可追溯至同副本、同目標的特定欄位視為動態引用。來源、原始要求均不改寫。
    source = {"game.net.leave": _connection, "game.net.watch": _connection, "game.net.stream": _connection,
              "game.net.benchmark": _connection, "game.trial.revoke": _attempt}.get(op)
    ids, signatures, bound = [], set(), set()
    for trace in rows:
        req = trace["request"]
        ids.extend((req["request_id"], trace["reading"]["request"]["request_id"]))
        if not source:
            signatures.add(_signature(req))
            continue
        try:
            field, value, packets, identity = source(trace)
        except (KeyError, IndexError, TypeError, ValueError):
            return {"invalid_setup": True}
        if not _text(value) or value != req["parameters"].get(field):
            return {"setup_reference_mismatch": True}
        ids.extend(packet["request_id"] for packet in packets)
        bound.add(value)
        ref = digest([identity, [_signature(packet) for packet in packets]])
        params = {**req["parameters"], field: ref}
        if op == "game.net.stream":
            # 已核對同一次 join、訂閱及獨立讀回的權威世代，僅在跨副本比較時轉為來源引用。
            params["authority_epoch"] = digest([ref, "authority_epoch"])
        signatures.add(_signature(dict(req, parameters=params)))
    return {"reused_request": len(set(ids)) != len(ids), "request_mismatch": len(signatures) != 1,
            "reused_dynamic_id": bool(source) and len(bound) != len(rows)}


def _evaluate(report, op, hits, base, version, branch):
    cases = defaultdict(dict)
    problems = []
    stale = set()
    for name, trace in hits:
        surface, case = trace.get("surface"), trace.get("case_id")
        if surface not in SURFACES or not _text(case):
            problems.append(dict(file=name, reason="invalid_case"))
            continue
        if trace.get("revision") != base or trace.get("catalog") != version:
            stale.add(surface)
            continue
        group = cases[case]
        if surface in group:
            problems.append(dict(file=name, reason="duplicate", surface=surface, case_id=case))
        issue = _verify(trace, branch)
        if issue:
            problems.append(dict(file=name, reason=issue, surface=surface, case_id=case))
            if issue == "unsupported" and op not in report["unsupported"]:
                report["unsupported"].append(op)
        group[surface] = None if issue else trace

    if stale:
        report["version_mismatch"].append(dict(operation=op, surfaces=sorted(stale)))
    if not cases and not stale:
        report["unexecuted"].append(dict(operation=op, surfaces=list(SURFACES)))
    incomplete = False
    for case, group in cases.items():
        missing = [s for s in SURFACES if s not in group]
        if missing:
            report["unexecuted"].append(dict(operation=op, case_id=case, surfaces=missing))
            incomplete = True
            continue
        rows = list(group.values())
        if any(row is None for row in rows):
            continue
        checks = {
            **_request_checks(op, rows),
            "shared_workspace": len({normcase(normpath(t["request"]["workspace"])) for t in rows}) != len(rows),
            "reading_mismatch": len({t["reading"]["request"]["operation"] for t in rows}) != 1,
            "semantic_mismatch": len({digest(t["semantic"]) for t in rows}) != 1,
        }
        problems.extend(dict(case_id=case, reason=key) for key, failed in checks.items() if failed)

    if problems:
        report["different"].append(op)
        report["issues"].extend(dict(operation=op, **p) for p in problems)
    elif cases and not incomplete:
        report["passed"].append(op)


def compare(root, branch, folder, targets, panels):
    rows = actions()
    version = digest(rows)
    pairs = {(panel, row["operation"]) for row in rows for panel in row["panels"]}
    collected, invalid = _load(folder, pairs)
    items = []
    selected, covered, failed = set(), set(), set()
    expected_pairs = passed_pairs = 0
    for world in dict.fromkeys(targets):
        base = revision(root, branch, world)
        for panel in dict.fromkeys(panels):
            expected = sorted(op for p, op in pairs if p == panel)
            report = {k: [] for k in ("passed", "missing", "unsupported", "unexecuted",
                                      "version_mismatch", "different", "issues")}
            for op in expected:
                _evaluate(report, op, collected[world, panel, op], base, version, branch)
            if not expected:
                report["missing"].append(panel)
            passed = report["passed"]
            selected.update(expected)
            covered.update(passed)
            failed.update(set(expected) - set(passed))
            expected_pairs += len(expected)
            passed_pairs += len(passed)
            items.append(dict(panel=panel, world_id=world, revision=base, catalog=version, **report,
                              complete=bool(expected) and len(passed) == len(expected)))
    summary = dict(registered_operations=len({row["operation"] for row in rows}), registered_pairs=len(pairs),
                   selected_operations=len(selected), expected_pairs=expected_pairs, passed_pairs=passed_pairs,
                   covered_operations=len(covered), passed_operations=len(selected - failed))
    selection_complete = bool(items) and not invalid and all(item["complete"] for item in items)
    return dict(items=items, summary=summary, invalid_files=invalid, selection_complete=selection_complete,
                complete=selection_complete and set(panels) == set(PANELS))
