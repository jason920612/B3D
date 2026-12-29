"""核對兩個實際三世界版本的本機預覽切換。"""
import json
from pathlib import Path
from b3d import m20
from scripts.m20_compare import qa_targets


def check(ok, label):
    if not ok:
        raise ValueError(label)


REPORT_DIR = Path(__file__).resolve().parents[1] / "docs/game"
# 由已驗收前版決定世界變更規則，不採用候選自稱的版本名稱或變更類型。
BASELINE_PINS = {
    "causeway": ("551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727",
                 "443c8795cf1a29e800f19a7fc1bd099df7bb17ca4d399ff0f1459ef0b3820945"),
    "estuary": ("f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674",
                "c9fa23618576577e783c5fd3f144d05f97c03aa06f1047640a1754ad53077d2c"),
}


def trusted_baseline(previous, expected=None):
    pin = m20.digest(previous)
    names = [name for name, (index_pin, _) in BASELINE_PINS.items() if pin == index_pin]
    check(len(names) == 1 and expected in (None, names[0]), "unexpected previous index")
    name = names[0]
    raw = (REPORT_DIR / f"M20_{name.upper()}_INTEGRATION.json").read_bytes()
    check(m20.digest(raw) == BASELINE_PINS[name][1], "previous integration report")
    report = json.loads(raw)
    check(report["release_id"] == previous["release_id"] and report["external_distribution"] is False and
          report["evidence_sha256"]["packages/index.json"] == pin, "previous integration index")
    return name


def check_pair(current, previous, expected=None):
    for data in (current, previous):
        body = dict(data)
        rid = body.pop("release_id")
        check(m20.digest(body) == rid and data["external_distribution"] is False, "local release identity")
        check(qa_targets(data) == ["coast", "gate", "lamp"], "three-world targets")
        check(len(data["packages"]) == len(m20.MATRIX) and
              {(p["product"], p["platform"]) for p in data["packages"]} == set(m20.MATRIX), "matrix")
    check(previous["release_id"] != current["release_id"], "same release")
    baseline = trusted_baseline(previous, expected)
    for name in ("gate", "lamp"):
        for key in ("world_revision", "content_sha256"):
            same = previous["worlds"][name][key] == current["worlds"][name][key]
            check(same == (baseline == "estuary"), name + " unexpected " + key)
    return baseline


def check_history(report, current, expected=None, delta=None):
    adjacent = report["adjacent"]
    previous = adjacent["index"]
    baseline = check_pair(current, previous, expected)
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
            replaced = baseline == "causeway" and p["product"] in ("editor", "player")
            expected_worlds = ("gate", "lamp") if replaced else ()
            check(len(changes) == len(expected_worlds), "world delta coverage")
            for name in expected_worlds:
                path = "worlds/" + m20.digest(name.encode()) + ".json"
                change, = [r for r in changes if r["path"] == path]
                for key, index in (("old", previous), ("new", current)):
                    check(change[key]["path"] == path and
                          change[key]["sha256"] == index["worlds"][name]["content_sha256"],
                          "world delta " + name)
