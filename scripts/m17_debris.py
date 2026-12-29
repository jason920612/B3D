"""M17-A01/A02 原生碎片自由飛行、接觸歷史及反力對照。"""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import platform

from m17_accept import Runner


def check(condition, reason):
    if not condition:
        raise AssertionError(reason)


def close(actual, expected, tol=1e-7):
    if isinstance(expected, (list, tuple)):
        error = math.dist(actual, expected)
    else:
        error = abs(actual - expected)
    check(error <= tol, (actual, expected, tol))


def balls(span=1, y=0, z=0, **settings):
    fragments = [dict(fragment_id=name, mass_kg=1, radius_m=.5, position=[x, y, z])
                 for name, x in (("left", -span), ("right", span))]
    return dict(type="fracture", system_id="gate", fragments=fragments, debris=settings)


def impulse(fragment, x):
    return dict(fragment_id=fragment, impulse_ns=[x, 0, 0])


def load(work=10, *impulses):
    payload = dict(work_j=work, point=[0, 0, 0])
    if impulses:
        payload["debris_impulses"] = list(impulses)
    return dict(kind="load", payload=payload)


def body(system, fragment):
    return system["bodies"][system["fragments"][fragment]["body_id"]]


def shot(run, name, config, schedule, restore=0, repeat=()):
    """逐步提交，從已保存的邊界重播並比對完整權威狀態。"""
    run.call("configure", dict(tick=0, systems=[config], backend=run.backend))
    rows = []
    for tick, event in enumerate(schedule, 1):
        if event:
            trigger = dict(source="check", sequence=tick, tick=tick, system_id="gate",
                           entity_id="gate", **event)
            run.call("trigger", trigger)
            if tick in repeat:
                old = run.rev
                check(run.call("trigger", trigger)["duplicate"] and run.rev == old, "duplicate")
        rows.append(run.call("step", dict(trace=True, steps=1))["frames"][0])
    run.call("restore", dict(tick=restore))
    replay = run.call("step", dict(trace=True, steps=len(rows)-restore))["frames"]
    for expected, actual in zip(rows[restore:], replay, strict=True):
        for field in ("events", "digest", "systems", "tick"):
            check(actual[field] == expected[field], (name, field, actual["tick"]))
    with gzip.open(run.output/(name+".json.gz"), "wt", encoding="utf8") as f:
        json.dump(rows, f, separators=(",", ":"), allow_nan=False)
    return rows


def check_flight(run):
    # 斜切球面。軸對齊包圍盒會比球面早報碰撞。
    probe = dict(id="off_axis", start=[-.6, -2, 0], half=[.125]*3, distance=4)
    config = balls() | dict(omega=[0, 0, 2], probes=[probe],
                            bonds=[dict(id="joint", a="left", b="right", threshold_j=0)])
    rows = shot(run, "rotor", config, [dict(kind="release", payload=dict(anchor="joint")), None])
    for row in rows:
        s = row["systems"]["gate"]
        for a in (s["split"]["before"], s["split"]["after"], s["balance"]):
            close(a["kinetic_j"], 4.4, .000441)
            close(a["angular_momentum"], [0, 0, 4.4], .000441)
            close(a["linear_momentum"], [0, 0, 0], 1e-6)
        for name, x in (("left", -1), ("right", 1)):
            close(body(s, name)["position"], [x, 2*x*row["tick"]/60, 0])
            close(body(s, name)["omega"], [0, 0, 2])
        depth = math.sqrt(.5**2-(.4-.125)**2)
        close(s["sweeps"][0]["fraction"], (2-.125-depth-2*row["tick"]/60)/4)
        close(s["debris_ledger"]["residual_j"], 0)
    return s["balance"]


