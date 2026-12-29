"""從原生玩家檢查雨天碼頭重播、破裂後存檔、髮束和旗布。"""
import argparse
from collections import defaultdict
import ctypes
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
import time


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")


def wait_with_peak(process, timeout):
    if sys.platform.startswith("linux") and process.returncode is None:
        # Reap this PID alone. Linux reports ru_maxrss in KiB, including short-lived peaks.
        deadline = time.monotonic() + timeout
        while True:
            pid, status, usage = os.wait4(process.pid, os.WNOHANG)
            if pid:
                process.returncode = os.waitstatus_to_exitcode(status)
                return {"peak_rss_bytes": usage.ru_maxrss * 1024}
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(process.args, timeout)
            time.sleep(.025)
    process.wait(timeout=timeout)
    # Windows keeps the counters available until the child process handle is closed.
    if os.name == "nt":
        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                        ("peak", ctypes.c_size_t), ("other", ctypes.c_size_t * 7)]
        data = Counters()
        data.cb = ctypes.sizeof(data)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(int(process._handle)), ctypes.byref(data), data.cb)
        if not ok or not data.peak:
            raise RuntimeError("no peak working set")
        return {"peak_working_set_bytes": data.peak}
    return {}


class Run:
    def __init__(self, exe, out, short):
        self.exe, self.out = exe.resolve(strict=True), out.resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.report = dict(executable=str(self.exe), sha256=digest(self.exe),
                           platform=platform.platform(), short=short, commands=[], passed=False)
        self.save()

    def save(self):
        write(self.out / "report.json", self.report)

    def start(self, name, *args):
        print(name, flush=True)
        command = [str(self.exe), *map(str, args)]
        rec = dict(name=name, command=command, start_ns=time.monotonic_ns())
        self.report["commands"].append(rec)
        si = None
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = subprocess.SW_HIDE
        with (self.out / (name + ".json")).open("xb") as log, (self.out / (name + ".stderr")).open("xb") as err:
            p = subprocess.Popen(command, cwd=self.exe.parent, stdout=log, stderr=err, startupinfo=si)
        rec["pid"] = p.pid
        return p, rec

    def finish(self, job, expected=0, error=None):
        p, rec = job
        try:
            memory = wait_with_peak(p, timeout=420)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise
        path = self.out / (rec["name"] + ".json")
        rec.update(returncode=p.returncode, end_ns=time.monotonic_ns(), sha256=digest(path), **memory)
        self.save()
        result = json.loads(path.read_bytes())
        check(p.returncode == expected, f"{rec['name']} exit {p.returncode} {result.get('error')}")
        if error:
            check(result["error"]["code"] == error, rec["name"] + " error code")
        elif expected == 1:
            check(result["policy"]["reason"] == "tick_budget", "unexpected bot stop")
        return result

    def call(self, name, *args, **kwargs):
        return self.finish(self.start(name, *args), **kwargs)


def read_trace(file):
    with file.open(encoding="utf8") as f:
        hdr = json.loads(next(f))
        check(hdr["format"] == "island.trace.1", "format")
        return hdr, [json.loads(line) for line in f]


def compare(reference, rows, label, start):
    check(len(rows) == len(reference)-start, label + " length")
    for i, got in enumerate(rows, start):
        ref = reference[i]
        for k in ("tick", "digest", "events", "actions"):
            check(ref[k] == got[k], f"{label} {k} mismatch tick {i+1}")
        for k in ("stage", "rewards", "effects", "position_m"):
            check(ref["observation"][k] == got["observation"][k], f"{label} {k} tick {i+1}")


