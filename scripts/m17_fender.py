"""M17-A04 多自由度護舷。從原生逐步資料獨立重算各單元體積與能量。"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import sys
import traceback
import uuid

from m17_accept import ROOT, Runner


def require(ok, *detail):
    if not ok:
        raise AssertionError(detail)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dot(a, b):
    return math.fsum(x*y for x, y in zip(a, b, strict=True))


def cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def edges(points, tet):
    x = points[tet[0]]
    return [[points[i][k] - x[k] for k in range(3)] for i in tet[1:]]


def reference(s):
    cells = []
    masses = [0.] * len(s["rest_vertices"])
    for tet in s["tetrahedra"]:
        a, b, c = edges(s["rest_vertices"], tet)
        det = dot(a, cross(b, c))
        require(det > 0, "rest orientation", tet)
        for i in tet:
            masses[i] += s["density"] * det / 24.
        inv = [[x / det for x in row] for row in (cross(b,c), cross(c,a), cross(a,b))]
        cells.append((tet, det, list(zip(*inv))))
    require(math.isclose(sum(masses), 30.), "total mass", sum(masses))
    for i, (actual, expected) in enumerate(zip(s["masses"], masses, strict=True)):
        require(expected > 0 and math.isclose(actual, expected), "nodal mass", i, actual, expected)
    return cells


def measure(s, cells, tick):
    kinetic = .5 * sum(m * dot(v, v) for m, v in zip(s["masses"], s["velocities"], strict=True))
    elastic, volume, minimum, worst = 0., 0., math.inf, 0.
    for tet, det0, basis in cells:
        ds = edges(s["vertices"], tet)
        det = dot(ds[0], cross(ds[1], ds[2]))
        require(det > 0., "inverted", tick, tet)
        ratio = det / det0
        volume += det / 6.
        minimum = min(minimum, det / 6.)
        worst = max(worst, abs(ratio-1))
        # Columns of F by applying the current edge matrix to the material basis.
        f = [[dot(row, x) for row in zip(*ds)] for x in basis]
        mean = sum(dot(col, col) for col in f) / 3.
        dev2 = .25 * sum((dot(u,v) - (mean if i==j else 0.))**2
                         for i,u in enumerate(f) for j,v in enumerate(f))
        elastic += det0/6. * (s["shear_pa"] * dev2 + .5 * s["bulk_pa"] * (ratio-1)**2)
    for key, value in (("volume",volume), ("elastic_energy",elastic), ("kinetic_energy",kinetic)):
        require(math.isclose(value, s[key], abs_tol=1e-9, rel_tol=1e-8), tick, key, value, s[key])
    require(0 < s["min_signed_volume"] <= minimum + 1e-10, tick, "minimum volume", minimum)
    require(s["max_relative_volume_error"] >= worst - 1e-10, tick, "worst cell", worst)
    return kinetic+elastic


def spec(n):
    return dict(type="soft", system_id="fender", model="tetra", subdivisions=n, side=1.,
                density=30., damping=100., shear_pa=400., bulk_pa=50000., substeps=8)


def load(tick, **payload):
    return dict(system_id="fender", tick=tick, kind="load" if payload else "release", payload=payload)


def analyze(frames, n, plate):
    states = [frame["systems"]["fender"] for frame in frames]
    first = states[0]
    cells = reference(first)
    side_count = (n+1)**2
    require(len(cells) == 6*n**3 and len(first["vertices"]) == (n+1)**3, "mesh", n)
    before = work = dissipation = largest_balance = max_spread = max_drift = max_dp = 0.
    old_x, old_v = first["rest_vertices"], [[0.,0.,0.] for _ in first["masses"]]
    curve = []
    for tick, (frame, s) in enumerate(zip(frames, states, strict=True), 1):
        require(frame["tick"] == tick and s["accepted_substeps"] >= s["substeps"], "steps", tick)
        require(all(s[k] == first[k] for k in ("masses", "tetrahedra", "rest_vertices")), tick, "mesh changed")
        x = s["vertices"]
        require(len(x) == len(first["masses"]), "vertex count", tick)
        require(all(abs(p[2]) < 1e-10 for p in x[:side_count]), "base", tick)
        top = [p[2] for p in x[-side_count:]]
        require(abs(sum(top)/side_count - s["height"]) < 1e-9, "mean height", tick)
        expected_work = 0.
        if plate and tick <= 120:
            require(max(top)-min(top) < 1e-9, "plate", tick)
            # The constant-speed drive includes an instantaneous change in plate velocity.
            # Its inertial work uses the average of the old and new boundary speeds.
            delta = x[-1][2] - old_x[-1][2]
            jump = sum(s["masses"][i] * (s["velocities"][i][2] - old_v[i][2])**2
                       for i in range(-side_count, 0))
            expected_work = s["load_force"] * delta - .5 * jump
            curve.append([tick, 1-s["height"], s["load_force"]])
        elif not plate and tick <= 30:
            require(top[-1] < top[0], "loaded corner", tick, top)
            require(abs(s["load_force"] + 20.) < 1e-9, "corner force", tick)
            expected_work = -20. * (x[-1][2] - old_x[-1][2])
            curve.append([tick, 1-top[-1], s["load_force"]])
            max_spread = max(max_spread, max(top)-min(top))
        else:
            require(abs(s["load_force"]) < 1e-10, "released force", tick)
        require(abs(expected_work - s["work"]) < 1e-8, "independent drive work", tick)
        drag = s["damping"] / sum(s["masses"])
        for axis in range(3):
            external = s["support_impulse"][axis] + (s["load_force"]/60 if axis == 2 else 0.)
            dp = sum(m * (s["velocities"][i][axis] - old_v[i][axis] + drag*(x[i][axis]-old_x[i][axis]))
                     for i,m in enumerate(s["masses"]))
            max_dp = max(max_dp, abs(dp - external))
            require(abs(dp - external) < 1e-6, "impulse", tick, axis, dp, external)
        old_x, old_v = x, s["velocities"]
        now = measure(s, cells, tick)
        require(s["dissipation"] >= 0., "negative dissipation", tick)
        work += s["work"]
        dissipation += s["dissipation"]
        balance = now - before + s["dissipation"] - s["work"]
        require(abs(balance - s["energy_residual"]) < 1e-8, "reported balance", tick, balance)
        largest_balance = max(largest_balance, abs(balance))
        max_drift = max(max_drift, abs(now + dissipation - work))
        before = now
    min_volume = min(s["min_signed_volume"] for s in states)
    cell_error = max(s["max_relative_volume_error"] for s in states)
    volume_error = max(abs(s["volume"]-1) for s in states)
    require(volume_error <= .03 and cell_error <= .03, "volume", volume_error, cell_error)
    require(max_drift <= 1e-6 + 1e-4 * sum(abs(s["work"]) for s in states), "energy error", max_drift)
    require(work > 0. and dissipation > 0., "work and drag", work, dissipation)
    if plate:
        loaded = states[119]
        require(abs(loaded["height"]-.8) < 1e-8 and loaded["width"] > 1., "compressed")
        require(loaded["load_force"] < 0. and loaded["elastic_energy"] > 0., "restoring force")
        require(all(.98 <= p[2] <= 1.02 for p in states[-1]["vertices"][-side_count:]), "recovery")
    else:
        require(max_spread > .001, "expected independent top displacements", max_spread)
    return dict(ticks=len(states), cells=len(cells), nodes=len(first["vertices"]),
                accepted_substeps=sum(s["accepted_substeps"] for s in states),
                final_height_m=states[-1]["height"], max_loaded_top_spread_m=max_spread,
                min_signed_volume_m3=min_volume, max_relative_volume_error=volume_error,
                max_cell_relative_volume_error=cell_error, dissipation_j=dissipation, work_j=work,
                max_axis_impulse_error_ns=max_dp,
                final_energy_j=before, max_step_residual_j=largest_balance, max_cumulative_residual_j=max_drift,
                final_digest=frames[-1]["digest"], curve_tick_compression_m_force_z_n=curve)


def reject(run, operation, params, expected):
    old = run.call("inspect", {})
    try:
        run.call(operation, params)
    except RuntimeError as error:
        packet = json.loads(str(error))
        require(packet["code"] == expected, "failure reason", packet)
    else:
        raise AssertionError("missing rejection")
    new = run.call("inspect", {})
    require((old["revision"],old["state"]) == (new["revision"],new["state"]), "failed transaction mutated state")
    return dict(code=expected, revision=old["revision"], digest=old["state"]["digest"])


def negatives(run, tets):
    results = {}
    for case in ("degenerate", "reversed"):
        a,b,c,d = tets[0]
        bad = [[a,a,c,d] if case=="degenerate" else [b,a,c,d], *tets[1:]]
        results[case] = reject(run, "configure", dict(tick=0, systems=[dict(spec(1), tetrahedra=bad)]),
                               "INVALID_ARGUMENT")
    results["wrong_mesh"] = reject(run, "configure",
                                   dict(tick=0, systems=[dict(spec(1), tetrahedra=tets[::-1])]),
                                   "CAPABILITY_UNAVAILABLE")
    run.call("configure", dict(tick=0, systems=[spec(1)]))
    run.call("trigger", dict(load(2, node=7, force=[0,0,-1e6], duration=1),
                             source="test", entity_id="fender", sequence=1))
    results["overload"] = reject(run, "step", dict(steps=2), "EXECUTION_FAILED")
    return results


def cli(exe, root, expected):
    sys.path.insert(0, str(ROOT))
    from b3d import game, store
    from tests.test_cli import invoke
    store.init(root, "護舷")
    game.BINARY = game._HOSTS["game"] = exe.resolve()
    calls = []
    def call(*args):
        code, packet = invoke(*args, "--workspace", str(root))
        require(code == 0, packet)
        calls.append([args, packet])
        return packet["result"]["items"][0]
    target = call("game", "runtime", "create", "test", "--fixture", "counter")["instance_id"]
    call("game", "effects", "configure", target, "--systems", json.dumps([spec(1)]), "--tick", "0")
    call("game", "effects", "trigger", target, "--system-id", "fender", "--entity-id", "fender",
         "--source", "test", "--sequence", "1", "--tick", "1", "--kind", "load",
         "--payload", json.dumps(dict(node=7, force=[0,0,-20], duration=30)))
    step = call("game", "effects", "step", target, "--steps", "30")
    check = call("game", "effects", "inspect", target)
    require(check["state"]["digest"] == step["digest"] == expected, "CLI mismatch", expected, step)
    (root/"cli.json").write_text(json.dumps(calls, indent=2), encoding="utf8")
    return step["digest"]


def check(run):
    cases = {}
    for name,n,is_plate,steps,replay in (("plate",1,True,720,120), ("corner",1,False,60,15),
                                       ("refined",2,False,60,15)):
        triggers = [load(1,height=.8,duration=120),load(121)] if is_plate else [
            load(1,node=(n+1)**3-1,force=[0,0,-20],duration=30)]
        frames = run([spec(n)], triggers, steps=steps, replay=replay)
        case = analyze(frames, n, is_plate)
        arc = run.output / f"frames_{run.number:03}.json.gz"
        case.update(replay_from=replay, replayed_ticks=steps-replay, archive=arc.name, sha256=digest(arc))
        cases[name] = case
        if is_plate:
            tets = frames[0]["systems"]["fender"]["tetrahedra"]
        elif n == 1:
            cli_digest = frames[29]["digest"]
    cases["rejections"] = negatives(run, tets)
    return {"M17-A04-tetra": cases, "corner_tick30": cli_digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT/".runtime/m17"/("fender-"+uuid.uuid4().hex))
    parser.add_argument("--backend", choices=("cpu", "audit"), default="cpu")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Replay requires assertions, run without -O")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(out, flush=True)
    report = dict(executable_sha256=digest(args.exe), platform=platform.platform(), passed=False,
                  backend=args.backend, tick_hz=60)
    try:
        report.update(check(Runner(args.exe, out/args.backend, args.backend)))
        if args.backend=="cpu":
            report["cli_digest"] = cli(args.exe, out/"cli", report["corner_tick30"])
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print("M17-A04", digest(out/"report.json"))


if __name__ == "__main__":
    main()