def check_recontact(run):
    def push(j):
        return load(0, impulse("left", j), impulse("right", -j))

    # 兩片先相向各受 1 N·s 而停住，再反向分離，最後以 2 m/s 各自迎面返回。
    hit = load(10, impulse("left", 1), impulse("right", -1))
    rows = shot(run, "siblings", balls(span=.5, restitution=1), [hit, push(-1), push(3), None], restore=1)
    a, b, c, d = (r["systems"]["gate"] for r in rows)
    first, = a["debris_world"]["events"]
    check(first["kind"] == "contact.persist", first)
    close(first["restitution_target_mps"], 0)
    close(first["normal_impulse_ns"], 1)
    close(a["debris_world"]["energy"]["impact_loss_j"], 1)
    close(a["balance"]["kinetic_j"], 0)
    close(body(b, "left")["position"], [-.5-1/60, 0, 0])
    events = [e for s in (b, c, d) for e in s["debris_world"]["events"]]
    begin, = [e for e in events if e["kind"] == "contact.begin"]
    check(any(e["kind"] == "contact.end" for e in events[:events.index(begin)]), events)
    check(begin in c["debris_world"]["events"], begin)
    close(begin["time_s"], 1/120)
    close(begin["restitution_target_mps"], 4)
    close(begin["normal_impulse_ns"], 4)
    close(d["balance"]["kinetic_j"], 4)
    close(body(d, "left")["velocity"], [-2, 0, 0])
    close(body(d, "right")["velocity"], [2, 0, 0])
    return dict(initial=first, recontact=begin, kinetic_j=d["balance"]["kinetic_j"])


def check_wall(run):
    wall = dict(id="stop", position=[-2, 1, 0], half=[.5, 2, 1], restitution=1)
    record = {}
    for old in (True, False):
        config = balls(y=1, walls=[wall], restitution=1)
        name = "old_contact" if old else "new_contact"
        if old:
            config["contacts"] = [dict(fragment_id="left", wall_id="stop")]
        rows = shot(run, name, config, [load(10, impulse("left", -1))])
        s = rows[0]["systems"]["gate"]
        event, = s["debris_world"]["events"]
        reaction, = s["debris_ledger"]["wall_reactions"]
        check(event["kind"] == ("contact.persist" if old else "contact.begin"), event)
        check("wall/stop" in event["pair"] and reaction["wall_id"] == "stop", event)
        j = 1 if old else 2
        close(reaction["impulse_ns"], [-j, 0, 0])
        close(reaction["angular_impulse_nms"], [0, 0, j])
        close(body(s, "left")["velocity"], [j-1, 0, 0])
        close(s["debris_ledger"]["residual_j"], 0)
        record[name] = dict(event=event, reaction=reaction)
    return record


def check_support(run):
    config = balls(z=1, gravity_mps2=[0, 0, -6]) | dict(supports={"pin": dict(fragment_id="left")})
    rows = shot(run, "support", config, [load(), dict(kind="release", payload=dict(anchor="pin"))], restore=1)
    a, b = (r["systems"]["gate"] for r in rows)
    reaction, = a["debris_ledger"]["support_reactions"]
    check(reaction["fragment_id"] == "left", reaction)
    close(reaction["impulse_ns"], [0, 0, .1])
    close(reaction["angular_impulse_nms"], [0, .1, 0])
    close(reaction["external_work_j"], 0)
    close(body(a, "left")["velocity"], [0, 0, 0])
    check(not b["supports"] and not b["debris_ledger"]["support_reactions"], "unreleased support")
    close(body(b, "left")["velocity"], [0, 0, -.1])
    close(body(b, "right")["velocity"], [0, 0, -.2])
    # 半隱式重力每步每個活動碎片耗散 0.5 m (g dt)^2 = 0.005 J。
    for s, u, energy in ((a, 11.99, 11.995), (b, 11.96, 11.985)):
        close(s["balance"]["mass_kg"], 2)
        close(s["debris_ledger"]["gravity_j"], u)
        close(s["debris_ledger"]["total_j"], energy)
    return dict(support=reaction, released=b["debris_ledger"])


def check_pinned_wall(run):
    # 固定期間兩者皆為靜態，解除後沿牆法向的 0.5 m/s 已高於 M9 反彈門檻。
    wall = dict(id="stop", position=[-2, 0, 0], half=[.5, 1, 1])
    config = balls(walls=[wall], gravity_mps2=[-30, 0, 0], restitution=1)
    config.update(supports={"pin": dict(fragment_id="left")},
                  contacts=[dict(fragment_id="left", wall_id="stop")])
    rows = shot(run, "pinned_wall", config, [load(), dict(kind="release", payload=dict(anchor="pin"))],
                restore=1)
    a, b = (r["systems"]["gate"] for r in rows)
    check(not any(e["kind"] == "contact.end" for e in a["debris_world"]["events"]), "lost contact")
    first, = a["debris_ledger"]["support_reactions"]
    close(first["impulse_ns"], [.5, 0, 0])
    event, = b["debris_world"]["events"]
    check(event["kind"] == "contact.persist" and "wall/stop" in event["pair"], event)
    close(event["restitution_target_mps"], 0)
    close(event["normal_impulse_ns"], .5)
    close(body(b, "left")["position"], [-1, 0, 0])
    close(body(b, "left")["velocity"], [0, 0, 0])
    reaction, = b["debris_ledger"]["wall_reactions"]
    close(reaction["impulse_ns"], [-.5, 0, 0])
    return dict(support=first, contact=event, wall=reaction)


