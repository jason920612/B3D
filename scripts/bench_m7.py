"""M07-A06 每輪獨立程序。數字僅對執行主機有效，G1 須另行核對實機。"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime" / "m7"


def stats(values):
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    n = len(ordered)
    return {"n": n, "max": ordered[-1], **{
        f"p{q}": ordered[(n*q+99)//100-1] for q in (50, 95, 99)}}


def summary(path):
    data = json.loads((path / "result.json").read_bytes())
    raw = (path / "samples.jsonl").read_bytes()
    frames = [json.loads(line) for line in raw.splitlines()]
    anchor = data["anchor_frame"]
    measured = frames[anchor+1:]
    times = [s["present_return_ns"] for s in frames[anchor:] if s["presented"]]
    intervals = [(b-a)/1e6 for a, b in zip(times, times[1:])]
    if (not intervals or min(intervals) <= 0 or
            times[0]-data["begin_ns"] < data["warmup_s"]*10**9 or
            times[-1]-times[0] < data["measure_s"]*10**9 or
            any(s["frame"] != i for i, s in enumerate(frames))):
        raise ValueError("Incomplete presentation series")
    longest = streak = 0
    for interval in intervals:
        streak = streak + 1 if interval > 16.67 else 0
        longest = max(streak, longest)
    frame = stats(intervals)
    captures = data["captures"]
    return {
        "directory": path.name, "samples_sha256": sha256(raw).hexdigest(),
        "device": data["device"], "shader_digest": data["shader_digest"],
        "asset_digest": data["asset_digest"], "first_present_ms": data["first_present_ms"],
        "frame_interval_ms": frame, "over_16_67_ms": sum(d > 16.67 for d in intervals),
        "longest_over_16_67_ms": longest, "over_33_33_ms": sum(d > 33.33 for d in intervals),
        "within_timing_limits": frame["p95"] <= 16.67 and frame["p99"] <= 33.33,
        "presented": len(intervals), "dropped": len(measured)-len(intervals),
        "warmup_dropped": sum(not s["presented"] for s in frames[:anchor]),
        "submissions": measured[-1]["submission"]-frames[anchor]["submission"],
        "peak_allocated_bytes": max(s["allocated_bytes"] for s in frames),
        "peak_working_set_bytes": data["peak_working_set_bytes"],
        "cpu_wall_ms": stats(s["cpu_wall_ns"]/1e6 for s in measured),
        "gpu_ms": stats(s["gpu_ms"] for s in measured),
        "gpu_pass_ms": {name: stats(s["gpu_pass_ms"][i] for s in measured if "gpu_pass_ms" in s)
                        for i, name in enumerate(data["gpu_pass_order"])},
        "present_wait_ms": stats(s["present_wait_ms"] for s in measured),
        "five_planes": {
            "draw_to_readable_ms": stats(s["draw_to_readable_ms"] for s in captures),
            "publish_ms": stats(s["publish_ms"] for s in captures),
            "published_per_second": len(captures)*1e9/data["capture_elapsed_ns"],
        }
    }


def environment():
    cmd = """
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    @{
      cpu=(Get-CimInstance Win32_Processor).Name
      os_build=(Get-CimInstance Win32_OperatingSystem).BuildNumber
      memory_bytes=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
      display=Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, CurrentHorizontalResolution, CurrentVerticalResolution
      disks=Get-PhysicalDisk | Select-Object FriendlyName, BusType
    } | ConvertTo-Json -Depth 4 -Compress
    """
    return json.loads(subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", cmd]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=RUNTIME / "build" / "render_bench.exe")
    parser.add_argument("--smoke", action="store_true", help="僅做一次 1+2 秒的介面檢查")
    parser.add_argument("--output", type=Path, default=RUNTIME / "verification")
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="a06-", dir=args.output)).resolve()
    print(out, flush=True)
    digest = sha256(exe.read_bytes()).hexdigest()
    report = {"case": "M07-A06", "smoke": args.smoke, "environment": environment(),
              "os_version": platform.version(), "exe_sha256": digest,
              "started_utc": datetime.now(timezone.utc).isoformat(),
              "cache": {"process": "fresh", "driver": "unknown", "os": "unknown"},
              "hardware_qualification": "requires independent G1 check", "rounds": []}
    def save():
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    save()
    failed = False
    for i in range(1 if args.smoke else 3):
        for backend in ("vulkan", "d3d12"):
            folder = out / f"{backend}-{i+1}"
            cmd = [exe, backend, folder] + (["--smoke"] if args.smoke else [])
            try:
                if sha256(exe.read_bytes()).hexdigest() != digest:
                    raise ValueError("Executable changed during measurement")
                with (out / f"{folder.name}.log").open("wb") as log:
                    subprocess.run(cmd, stdout=log, stderr=log, check=True, timeout=300)
                row = summary(folder)
                print(folder.name, row["frame_interval_ms"], flush=True)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                row = {"directory": folder.name, "error": str(exc)}
                failed = True
                print(folder.name, exc, flush=True)
            report["rounds"].append(row)
            save()
    if failed:
        raise SystemExit(1)
    if len({(s["asset_digest"], s["shader_digest"]) for s in report["rounds"]}) != 1:
        raise SystemExit("Mixed shader or asset versions")


if __name__ == "__main__":
    main()
