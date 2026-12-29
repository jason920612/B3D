"""M17 的線段、夾布與護舷固定步進案例。由 M17 runner 提供 run。"""

import math


def _must_fail(test, code):
    try:
        test()
    except RuntimeError as exc:
        assert code in str(exc), str(exc)
        return
    raise AssertionError(f"Expected {code}")


def _edge(run):
    left = [[-1, 0, 0], [1, 0, 0]]
    right = [[0, -1, 1], [0, 1, 1]]
    systems = [
        dict(type="ccd", system_id="sweep", edge_a=left, edge_b=right,
             motion=[0, 0, -2], thickness=.02),
        dict(type="ccd", system_id="reverse", edge_a=right[::-1], edge_b=left[::-1],
             motion=[0, 0, 2], thickness=.02),
        dict(type="ccd", system_id="miss", edge_a=left,
             edge_b=[[1.021, -1, 1], [1.021, 1, 1]], motion=[0, 0, -2], thickness=.02),
    ]
    results = run(systems)[0]["systems"]
    for name in ("sweep", "reverse"):
        a, b = results[name]["contact_interval"]
        assert abs(a - .49) <= 1e-4 and abs(b - .51) <= 1e-4
        assert results[name]["minimum_distance"] < 1e-8
    assert results["miss"]["contact_interval"] is None
    assert math.isclose(results["miss"]["minimum_distance"], .021, abs_tol=1e-8)
    return results["sweep"]["contact_interval"]


def _sail(run):
    cloth = dict(type="cloth", system_id="sail", gap=.022, thickness=.02,
                 anchors=[0, 2], cols=3, rows=3, iterations=4, wind_gain=0.)
    pull = dict(system_id="sail", tick=1, kind="load", payload=dict(
        targets=[dict(index=0, position=[-.6, 0, .5]),
                 dict(index=2, position=[.6, 0, .5])], duration=30))
    press = dict(system_id="sail", tick=1, kind="load",
                 payload=dict(point=[0, 0, 0], force=[0, 2, 0], duration=30))
    release = dict(system_id="sail", tick=31, kind="release", payload=dict(anchors=[0, 2]))
    jam = dict(press, tick=2, payload=dict(press["payload"], gap=.019))
    _must_fail(lambda: run([cloth], [pull, jam], steps=2), "EXECUTION_FAILED")
    offset = dict(pull, payload=dict(targets=[dict(index=0, position=[-.5, .01, .5])]))
    narrow = dict(jam, payload=dict(press["payload"], gap=.022))
    _must_fail(lambda: run([dict(cloth, gap=.06)], [offset, narrow], steps=2), "EXECUTION_FAILED")
    _must_fail(lambda: run([dict(cloth, self_collision=True)]), "CAPABILITY_UNAVAILABLE")
    result = {}
    for solver in ("xpbd", "force"):
        trials = []
        for n in (8, 16):
            steps = run([dict(cloth, solver=solver, substeps=n)], [pull, press, release], steps=90)
            data = [row["systems"]["sail"] for row in steps]
            peak = max(s["peak_speed"] for s in data[30:])
            stored = data[29]["elastic_energy"]
            work = sum(s["anchor_work"] for s in data)
            correction = sum(s["correction"] for s in data)
            assert peak > .1 and stored > 0 and work > 0 and correction > 0
            assert data[29]["anchors"] == [0, 2] and data[30]["anchors"] == []
            assert all(abs(p[1]) <= .001000001 for s in data for p in s["vertices"])
            trials.append(dict(substeps=n, peak_speed=peak, anchor_work=work,
                               elastic_at_release=stored, correction=correction,
                               max_stretch=max(s["max_stretch"] for s in data),
                               residual=sum(s["energy_residual"] for s in data)))
        ref = trials[1]["peak_speed"]
        assert abs(trials[0]["peak_speed"] - ref) <= max(.05 * ref, .02)
        result[solver] = trials
    return result


def _fender(run):
    fender = dict(type="soft", system_id="fender", side=1, stiffness=1000, density=30, damping=100)
    tests = []
    triggers = []
    for solver in ("xpbd", "force"):
        for n in (8, 16):
            sid = f"{solver}{n}"
            tests.append(dict(fender, solver=solver, substeps=n, system_id=sid))
            triggers += [
                dict(system_id=sid, tick=1, kind="load", payload=dict(height=.8, duration=120)),
                dict(system_id=sid, tick=121, kind="release", payload={}),
            ]
    frames = run(tests, triggers, steps=720)
    results = {}
    for test in tests:
        sid = test["system_id"]
        data = [row["systems"][sid] for row in frames]
        minimum = min(s["min_signed_volume"] for s in data)
        deviation = max(abs(1 - s["volume"]) for s in data)
        assert minimum > 0 and deviation <= .03
        assert abs(data[119]["height"] - .8) < 1e-8 and data[119]["width"] > 1.
        assert .98 <= data[-1]["height"] <= 1.02
        assert data[119]["load_force"] < 0 and data[119]["elastic_energy"] > 0.
        dissipation = sum(s["dissipation"] for s in data)
        assert dissipation > 0
        results[sid] = dict(min_signed_volume=minimum, volume_error=deviation,
                            dissipation=dissipation, recovered_height=data[-1]["height"],
                            residual=sum(s["energy_residual"] for s in data),
                            peak_speed=max(abs(s["velocity"]) for s in data[120:]),
                            force_displacement=[[s["height"], s["load_force"]] for s in data[:120]])
    for first in ([1, 0, 3, 7], [0, 0, 3, 7]):
        tets = [first, [0, 3, 2, 7], [0, 2, 6, 7], [0, 6, 4, 7], [0, 4, 5, 7], [0, 5, 1, 7]]
        _must_fail(lambda: run([dict(fender, tetrahedra=tets)]), "EXECUTION_FAILED")
    return results


def check(run):
    return {"M17-A03": dict(edge_interval=_edge(run), cloth=_sail(run)),
            "M17-A04": _fender(run)}
