"""比較 M09 兩種接觸解法、還原、取消、權威回放及 CPU 成本。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_m9 import EXE, Physics
from tests.test_m9_route import course


def check(value, reason):
    if not value:
        raise RuntimeError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, obj):
    raw = (json.dumps(obj, ensure_ascii=False, separators=(",", ":"))+"\n").encode()
    path.write_bytes(raw)
    return digest(raw)


def peak(root):
    if sys.platform == "linux":
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                args = (proc/"cmdline").read_bytes().decode().split("\0")
                if "--host" in args and "--root" in args and Path(args[args.index("--root")+1]).resolve() == root:
                    for line in (proc/"status").read_text().splitlines():
                        if line.startswith("VmHWM:"):
                            return int(line.split()[1])*1024
            except (OSError, UnicodeError):
                pass
    else:
        from m9_capture import peak_for
        return peak_for(root)
    return None


def inputs():
    walk = dict(kind="character", entity_id="player", move=[1, 0])
    car = dict(kind="vehicle", entity_id="car")
    commands = [(1, 83, walk), (84, 1, dict(walk, jump=True)), (85, 130, walk),
                (215, 180, dict(car, drive=1)), (395, 240, dict(car, brake=1))]
    return [dict(cmd, tick=tick, duration_ticks=n, source="pilot", sequence=i)
            for i, (tick, n, cmd) in enumerate(commands, 1)]


def run(out, backend):
    expected = "block.ldlt.1" if backend == "block" else "projected.sor.1"
    other = "sweep" if backend == "block" else "block"
    intents = inputs()
    with Physics() as sim:
        info = sim.configure(backend=backend, bodies=course(), targets=["island", "twin"])
        check(all(s["capabilities"]["solver_id"] == expected for s in info), "solver selection")
        first = sim.step(ticks=634, intents=intents, trace=True)
        memory = peak(Path(sim.temp.name).resolve())
        check(memory and memory > 0, "host peak unavailable, install psutil on Windows")
        twin = sim.step(targets=["twin"], ticks=84, intents=intents[:2], trace=True)
        check(first["trace"][:84] == twin["trace"], "first segment")
        check(twin["bodies"][0]["control"]["jumped"], "jump missing")
        fork = sim.configure(targets=["fork"], restore_from="island", tick=84)
        check(fork["digest"] == twin["digest"], "restored branch mismatch")
        sw = sim.configure(targets=["switched"], restore_from="twin", tick=84, backend=other)
        check(sw["backend_change"] == {"from":backend, "to":other, "tick":84, "warm_start":False},
              "backend switch")
        check(sw["bodies"] == fork["bodies"], "pose drift on switch")
        check(all(c.get("normal_impulse_ns", 0) == 0 for c in sw["contacts"]), "warm cache")
        # Cancel one instance only. A separate caller resumes from the same committed tick.
        rid = "game_" + uuid4().hex
        (Path(sim.temp.name)/(rid+".cancel")).touch()
        try:
            sim.step(targets=["twin"], ticks=550, intents=intents[2:], request_id=rid)
        except RuntimeError as e:
            check(json.loads(str(e))["code"] == "CANCELLED", "wrong cancellation code")
        else:
            raise RuntimeError("unexpected commit after cancellation")
        state = sim.inspect(targets=["twin"])
        check(state["revision"] == twin["revision"] and state["tick"] == 84, "interrupted branch changed")
        resumed = sim.step(targets=["fork"], ticks=550, intents=intents[2:], trace=True)
        check(first["trace"][84:] == resumed["trace"], "resumed digest mismatch")
        second = sim.step(targets=["switched"], ticks=550, intents=intents[2:], trace=True)
        check(second["backend"] == other, "switch lost")
        check(abs(second["bodies"][-1]["velocity_mps"][0]) < .1 and
              second["bodies"][-1]["position_m"][0] > 20, "switch failed to finish")
        check(sim.inspect(targets=["twin"])["revision"] == state["revision"], "isolation lost")
        frames = sim.inspect(start_tick=1, end_tick=634, fields=["bodies", "events", "stats"])["frames"]
        check(first["trace"] == [f["digest"] for f in frames], "full historical replay")
        check(frames[82]["bodies"][0]["control"]["support_id"] == "ferry", "ferry missing")
        check(frames[213]["bodies"][7]["position_m"][0] > 12.5, "crate did not move")
        check(any("crate" in e["pair"] and e["kind"] == "trigger.enter"
                  for f in frames for e in f["events"]), "plate not triggered")
        check(frames[393]["bodies"][-1]["velocity_mps"][0] > 1, "car did not accelerate")
        check(abs(frames[-1]["bodies"][-1]["velocity_mps"][0]) < .1, "car did not stop")
        pairs = [f["stats"]["candidate_pairs"] for f in frames]
        stats = [f["stats"] for f in frames]
        if backend == "block":
            check(all(s["solver_id"] == expected and s["solver_fallbacks"] == 0 for s in stats),
                  "unexpected solver")
            check(sum(s["factorization_count"] for s in stats) > 0, "missing solves")
        from m9_capture import draw
        views = {}
        for hz in (30, 60):
            svg = draw(frames, hz).encode()
            (out/f"{backend}-{hz}.svg").write_bytes(svg)
            views[hz] = {"frames": len(frames[::60//hz]), "sha256": digest(svg)}
        check(sim.inspect()["digest"] == first["digest"], "observer changed authority")
        report = dict(backend=backend, solver_id=expected, ticks=len(frames), switch=sw["backend_change"],
                      switch_final_tick=second["tick"], cancelled_tick=state["tick"],
                      cancel_preserved_revision=True, resumed_ticks=len(resumed["trace"]),
                      peak_host_bytes=memory, candidate_pairs=[min(pairs), max(pairs)],
                      step_us=first["step_us"], cpu_step_us=first.get("cpu_step_us"),
                      thread_cycles=first.get("thread_cycles"), final_digest=first["digest"],
                      factorization_count=sum(s.get("factorization_count", 0) for s in stats),
                      sampled=views)
        report["history_sha256"] = dump(out/(backend+".json"),dict(intents=intents,frames=frames))
        return report, frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    out = parser.parse_args().output
    check(EXE.is_file(), "Set B3D_M9_EXE to a physics build")
    out.mkdir(parents=True)
    os.environ["M9_EVIDENCE_DIR"] = str(out)
    sweep, a = run(out, "sweep")
    block, b = run(out, "block")
    keys = lambda f: [(e["kind"],e["pair"]) for e in f["events"]]
    mismatch = sum(keys(l) != keys(r) for l,r in zip(a,b))
    delta = max(abs(x-y) for l,r in zip(a,b) for i,j in zip(l["bodies"],r["bodies"])
                for x,y in zip(i["position_m"],j["position_m"]))
    check(mismatch == 0 and delta <= .005, "physical route comparison")
    report = dict(case="M09-A07", host_sha256=digest(EXE.read_bytes()), platform=sys.platform,
                  route=[sweep,block], different_event_ticks=mismatch, position_max_component_m=delta,
                  native_sha256=digest((out/"native.jsonl").read_bytes()))
    dump(out/"report.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
