"""核對兩個實際三世界版本的本機預覽切換。"""
import json
from pathlib import Path
from b3d import m20
from scripts.m20_compare import qa_targets


def check(ok, label):
    if not ok:
        raise ValueError(label)


def causeway_baseline():
    return json.loads((Path(__file__).resolve().parents[1] /
                       "docs/game/M20_CAUSEWAY_INTEGRATION.json").read_bytes())


def check_pair(current, previous, baseline):
    for data in (current, previous):
        body = dict(data)
        rid = body.pop("release_id")
        check(m20.digest(body) == rid and data["external_distribution"] is False, "local release identity")
        check(qa_targets(data) == ["coast", "gate", "lamp"], "three-world targets")
        check(len(data["packages"]) == len(m20.MATRIX) and
              {(p["product"], p["platform"]) for p in data["packages"]} == set(m20.MATRIX), "matrix")
    check(previous["release_id"] == baseline["release_id"] != current["release_id"] and
          m20.digest(previous) == baseline["evidence_sha256"]["packages/index.json"], "previous index")
    for name in ("gate", "lamp"):
        for key in ("world_revision", "content_sha256"):
            check(previous["worlds"][name][key] != current["worlds"][name][key], name + " unchanged " + key)


def check_history(report, current, baseline, delta=None):
    adjacent = report["adjacent"]
    previous = adjacent["index"]
    check_pair(current, previous, baseline)
    ids = [current["release_id"], previous["release_id"]]
    events = report["events"]
    check(len(events) == 3 and len(report["results"]) == 2, "channel coverage")
    winner = events[0]["release_id"]
    check(winner in ids, "unexpected channel winner")
    others = ids[1 - ids.index(winner)]
    for n, (event, rid, old, op) in enumerate(zip(events, (winner, others, winner),
            (None, winner, others), ("promote", "promote", "rollback")), 1):
        check(event["targets"] == current["targets"] and event["channel"] == "preview" and
              event["generation"] == n and event["release_id"] == rid and event["previous"] == old and
              event["operation"] == op and event["existing_sessions"] == "unchanged" and
              event["save_migration"] == "none", "channel event " + str(n))
    check(report["results"][ids.index(winner)] == report["replay"] and
          report["replay"]["event"] == events[0] and report["replay"]["status"] == "succeeded",
          "channel idempotency")
    for denial in (report["results"][ids.index(others)], report["stale"], adjacent["wrong_previous"]):
        check("event" not in denial and denial["error"] == "REVISION_CONFLICT"
              and denial["details"]["current"] == events[0],
              "channel predecessor")
    check(adjacent["wrong_targets"] == "INVALID_ARGUMENT" and
          report["denied"]["error"] == "PERMISSION_DENIED" and
          report["blocked"]["error"] == "EXECUTION_FAILED", "channel refusal")
    failed = report["tamper"]["report"]
    check(failed["release_id"] == previous["release_id"] and failed["preview"] is False and
          failed["stable"] is False and any(i["archive"] == "failed" for i in failed["items"]),
          "corrupt prior archive")
    if delta is not None:
        check(delta["current"] == ids[0] and delta["previous"] == ids[1], "comparison releases")
        for p in current["packages"]:
            rows = delta["packages"][p["filename"]]["product_changes"]
            changes = [r for r in rows if r["path"].startswith("worlds/")]
            expected = ("gate", "lamp") if p["product"] in ("editor", "player") else ()
            check(len(changes) == len(expected), "world delta coverage")
            for name in expected:
                path = "worlds/" + m20.digest(name.encode()) + ".json"
                change, = [r for r in changes if r["path"] == path]
                for key, index in (("old", previous), ("new", current)):
                    check(change[key]["path"] == path and
                          change[key]["sha256"] == index["worlds"][name]["content_sha256"],
                          "world delta " + name)