def guides(d, tick):
    h = d["hair"]
    check(d["tick"] == h["sample_tick"] == d["flag"]["sample_tick"] == tick, "wind sample tick")
    check(d["wind"] == d["flag"]["wind"] == h["wind"], "wind mismatch")
    check(h["guides"] == 32 and abs(h["length"]-.3) < 1e-10, "guide configuration")
    check(h["lod"] == ("far" if 45 <= tick < 75 else "near"), f"LOD {tick}")
    check(abs(h["yaw_rad"] - min(1, tick/30) * math.pi/2) < 1e-8, f"head yaw {tick}")
    for k, limit in (("root_error", .001), ("stretch", .05), ("tip_jump_m", .005)):
        check(0 <= h[k] <= limit, f"{k} at {tick}")


def detailed(d, tick):
    guides(d, tick)
    h = d["hair"]
    c, s = math.cos(h["yaw_rad"]), math.sin(h["yaw_rad"])
    check(all(len(h[k]) == 32 for k in ("curves", "roots", "tips", "bindings")), "guide count")
    roots, lengths = [], []
    for i, curve in enumerate(h["curves"]):
        check(len(curve) == h["segments"] + 1, "curve size")
        check(curve[0] == h["roots"][i] and curve[-1] == h["tips"][i], "guide endpoints")
        x, y, z = h["bindings"][i]
        root = [a+b for a, b in zip(h["head"], (x*c-y*s, x*s+y*c, z), strict=True)]
        roots.append(math.dist(curve[0], root))
        lengths.extend(math.dist(a, b) for a, b in zip(curve, curve[1:]))
    stretch = max(0, max(lengths)*h["segments"]/.3 - 1)
    check(max(roots) <= .001 and stretch <= .05, "independent guide check")
    flag = d["flag"]
    check(len(flag["vertices"]) == flag["rows"]*flag["cols"], "flag mesh")
    return dict(max_root_error_m=max(roots), max_stretch=stretch, lod=h["lod"],
                flag_points=len(flag["vertices"]), wind=d["wind"])


def analyse(rows, short):
    times, stages, events = defaultdict(list), [], []
    maxima = dict(root_error=0., stretch=0., tip_jump_m=0.)
    winds = set()
    for i, row in enumerate(rows, 1):
        o = row["observation"]
        check(row["tick"] == o["tick"] == i and o["weather"] == "rain", f"island tick {i}")
        d, a = o["dock"], o["effects"]
        guides(d, i)
        winds.add(tuple(d["wind"]))
        if not stages or stages[-1]["stage"] != a["stage"]:
            stages.append(dict(stage=a["stage"], tick=i, position=o["position_m"]))
        events.extend(a["events"])
        for k in maxima:
            maxima[k] = max(maxima[k], d["hair"][k])
        for k, us in d["duration_us"].items():
            check(math.isfinite(us) and us >= 0, "domain cost")
            times[k].append(us)
    check(len(rows) >= 90 and any(any(v != 0 for v in w) for w in winds), "missing wind samples")
    check(set(times) >= {"sail", "gate", "tank", "fender", "dust", "keeper_flag", "keeper_hair"},
          "missing effects timing")
    stats = {}
    for k, values in times.items():
        values.sort()
        check(len(values) == len(rows), k+" timing length")
        stats[k] = {f"p{p}": values[math.ceil(len(values)*p/100)-1] for p in (50, 95, 99)}
    route = None
    if not short:
        check([s["stage"] for s in stages] == list(range(6)), f"stage order {stages}")
        check(sum(e["kind"] == "fracture.break" for e in events) == 1, "fracture count")
        check(any(e["kind"] == "buoy.rise" for e in events), "missing buoy event")
        path = [row["observation"] for row in rows[stages[1]["tick"]-1:stages[-1]["tick"]]]
        check(all(p["grounded"] and not p["blocked"] and not p["driving"] for p in path), "dock obstacle")
        points = [p["position_m"] for p in path]
        distances = [math.dist(a, b) for a, b in zip(points, points[1:])]
        check(max(distances) <= 4/60 + 1e-10, "dock player skipped a step")
        crossing = [i for i, (a, b) in enumerate(zip(points, points[1:]))
                    if a[0] <= -8 < b[0] and abs(a[1]-29) < .05 and abs(b[1]-29) < .05]
        check(len(crossing) == 1 and any(abs(p[0]+7.5) < .05 and abs(p[1]-31) < .05 for p in points),
              "gate and aisle not traversed")
        route = dict(crossing_tick=path[crossing[0]+1]["tick"], path_length_m=sum(distances),
                     max_step_m=max(distances), steps=len(distances))
        check(o["returned"] and o["rewards"] == 1 and o["stage"] == "completed", "quest")
    return dict(ticks=len(rows), digest=rows[-1]["digest"], stages=stages, events=events,
                wind_samples=len(winds), max_guide_errors=maxima, timing_us=stats, route=route)


