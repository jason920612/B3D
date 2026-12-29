"""將固定步進的原始軌跡輸出成兩種更新率的可播放側視圖。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_m9 import Physics, EXE
from tests.test_m9_route import course


def peak_for(root):
    try:
        import psutil
    except ImportError:
        return None
    for process in psutil.process_iter(["name"]):
        if process.info["name"] != EXE.name:
            continue
        try:
            argv = process.cmdline()
            if "--host" in argv and "--root" in argv and Path(argv[argv.index("--root")+1]).resolve() == root:
                return getattr(process.memory_info(), "peak_wset", None)
        except (psutil.Error, OSError, ValueError, IndexError):
            continue
    return None


def draw(frames, hz):
    # 所有元素只讀取同一組已提交的位置。X、Z 使用相同比例。
    stride = 60 // hz
    selected = frames[::stride]
    body = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-36 -75 1120 134">',
            '<rect x="-36" y="-75" width="1120" height="134" fill="#e6f2fa"/>',
            '<path d="M-36 14 H1084 V59 H-36Z" fill="#76b3d4"/>',
            f'<text x="0" y="-49" fill="#19354b">M09-A07  /  {hz} Hz  /  1 m = 20 px</text>']
    for index in (8, 1, 2, 3, 4, 5, 6, 7, 9, 0):
        def coord(frame):
            x, _, z = frame["bodies"][index]["position_m"]
            return f"{x*20:.4f} {-z*20:.4f}"
        samples = ";".join(map(coord, selected))
        body.append(f'<g><animateTransform attributeName="transform" type="translate" '
                    f'values="{samples}" calcMode="discrete" dur="{len(frames)/60}s" repeatCount="indefinite"/>')
        if index == 0:
            body.append('<rect x="-6" y="-18" width="12" height="36" rx="6" fill="#ea5935"/>')
        elif index == 9:
            body.append('<rect x="-35" y="-4.4" width="70" height="8.8" rx="2" fill="#115e9b"/>'
                        '<rect x="-16" y="-14" width="31" height="10" rx="4" fill="#2a7fc5"/>'
                        '<circle cx="-25" cy="4.6" r="6.4"/><circle cx="25" cy="4.6" r="6.4"/>')
        else:
            w, _, h = frames[0]["bodies"][index]["shape"]["half_m"]
            color = {5: "#197d79", 7: "#b57533", 8: "#d72943"}.get(index, "#526474")
            body.append(f'<rect x="{-20*w}" y="{-20*h}" width="{40*w}" height="{40*h}" fill="{color}"/>')
        body.append("</g>")
    return "".join(body) + "</svg>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime/m9" / f"capture-{time.time_ns()}")
    out = parser.parse_args().output.resolve()
    out.mkdir(parents=True)
    walk = dict(kind="character", entity_id="player", move=[1, 0])
    car = dict(kind="vehicle", entity_id="car")
    commands = [(1, 83, walk), (84, 1, dict(walk, jump=True)), (85, 130, walk),
                (215, 180, dict(car, drive=1)), (395, 240, dict(car, brake=1))]
    intents = [dict(cmd, tick=tick, duration_ticks=n, source="pilot", sequence=i)
               for i, (tick, n, cmd) in enumerate(commands, 1)]
    with Physics() as sim:
        sim.configure(bodies=course(), targets=["island", "twin"])
        first, second = sim.step(ticks=634, targets=["island", "twin"], intents=intents, trace=True)
        if first["trace"] != second["trace"]:
            raise RuntimeError("native replay diverged")
        peak = peak_for(Path(sim.temp.name).resolve())
        for hz, target in ((30, "island"), (60, "twin")):
            frames = sim.inspect(targets=[target], start_tick=1, end_tick=634,
                                 fields=["bodies", "events", "stats"])["frames"]
            if [frame["digest"] for frame in frames] != first["trace"]:
                raise RuntimeError("history replay diverged")
            (out / f"route-{hz}.svg").write_text(draw(frames, hz), encoding="utf-8")
        counts = [frame["stats"]["candidate_pairs"] for frame in frames]
        metrics = {"build": hashlib.sha256(EXE.read_bytes()).hexdigest(), "ticks": len(frames),
                   "step_us": first["step_us"], "peak_host_working_set_bytes": peak,
                   "candidate_pairs_min": min(counts), "candidate_pairs_max": max(counts)}
        (out / "report.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        (out / "history.json").write_text(json.dumps({"bodies": course(), "intents": intents,
                                                       "frames": frames}), encoding="utf-8")
        print(out, metrics)


if __name__ == "__main__":
    main()