def check_box(run):
    kick = dict(fragment_id="left", impulse_ns=[0, 1, 0], point_m=[-.75, 0, 0])
    config = dict(type="fracture", system_id="gate", debris={})
    rows = shot(run, "planks", config, [load(9), load(1, kick), None], restore=1, repeat=(2,))
    a, b, c = (r["systems"]["gate"] for r in rows)
    check(a["sweeps"][0]["blocked"] and not b["sweeps"][0]["blocked"], "bridge")
    check(a["geometry_version"] == 1 and b["geometry_version"] == c["geometry_version"] == 2, "version")
    check(sum(e["kind"] == "fracture.break" for row in rows for e in row["events"]) == 1, "break count")
    close(c["fracture_work_j"], 10)
    close(c["split"]["after"]["kinetic_j"], 0)
    inertia = (.5**2+.1**2)/3
    omega = .25/inertia
    close(body(c, "left")["omega"], [0, 0, omega])
    # 中心對準的探針首先從左上角觸及旋轉木板局部 −Y 面。
    theta = omega*2/60
    entry_y = 2/60 - .125 - (.1+.125*math.sin(theta))/math.cos(theta)
    close(c["sweeps"][1]["fraction"], (2+entry_y)/4)
    close(c["balance"]["linear_momentum"], [0, 1, 0])
    close(c["balance"]["angular_momentum"], [0, 0, -.75])
    close(c["balance"]["kinetic_j"], .5+.25**2/(2*inertia))
    close(c["debris_ledger"]["residual_j"], 0)
    return dict(work_j=c["fracture_work_j"], balance=c["balance"])


def check_reject(run):
    wall = dict(id="stop", position=[-3, 0, 0], half=[.5, 1, 1])
    three = balls()
    three["fragments"].append(dict(fragment_id="mid", position=[0, 0, 0], radius_m=.5, mass_kg=1))
    three["bonds"] = [dict(id="a", a="left", b="mid", threshold_j=1),
                      dict(id="b", a="mid", b="right", threshold_j=100)]
    roll = dict(fragment_id="left", impulse_ns=[0, 1, 0], point_m=[-1, 0, .5])
    rejected = {}
    for name, config, command in (
        ("false_contact", balls(walls=[wall]) | dict(contacts=[dict(fragment_id="left", wall_id="stop")]), load()),
        ("inside_wall", balls(walls=[wall | dict(position=[-1.9, 0, 0])]), load()),
        ("box_roll", dict(type="fracture", system_id="gate", debris={}, omega=[1, 0, 0]), load()),
        ("box_roll_impulse", dict(type="fracture", system_id="gate", debris={}), load(10, roll)),
        ("compound", three, load()),
        ("bonded_impulse", balls(), load(1, impulse("left", 2))),
    ):
        before = run.rev
        try:
            run.call("configure", dict(tick=0, systems=[config], backend=run.backend))
            before = run.rev
            run.call("trigger", dict(source="reject", sequence=1, tick=1, system_id="gate", entity_id="gate", **command))
            before = run.rev
            run.call("step", dict(steps=1))
        except RuntimeError as exc:
            err = json.loads(str(exc))
            check(err["code"] in ("INVALID_ARGUMENT", "CAPABILITY_UNAVAILABLE"), err)
            check(run.call("inspect", {})["revision"] == before, name)
            rejected[name] = err
        else:
            raise AssertionError(name)
    return rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O")
    args.output.mkdir(parents=True)
    report = dict(platform=platform.platform(), exe_sha256=hashlib.sha256(args.exe.read_bytes()).hexdigest(),
                  passed=False)
    output = args.output/"report.json"
    for backend in ("cpu", "audit"):
        run = Runner(args.exe, args.output.resolve()/backend, backend)
        report[backend] = {}
        for case in (check_flight, check_recontact, check_wall, check_support, check_pinned_wall,
                     check_box, check_reject):
            result = case(run)
            report[backend][case.__name__] = result
            output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
            print(backend, case.__name__, flush=True)
    check(report["cpu"] == report["audit"], "backend discrepancy")
    report["passed"] = True
    output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    main()
