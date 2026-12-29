"""Run the pinned Linux preview in minimal bubblewrap roots. Python runs outside."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]
APP = "/離線 測試"
PAIR = ["island", "control"]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def packages(work, preview):
    source = ROOT / "dist" / ("B3D-M20-preview-" + preview["release_id"][:8])
    index = source / "index.json"
    check(sha(index) == preview["evidence_sha256"]["packages/index.json"], "index")
    data = json.loads(index.read_bytes())
    check(data["release_id"] == preview["release_id"], "release")
    for product in ("player", "server"):
        archive = source / f"b3d-{product}-linux-x64.tar.gz"
        record = next(p for p in data["packages"] if p["filename"] == archive.name)
        check(sha(archive) == record["artifact_id"] == preview["artifacts"][archive.name], product)
        with tarfile.open(archive) as package:
            check(all(f.isreg() or f.isdir() for f in package), "unexpected archive member")
            package.extractall(work / product, filter="data")
    return data["compatibility"]["network"]


def sandbox(work, product, report):
    state = work / (product + "-state")
    state.mkdir(mode=0o700)
    mounts = {APP: work / product}
    binaries = [work / product / ("b3d-" + product)]
    if product == "server":
        # Keep one PID and network namespace alive across the requests.
        mounts["/bin/dash"] = Path("/bin/dash")
        mounts["/b3d-client"] = work / "player/b3d-client"
        binaries.extend([mounts["/bin/dash"], mounts["/b3d-client"]])
    deps = set()
    for binary in binaries:
        links = subprocess.check_output(["/usr/bin/ldd", binary], text=True,
                                        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        check("not found" not in links, links)
        deps.update(re.findall(r"(/[^\s]+) \(0x", links))
    check(deps and all(p.startswith(("/lib/", "/lib64/", "/usr/lib/")) for p in deps), deps)
    if product == "server":
        check(not any(re.search(r"/lib(X11|wayland|SDL|asound|pulse|vulkan|GL)", p)
                      for p in deps), "display or audio library in server")
    args = ["/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-user",
            "--uid", str(os.getuid()), "--gid", str(os.getgid()), "--unshare-pid",
            "--unshare-ipc", "--unshare-net", "--unshare-uts", "--cap-drop", "ALL",
            "--clearenv", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
            "--bind", str(state), "/state", "--chdir", "/state"]
    for dest, path in mounts.items():
        args.extend(["--ro-bind", str(path), dest])
    for lib in sorted(deps):
        args.extend(["--ro-bind", lib, lib])
    report[product] = {
        "libraries": {lib: sha(Path(lib)) for lib in sorted(deps)},
        "binaries": {p.name: sha(p) for p in binaries},
        "sandbox": [s.replace(str(work), "$TEMP") for s in args],
    }
    return args + ["--"], state


def player(work, preview, report):
    args, state = sandbox(work, "player", report)
    calls = report["player"]["commands"] = []

    def play(expected, *options):
        cmd = [APP + "/b3d-player", "--headless", *options]
        proc = subprocess.run(args + cmd, capture_output=True, timeout=180)
        check(proc.returncode == expected, (cmd, proc.returncode, proc.stderr, proc.stdout[:400]))
        result = json.loads(proc.stdout)
        calls.append({"command": cmd, "code": proc.returncode, "tick": result["tick"],
                      "digest": result["digest"], "status": result["policy"]["status"]})
        check(result["renderer"]["backend"] == "none", "renderer")
        return result

    reference = play(0, "--ticks", "36000")
    partial = play(1, "--ticks", "300", "--save", "progress.save")
    check(partial["saved"] and partial["policy"]["reason"] == "tick_budget"
          and partial["tick"] == 300, "save")
    save = state / "progress.save"
    before = sha(save)
    restored = play(0, "--load", "progress.save", "--ticks", "36000")
    check(restored["loaded"] and before == sha(save), "reopen")
    for result in (reference, restored):
        observation = result["observation"]
        check(result["policy"]["status"] == "completed" and result["tick"] == 5207
              and result["digest"] == preview["mission_digest"] and observation["beacon"]
              and observation["returned"] and observation["rewards"] == 1, "mission")
    report["player"]["save_sha256"] = before


def server(work, handshake, report):
    args, state = sandbox(work, "server", report)
    logs = report["server"]["commands"] = []
    for generation in range(2):
        tag = f"run{generation}"
        script = [
            "umask 077",
            "for p in /dev/dri /dev/dxg /dev/snd /run /mnt /usr/bin /etc /sys; do "
            "if test -e \"$p\"; then exit 99; fi; done",
            "while read -r field value; do case $field in Uid:|CapEff:) "
            "echo $field $value;; esac; done < /proc/self/status",
        ]
        requests = []

        def rpc(label, verb, targets, params, expected=0):
            request = dict(protocol="1.0", request_id=tag + label, operation="game.net." + verb,
                           parameters=params, targets=targets)
            exe = "/b3d-client" if verb == "join" else APP + "/b3d-server"
            name = tag + label
            (state / (name + ".in")).write_text(json.dumps(request))
            script.append(f"rc=0; '{exe}' --root authority --request <{name}.in >{name}.out || rc=$?")
            script.append(f"echo $rc >{name}.rc; test $rc = {expected}")
            requests.append((name, label, request, expected))

        rpc("start", "start", PAIR, {"profile": "island", "seed": 1})
        rpc("initial", "inspect", PAIR, {})
        if generation == 0:
            rpc("mismatch", "join", PAIR[:1], dict(caller="guest", player_id="bad", role="player",
                                                  handshake={"simulation_digest": "wrong"}), 5)
            rpc("join", "join", PAIR[:1], dict(caller="guest", player_id="guest", role="player"))
            rpc("advance", "step", PAIR[:1], {"ticks": 12})
        else:
            rpc("advance", "step", PAIR[1:], {"ticks": 3})
        rpc("inspect", "inspect", PAIR, {})
        rpc("stop", "stop", PAIR, {})
        proc = subprocess.run(args + ["/bin/dash", "-ec", "\n".join(script)],
                              capture_output=True, text=True, timeout=90)
        if proc.returncode:
            failed = [name for name, _, _, expected in requests
                      if (state / (name + ".rc")).exists()
                      and int((state / (name + ".rc")).read_text()) != expected]
            raise RuntimeError((proc.returncode, proc.stderr, failed,
                                [(state / (name + ".out")).read_text()[:400] for name in failed]))
        cred = dict(line.split(": ", 1) for line in proc.stdout.splitlines())
        check(cred["Uid"].split() == [str(os.getuid())] * 4 and int(cred["CapEff"], 16) == 0,
              "credentials")
        report["server"]["credentials"] = cred
        results = {}
        for name, label, request, expected in requests:
            response = json.loads((state / (name + ".out")).read_bytes())
            check(response["success"] == (expected == 0), label)
            results[label] = response.get("result", response.get("error"))
            logs.append({"request": request, "code": int((state / (name + ".rc")).read_text()),
                         "response_sha256": sha(state / (name + ".out"))})
        for item in results["start"]["items"]:
            check(all(item["handshake"][k] == v for k, v in handshake.items()), "contract")
        if not generation:
            check(results["mismatch"]["code"] == "REVISION_CONFLICT"
                  and results["mismatch"]["details"]["differences"]["simulation_digest"]["received"]
                  == "wrong" and results["join"]["items"][0]["ready"], "join")
        observations = {}
        # Checkpoint retains the actor, while the old connection must be gone.
        for label, ticks, actors, peers in (
                ("initial", [12 * generation, 0], [generation, 0], [0, 0]),
                ("inspect", [12, 3 * generation], [1, 0], [1 - generation, 0])):
            items = results[label]["items"]
            check([i["instance_id"] for i in items] == PAIR
                  and [i["tick"] for i in items] == ticks
                  and [i["active_players"] for i in items] == actors
                  and [i["connections"] for i in items] == peers, (tag, label))
            observations[label] = {"ticks": ticks, "active_players": actors, "connections": peers}
        check(results["stop"]["shutdown"], "shutdown")
        observations["checkpoint_sha256"] = sha(state / "authority/network/checkpoint.json")
        report["server"][tag] = observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New JSON evidence file")
    args = parser.parse_args()
    check(not args.output.exists(), "output already exists")
    check(os.getuid() == os.geteuid() != 0, "run under a regular account")
    preview = json.loads((ROOT / "docs/game/M20_PREVIEW.json").read_bytes())
    report = dict(release_id=preview["release_id"], uid=os.getuid(), kernel=platform.release(),
                  clean_host_verified=False, graphics_verified=False,
                  bwrap=subprocess.check_output(["/usr/bin/bwrap", "--version"], text=True).strip())
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        work = Path(tmp)
        handshake = packages(work, preview)
        report["handshake"] = handshake
        player(work, preview, report)
        server(work, handshake, report)
    report["passed"] = True
    with args.output.open("x", encoding="utf8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print("Passed", report["release_id"], args.output)


if __name__ == "__main__":
    main()