def read_capture(result, path, backend, view):
    renderer = result["renderer"]
    capture = renderer["capture"]
    check(renderer["backend"] == backend and renderer["dock_view"] == view, "view or backend")
    check(capture["sha256"] == digest(path), "changed capture")
    raw = path.read_bytes()
    w, h = capture["width"], capture["height"]
    check(raw[:2] == b"BM" and struct.unpack_from("<iiHH", raw, 18) == (w, -h, 1, 32)
          and len(raw) == 54+w*h*4, "capture format")
    return raw, w, h


def compare_pixels(off, on, w, h):
    # Compare only changed pixels in a same-tick pair. Do not count HUD, sky or sea by color alone.
    counts = dict(changed=0, flag=0, hair=0)
    for y in range(h//8, h*7//8):
        for x in range(w):
            i = 54+4*(y*w+x)
            if on[i:i+3] == off[i:i+3]:
                continue
            counts["changed"] += 1
            b, g, r = on[i:i+3]
            if g > r+35 and b > r+25 and g > b+5:
                counts["flag"] += 1
            if b > r+6 and r > g+6:
                counts["hair"] += 1
    return counts


def inset_check(side, split, w, h):
    # Both views receive the same HUD after compositing. Ignore its top bar,
    # bottom strip, crosshair and interaction prompt in the full-size source.
    check(w % 4 == h % 4 == 0, "inset grid")
    iw, ih = w//4, h//4
    left, top = w-iw-w//80, h*14//100
    counts = dict(checked=0, mismatch=0)
    # SDL uses three status rows on the top left, with the last row at y=96.
    top_clear = ih//6 if os.name == "nt" else (128+3)//4
    for y in range(top_clear, ih*5//6):
        for x in range(3, iw-3):
            if iw//3 < x < 2*iw//3 and y >= ih*2//5:
                continue
            if os.name != "nt" and iw//4 < x < 3*iw//4 and 370 <= 4*y <= 415:
                continue
            i = 54+4*((4*y)*w+4*x)
            j = 54+4*((y+top)*w+left+x)
            counts["checked"] += 1
            for c in range(3):
                total = sum(side[i+c+4*(dy*w+dx)] for dy in range(4) for dx in range(4))
                if (total+8)//16 != split[j+c]:
                    counts["mismatch"] += 1
                    break
    return counts


def check_film(folder, renderer, through, full_record):
    film = sorted(folder.glob("*.bmp"), key=lambda f: int(f.stem))
    ticks = [int(f.stem) for f in film]
    check(len(film) == renderer["dock_recorded"] > 1, "missing recording")
    check(renderer.get("dock_record_through", 600) == through, "recording end differs")
    check(len(set(ticks)) == len(ticks) and 0 < ticks[0] <= ticks[-1] <= through, "frame range")
    buckets = [t//4 for t in ticks]
    # A final endpoint is always captured, including within an already sampled bucket.
    ordinary = buckets[:-1] if ticks[-1] == through else buckets
    check(len(ordinary) == len(set(ordinary)) and len(ticks) <= through//4+2, "recording cap")
    if full_record:
        check(ticks[0] < 4 and ticks[-1] == through, "missing opening or closing recording")
    c = renderer["capture"]
    size = 54 + c["width"]*c["height"]*4
    for f in film:
        with f.open("rb") as stream:
            header = stream.read(54)
        check(f.stat().st_size == size and header[:2] == b"BM" and
              struct.unpack_from("<iiHH", header, 18) == (c["width"], -c["height"], 1, 32), f.name)
    return dict(first_tick=ticks[0], last_tick=ticks[-1], through=through,
                missing_buckets=sorted(set(range(through//4+1)) - set(buckets)),
                bytes=size*len(ticks), count=len(ticks), first_sha256=digest(film[0]),
                last_sha256=digest(film[-1]))


def run(test, backend, short, full_record):
    out, report = test.out, test.report
    caps = test.call("schema", "--capabilities")
    check(caps["dock"]["compiled"] and set(caps["dock"]["--dock-view"]) == {"player", "side", "split"},
          "dock schema")
    if full_record:
        check("--dock-record-through" in caps["flags"], "recording duration unsupported")
    trace = out/"original.jsonl"
    limit = ("--ticks", 120) if short else ()
    base = test.start("base", "--headless", "--dock", "--dock-measure", "--trace", trace, *limit)
    failed = out/"rejected.save"
    try:
        check(base[0].poll() is None, "base finished before the negative test")
        refused = test.call("rejected", "--headless", "--dock", "--dock-slots", 3, "--save", failed,
                            expected=2, error="RESOURCE_EXHAUSTED")
        check(not failed.exists(), "rejected player wrote a save")
        report["rejected"] = refused["error"]
    finally:
        original = test.finish(base, 1 if short else 0)
    header, rows = read_trace(trace)
    check(original["renderer"]["backend"] == "none" and original["renderer"]["frames"] == 0,
          "headless renderer")
    check(original["digest"] == rows[-1]["digest"] and original["tick"] == len(rows), "base trace")
    report["baseline"] = analyse(rows, short)
    report["trace_sha256"] = digest(trace)
    test.save()

    other = out/"decorations-off.jsonl"
    off = test.call("decorations-off", "--headless", "--dock", "--dock-visuals", "off", "--particles", 0,
                    "--trace", other, *limit, expected=1 if short else 0)
    check(off["instance_id"] != original["instance_id"] and off["digest"] == original["digest"],
          "independent run")
    _, off_rows = read_trace(other)
    compare(rows, off_rows, "decorations off", 0)
    for row in off_rows:
        d = row["observation"]["dock"]
        check(d["dust"]["live"] == 0 and not ({"flag", "hair"} & d.keys()), "decorations still active")
    report["off"] = dict(digest=off["digest"], steps=len(off_rows), trace_sha256=digest(other),
                         dust=off["dock"]["dust"])
    del off_rows

    if not short:
        mark = report["baseline"]["stages"][1]["tick"] + 1
        checkpoint = out/"after-break.save"
        cut = test.call("after-break", "--headless", "--dock", "--ticks", mark, "--save", checkpoint,
                        expected=1)
        check(cut["tick"] == mark and cut["digest"] == rows[mark-1]["digest"]
              and cut["dock"]["stage"] == 1, "fracture checkpoint")
        pin = digest(checkpoint)
        suffix = out/"resume.jsonl"
        resumed = test.call("resume", "--load", checkpoint, "--headless", "--dock-audit", "--trace", suffix)
        check(resumed["loaded"] and resumed["dock"]["audit"] is True
              and digest(checkpoint) == pin and resumed["digest"] == original["digest"],
              "save restore")
        compare(rows, read_trace(suffix)[1], "resumed", mark)
        report["restore"] = dict(tick=mark, save_sha256=pin, digest=resumed["digest"], audit=True,
                                 steps=len(rows)-mark, trace_sha256=digest(suffix))
        test.save()

    report["samples"] = {}
    flag = None
    for tick in (30, 45, 75):
        sample = test.call("sample-"+str(tick), "--headless", "--dock", "--ticks", tick, expected=1)
        check(sample["digest"] == rows[tick-1]["digest"], "sample authority")
        report["samples"][str(tick)] = detailed(sample["dock"], tick)
        vertices = sample["dock"]["flag"]["vertices"]
        if flag is not None:
            check(vertices != flag, "stationary flag")
        flag = vertices

    # Compare the same opening tick with decorations disabled and enabled.
    frames = {}
    for setting in ("off", "on"):
        name = "side-" + setting
        bmp = out/(name+".bmp")
        sample = test.call(name, "--dock", "--dock-visuals", setting, "--dock-view", "side",
                           "--backend", backend, "--frames", 1, "--capture", bmp)
        check(sample["tick"] == 1 and sample["renderer"]["capture"]["tick"] == 1, "initial capture")
        check(sample["observation"]["weather"] == "rain", "expected rain")
        raw, w, h = read_capture(sample, bmp, backend, "side")
        frames[setting] = raw
        check(sample["digest"] == report.setdefault("opening_digest", sample["digest"]), "camera changed state")
    pixels = compare_pixels(frames["off"], frames["on"], w, h)
    report["opening_changed_pixels"] = pixels
    same = test.call("split-first", "--dock", "--dock-view", "split", "--backend", backend,
                     "--frames", 1, "--capture", out/"split-first.bmp")
    check(same["digest"] == report["opening_digest"] and same["tick"] == 1, "split camera state")
    raw, _, _ = read_capture(same, out/"split-first.bmp", backend, "split")
    inset = inset_check(frames["on"], raw, w, h)
    report["inset"] = inset
    test.save()
    check(pixels["flag"] > 20 and pixels["hair"] > 20, f"missing flag or hair {pixels}")
    check(inset["checked"] > 0 and inset["mismatch"] == 0, f"side view mismatch {inset}")

    recording = ("--dock-record", out/"film") if os.name == "nt" and not short else ()
    if full_record:
        recording += ("--dock-record-through", len(rows))
    split_image = out/"split.bmp"
    split = test.call("split", "--backend", backend, "--replay", trace, "--dock-view", "split",
                      "--particles", 0, "--capture", split_image, "--capture-tick", 30, *recording)
    read_capture(split, split_image, backend, "split")
    r = split["renderer"]
    check(split["replayed"] and split["tick"] == len(rows) and split["digest"] == original["digest"],
          "split replay mismatch")
    check(r["secondary_frames"] == r["frames"] > 0 and 30 <= r["capture"]["tick"] <= 120,
          "split frame or capture timing")
    check(split["dock"]["dust"]["live"] == 0, "zero particle budget")
    if not short:
        check(split["dock"]["dust"]["culled_total"] > 0, "no reported culling")
    report["split"] = dict(digest=split["digest"], steps=split["tick"], frames=r["frames"],
                           secondary_frames=r["secondary_frames"], capture=r["capture"],
                           dust=split["dock"]["dust"], backend=r["backend"])
    if recording:
        report["film"] = check_film(out/"film", r, len(rows) if full_record else 600, full_record)
        report["recorded_frames"] = report["film"]["count"]
    check(digest(test.exe) == report["sha256"] and digest(trace) == report["trace_sha256"], "changed inputs")
    report["passed"] = True
    test.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--backend", choices=("d3d12", "vulkan", "software"), default="d3d12")
    parser.add_argument("--short", action="store_true", help="只測雨天開場的 120 步，不計為完整驗收")
    parser.add_argument("--full-record", action="store_true",
                        help="Windows 使用基準任務步數錄至返港，保留整段 BMP，約需 3 GB")
    args = parser.parse_args()
    if args.full_record and (args.short or os.name != "nt"):
        parser.error("--full-record requires a full Windows run")
    test = Run(args.exe, args.out, args.short)
    try:
        run(test, args.backend, args.short, args.full_record)
    except Exception as error:
        test.report["failure"] = str(error)
        test.save()
        raise
