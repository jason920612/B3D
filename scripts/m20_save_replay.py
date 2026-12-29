"""使用預設路線或舊版移門存檔驗證兩端自主通關及 Windows ↔ WSL 雙向原生重播。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)


def native(binary, folder, replay):
    source, target = ("linux", "windows") if os.name == "nt" else ("windows", "linux")
    name = f"{source}-to-{target}" if replay else target
    entry = folder / (source + ".jsonl" if replay else "v1.json")
    builtin = not (folder / "v1.json").exists()
    with tempfile.TemporaryDirectory(prefix="m20-") as temp:
        # Linux saves require private filesystem permissions. Use native storage on both ends.
        tmp = Path(temp)
        player = tmp / ("b3d-player.exe" if os.name == "nt" else "b3d-player")
        shutil.copyfile(binary, player)
        player.chmod(0o755)
        if replay or not builtin:
            shutil.copyfile(entry, tmp / entry.name)
        trace = tmp / (name + ".jsonl")
        args = ["--headless"]
        if replay:
            args += ["--replay", entry.name]
        else:
            if not builtin:
                args += ["--load", entry.name]
            args += ["--trace", trace.name, "--save", "v2.json"]
        proc = subprocess.run([player, *args], cwd=tmp, capture_output=True, timeout=240)
        record = dict(executable=str(binary), binary_sha256=sha(player), args=args,
                      input_sha256=sha(tmp / entry.name) if replay or not builtin else None, code=proc.returncode,
                      stderr=proc.stderr.decode("utf-8", "replace"))
        try:
            record["result"] = json.loads(proc.stdout)
        except ValueError:
            record["stdout"] = proc.stdout.decode("utf-8", "replace")
        if trace.is_file():
            shutil.copyfile(trace, folder / trace.name)
            record["trace_sha256"] = sha(trace)
        if (tmp / "v2.json").is_file():
            shutil.copyfile(tmp / "v2.json", folder / (name + "-v2.json"))
        write(folder / (name + ".json"), record)


def compare(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    records = {key: read(key) for key in ("windows", "linux", "windows-to-linux", "linux-to-windows")}
    issues = []
    builtin = not (folder / "v1.json").exists()
    initial_hash = None if builtin else sha(folder / "v1.json")
    first_tick, last_tick = (0, 5207) if builtin else (300, 5205)
    for key, row in records.items():
        source, target = key.split("-to-") if "-to-" in key else (key, key)
        replay = source != target
        result = row.get("result", {})
        expected_input = records[source]["trace_sha256"] if replay else initial_hash
        if row["binary_sha256"] != records[target]["binary_sha256"] or row["input_sha256"] != expected_input:
            issues.append(dict(run=key, error="input or executable changed"))
        if row["code"] or result.get("replayed") != replay:
            issues.append(dict(run=key, error=result.get("error", row.get("stderr"))))
            continue
        if (result["tick"] != last_tick or result["observation"]["rewards"] != 1 or
                result["digest"] != records[source]["result"]["digest"] or
                (not replay and result["policy"]["status"] != "completed")):
            issues.append(dict(run=key, error="unexpected result"))

    differences = {}
    count = 0
    with (folder / "windows.jsonl").open("rb") as win, (folder / "linux.jsonl").open("rb") as linux:
        for a, b in zip(win, linux, strict=True):
            x, y = json.loads(a), json.loads(b)
            if not count:
                for initial in (x["initial"], y["initial"]):
                    initial.pop("instance_id")
                if x != y:
                    issues.append(dict(error="different initial state"))
            else:
                for field in ("tick", "actions", "events", "digest"):
                    if x[field] != y[field] and field not in differences:
                        differences[field] = dict(tick=x["tick"], windows=x[field], linux=y[field],
                            speed_mps=[item["observation"]["speed_mps"] for item in (x, y)])
            count += 1
    if differences or count - 1 != last_tick - first_tick:
        issues.append(dict(error="autonomous traces differ or have incorrect length"))
    a, b = [read(os_name + "-v2")["sections"] for os_name in ("windows", "linux")]
    fields = [group + "." + key for group in a for key in sorted(set(a[group]) | set(b[group]))
              if key != "instance_id" and (key not in a[group] or key not in b[group] or a[group][key] != b[group][key])]
    if fields:
        issues.append(dict(error="different final save", fields=fields))
    return dict(passed=not issues, issues=issues, ticks=count - 1, first_differences=differences,
                v1_sha256=initial_hash, route="builtin" if builtin else "moved-door",
                results={key: dict(binary_sha256=row["binary_sha256"], code=row["code"],
                                   digest=row.get("result", {}).get("digest")) for key, row in records.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", required=True, type=Path)
    parser.add_argument("--linux", required=True, help="本機檔案路徑或 WSL 內的絕對路徑")
    parser.add_argument("--distro", default="Ubuntu")
    route = parser.add_mutually_exclusive_group()
    route.add_argument("--save", type=Path, default=Path(".runtime/m20/save/compare/v1"))
    route.add_argument("--builtin", action="store_true", help="從第 0 步使用預設塔門。")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("從 Windows 啟動，指定 WSL Linux 發行版。")
    if not args.builtin:
        initial = json.loads(args.save.read_bytes())
        state = initial["session"]
        if (initial["format"] != "island.save.1" or state["tick"] != 300 or state["stage"] != "equipped" or
                state["door_bindings"]["tower_door"]["center_m"][0] != 606):
            parser.error("需要第一版第 300 步的移門存檔。")
    folder = args.output.resolve()
    folder.mkdir(parents=True)
    if not args.builtin:
        shutil.copyfile(args.save, folder / "v1.json")
    wsl = ["wsl", "-d", args.distro, "--exec"]

    def linux_path(path):
        return subprocess.check_output([*wsl, "wslpath", "-a", "-u", str(path.resolve())]).decode().strip()

    binary = args.linux if args.linux.startswith("/") else linux_path(Path(args.linux))
    worker = [*wsl, "python3", linux_path(Path(__file__)), "--worker", binary, linux_path(folder)]
    for replay in (False, True):
        native(args.windows.resolve(), folder, replay)
        subprocess.run([*worker, str(int(replay))], check=True, timeout=260)
    report = compare(folder)
    write(folder / "report.json", report)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        native(Path(sys.argv[2]), Path(sys.argv[3]), bool(int(sys.argv[4])))
    else:
        sys.exit(main())
