"""驗證本機已解開的兩版玩家，僅在全新資料目錄寫入存檔和回放。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def validate(previous, current, work, hotkeys):
    win = os.name == "nt"
    player = "b3d-player.exe" if win else "b3d-player"
    previous, current, work = previous.resolve(), current.resolve(), work.resolve()
    old, new = previous / player, current / player
    work.mkdir(mode=0o700)
    env = dict(os.environ, LOCALAPPDATA=str(work), XDG_DATA_HOME=str(work), HOME=str(work))
    slot = work / ("B3D/Island" if win else "b3d/island") / "island.save.2/quicksave.json"
    slot.parent.mkdir(parents=True)
    packages = [read(folder / "manifest.json") for folder in (previous, current)]
    check(set(packages[0]["worlds"]) == {"coast"}, "Expected the single-world predecessor")
    worlds = packages[1]["worlds"]
    check(set(worlds) == {"coast", "lamp", "gate"} and packages[1]["entry_world_id"] == "coast",
          "Unexpected candidate world selection")
    checked = {(folder / item["path"]): item["sha256"]
               for folder, package in zip((previous, current), packages) for item in package["files"]}
    check(all(digest(path) == expected for path, expected in checked.items()), "Package input changed")

    def run(exe, *options, ticks=None, error=None):
        command = [exe, "--headless", "--json", *options]
        if ticks:
            command.extend(["--ticks", str(ticks)])
        process = subprocess.run(command, cwd=work, env=env, capture_output=True, timeout=180)
        check(process.stdout, (process.returncode, process.stderr[-200:]))
        result = json.loads(process.stdout)
        if error:
            check(process.returncode != 0 and result["error"]["code"] == error, (options, result.get("error")))
            return
        limited = ticks and process.returncode == 1 and result.get("policy", {}).get("reason") == "tick_budget"
        check(process.returncode == 0 or limited, (options, process.returncode, result.get("error")))
        return result

    result = {"platform": packages[1]["platform"], "before_player": digest(old), "player": digest(new),
              "worlds": worlds, "runs": {}}
    for case in ("previous", "coast", "lamp", "gate", "dock"):
        exe = old if case == "previous" else new
        args = ["--world", case] if case in ("lamp", "gate") else ["--dock"] if case == "dock" else []
        trace = work / (case + ".jsonl")
        report = run(exe, *args, "--trace", trace)
        ticks = 5602 if case == "dock" else 5207
        check(report["tick"] == ticks and report["policy"]["done"], (case, report["tick"]))
        obs = report["observation"]
        check(obs["returned"] and obs["beacon"] and obs["rewards"] == 1, case)
        if case == "dock":
            check(obs["weather"] == "rain", "Missing rain")
        if case == "lamp":
            light, = report["authored_lights"]
            check(light["id"] == "causeway_lantern" and light["ground_lux"] > 0, "Lamp")
        sequence = sha256()
        with trace.open("rb") as rows:
            initial = json.loads(next(rows))["initial"]
            if case != "previous":
                selected = "coast" if case == "dock" else case
                spec = dict(worlds[selected], world_id=selected)
                check(initial["package_world"] == spec and report["content_world_id"] == selected
                      and report["world_revision"] == spec["world_revision"], "Missing world identity")
            if case == "gate":
                check("tower_door" in initial["door_bindings"], "Tower door missing")
            for n, line in enumerate(rows, 1):
                row = json.loads(line)
                check(row["tick"] == n, "Unexpected tick sequence")
                sequence.update(bytes.fromhex(row["digest"]))
            check(n == ticks and row["digest"] == report["digest"], "Unexpected trace end")
        result["runs"][case] = dict(ticks=ticks, final_digest=report["digest"],
                                    ordered_tick_digests_sha256=sequence.hexdigest())
        print(case, result["runs"][case], flush=True)
    check(result["runs"]["previous"] == result["runs"]["coast"], "Coast gameplay changed")
    for case in ("previous", "coast", "lamp", "gate"):
        resumed = run(new, "--replay", work / (case + ".jsonl"))
        check(resumed["replayed"] and resumed["digest"] == result["runs"][case]["final_digest"], case)
        if case != "previous":
            check(resumed["world_revision"] == worlds[case]["world_revision"], "Replay lost package revision")
    result["full_replays"] = ["previous", "coast", "lamp", "gate"]
    progress = run(old, "--save", slot, ticks=1100)
    before = digest(slot)
    adopted = work / "continued.json"
    continued = run(new, "--load", slot, "--save", adopted, ticks=3)
    check(continued["loaded"] and continued["tick"] == progress["tick"] + 3 and digest(slot) == before,
          "Old progress not preserved")
    result["previous_save"] = dict(original_tick=progress["tick"], continued_tick=continued["tick"],
                                   source_preserved=True)
    for case in ("coast", "lamp", "gate"):
        path = work / (case + ".save")
        trace = work / (case + ".short")
        run(new, "--world", case, "--save", path, "--trace", trace, ticks=3)
        state = read(path)["sections"]["simulation"]
        check(state["package_world"] == dict(worlds[case], world_id=case), "Save lost package identity")
        resumed = run(new, "--load", path, ticks=3)
        check(resumed["loaded"] and resumed["tick"] == 6 and resumed["content_world_id"] == case
              and resumed["world_revision"] == worlds[case]["world_revision"], "Save selection")
        saved = digest(path)
        run(new, "--world", "lamp" if case != "lamp" else "gate", "--save", path,
            ticks=3, error="REVISION_CONFLICT")
        check(digest(path) == saved, "Cross-world save changed")
        lines = trace.read_bytes().splitlines()
        header = json.loads(lines[0])
        spec = header["initial"]["package_world"]
        spec["world_revision"] = "1" * 64
        modified = work / (case + ".modified")
        modified.write_bytes(b"\n".join([json.dumps(header).encode(), *lines[1:]]) + b"\n")
        if case == "coast":
            check(run(new, "--replay", modified)["world_revision"] == "1" * 64, "Coast metadata")
            spec["unexpected"] = True
            modified.write_bytes(b"\n".join([json.dumps(header).encode(), *lines[1:]]) + b"\n")
        run(new, "--replay", modified, error="REPLAY_DIVERGED")
    result["saves_and_digest_guards"] = ["coast", "lamp", "gate"]
    if hotkeys:
        check(win, "The optional window check needs Windows")
        result["hotkeys"] = quick_keys(new, env, work, slot, progress["tick"])
    check(all(digest(path) == expected for path, expected in checked.items()), "Package files changed")
    result["unchanged"] = True
    with (work / "worlds.json").open("x", encoding="utf-8", newline="\n") as out:
        json.dump(result, out, indent=2, sort_keys=True)
        out.write("\n")


def quick_keys(player, env, work, slot, minimum_tick):
    """Send F9 then F5 to our hidden player with a temporary LOCALAPPDATA."""
    import ctypes
    from ctypes import wintypes
    import time

    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    handles = []
    process = subprocess.Popen([player, "--backend", "software", "--frames", "1800"], cwd=work, env=env,
                               startupinfo=info, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid:
            value = ctypes.create_unicode_buffer(64)
            user.GetClassNameW(hwnd, value, len(value))
            if value.value == "B3DIsland":
                handles.append(hwnd)
        return True

    def wait_for(fn):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and process.poll() is None:
            if fn():
                return
            time.sleep(.05)
        raise RuntimeError("No quick-save window response")

    def title():
        text = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(handles[0], text, len(text))
        return text.value

    try:
        wait_for(lambda: user.EnumWindows(visit, 0) and handles)
        for key, notice in ((0x78, "已讀取存檔"), (0x74, "已儲存")):
            check(user.PostMessageW(handles[0], 0x100, key, 0), notice)
            wait_for(lambda: notice in title())
        after = read(slot)["sections"]["world"]["tick"]
        check(after >= minimum_tick, "F9 lost progress")
        check(user.PostMessageW(handles[0], 0x10, 0, 0), "Close player")
        output, errors = process.communicate(timeout=15)
        check(process.returncode == 0, (output[-300:], errors[-300:]))
        return {"F9": True, "F5": True, "previous_tick": minimum_tick, "new_tick": after}
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--hotkeys", action="store_true", help="Windows 隱藏視窗 F9 舊檔及 F5 另存測試")
    args = parser.parse_args()
    validate(args.previous, args.current, args.work, args.hotkeys)
