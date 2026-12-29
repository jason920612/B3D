"""從同份快照的正式執行檔驗收 M9–M11，於封裝前核對兩平台相容條件。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import m20_native_support as support
from m20_native_support import check, digest, read, save


def evidence_folder(root, system):
    return root/("gate-linux-native" if system == "linux" else "gate-windows")


def platform_gate(root, system, out):
    from m11_combined import Probe
    import m10_seat as seat

    out.mkdir(parents=True)
    suffix = support.suffix(system)
    editor, server = root/system, root/(system+"-server")
    host = editor/("b3d-game"+suffix)
    player = editor/("b3d-island"+suffix)
    probe = Probe(host, out)
    physics = dict(energy=probe.energy(), oblique=probe.oblique())
    cpu = probe.invoke("game.lighting.validate")
    check(cpu["success"], cpu.get("error"))
    measurements = cpu["result"]["measurements"]
    checked = ["A01", "A02", "A03", "A04", "A05_budget"]
    check(all(measurements[k]["passed"] for k in checked), "CPU calibration")
    lighting = dict(cpu=checked)
    if system == "windows":
        import check_m11_optics_gpu as optics
        import check_m11_shadow_gpu as shadow
        lighting["shaders"] = {key:digest(editor/"generated"/(key+"_dxil.h"))
                               for key in ("cluster","optics_gpu","shadow_gpu")}
        optics.run(host, out/"optics", True, None)
        try:
            shadow.run(host, out/"shadow", True)
        except shadow.ClientFailure as exc:
            raise SystemExit(str(exc)) from None
        lighting["optics"] = digest(out/"optics/optics.json")
        lighting["shadow"] = digest(out/"shadow/result.json")
    else:
        lighting["d3d12"] = {}
        for fixture in ("photometry","shadow"):
            reply = probe.invoke("game.lighting.validate", fixtures=[fixture], optics_backend="d3d12")
            check(not reply["success"] and reply["error"]["code"] == "CAPABILITY_UNAVAILABLE", fixture)
            lighting["d3d12"][fixture] = reply["error"]["code"]
    trace = out/"solo.jsonl"
    run = subprocess.run([player,"--headless","--seed","42","--trace",trace],
                         cwd=out, capture_output=True, check=True, timeout=180)
    solo = json.loads(run.stdout)
    check(solo["observation"]["returned"] and solo["observation"]["rewards"] == 1 and solo["tick"] == 5207,
          "mission or replay format drift")
    save(out/"mission.json",solo)
    args = argparse.Namespace(server=server/("b3d-server"+suffix), client=server/("b3d-client"+suffix),
                              trace=trace, reproduce_foundry=False)
    checkpoint = seat.prepare(args,out/"base")
    result = seat.suite(args,out,checkpoint)
    save(out/"seat.json", result)
    return dict(snapshot_sha256=digest(root/"snapshot.json"), host_sha256=digest(host),
                player_sha256=digest(player), mission_digest=solo["digest"],
                seat_sha256=digest(out/"seat.json"), physics=physics, lighting=lighting)


def verify_compatibility(previous, before, after):
    if previous == "estuary":
        # Inlet changes only play/save.hpp, outside the network authority fingerprint.
        check(before == after, "save-only update changed network, save or replay compatibility")
        return
    check(before["network"]["simulation_digest"] != after["network"]["simulation_digest"] and
          dict(before, network=dict(before["network"], simulation_digest=after["network"]["simulation_digest"])) == after,
          "unexpected compatibility change")


def verify(root):
    project = Path(__file__).resolve().parents[1]
    baseline = support.prior_release(root,project)
    previous = read(root/"profile.json")["previous"]
    check(previous in support.PREFLIGHT_BASELINES, "unexpected baseline")
    prior = project/".runtime/m20"/previous/"packages/index.json"
    check(digest(prior) == baseline["evidence_sha256"]["packages/index.json"], "prior index")
    before = read(prior)["compatibility"]
    systems = {}
    for system in support.SYSTEMS:
        records = support.verify_build(root,system)
        ext = support.suffix(system)
        out = evidence_folder(root,system)
        report = read(out/"report.json")
        seat = read(out/"seat.json")
        check(report["snapshot_sha256"] == digest(root/"snapshot.json") and
              report["host_sha256"] == records["editor"]["binaries"]["b3d-game"+ext] and
              report["player_sha256"] == records["editor"]["binaries"]["b3d-island"+ext],
              "editor inputs changed")
        check(report["seat_sha256"] == digest(out/"seat.json") and seat["retry_preserved"] and
              seat["seat_order_equal"] and seat["trace_sha256"] == digest(out/"solo.jsonl") and
              seat["server_sha256"] == records["server"]["binaries"]["b3d-server"+ext] and
              seat["client_sha256"] == records["server"]["binaries"]["b3d-client"+ext], "seat proof")
        check(all(digest(out/k/"commands.json") == v for k,v in seat["command_logs_sha256"].items())
              and len(seat["command_logs_sha256"]) == 8, "seat logs")
        check(digest(out/"base/network/checkpoint.json") == seat["checkpoint_sha256"] and
              seat["branches"]["normal"] == seat["branches"]["reversed"] and
              seat["branches"]["normal"]["after"]["vehicle"] == seat["branches"]["retry"]["after"]["vehicle"] and
              seat["transfer"] == "committed" and set(seat["releases"]) == {"driver_retry","leave","transfer"},
              "driving authority")
        report["driver"] = dict(seat_order_equal=seat["seat_order_equal"], retry_preserved=seat["retry_preserved"],
                                releases=sorted(seat["releases"]), transfer=seat["transfer"],
                                server=seat["server_sha256"], client=seat["client_sha256"])
        energy = report["physics"]["energy"]
        check(energy["rejected"] == "ENERGY_GAIN" and abs(energy["joules"]-7)<1e-8 and
              abs(energy["gain_j"]-1/3)<1e-8 and report["physics"]["oblique"]["angle_error_rad"] < 1e-6,
              "physics gate")
        check(report["lighting"]["cpu"] == ["A01","A02","A03","A04","A05_budget"], "lighting fixtures")
        mission = read(out/"mission.json")
        check(mission["digest"] == report["mission_digest"] and mission["tick"] == 5207 and
              mission["observation"]["returned"], "mission state")
        if system == "windows":
            check(report["lighting"]["optics"] == digest(out/"optics/optics.json") and
                  report["lighting"]["shadow"] == digest(out/"shadow/result.json"), "GPU evidence")
            for key in ("cluster","optics_gpu","shadow_gpu"):
                check(digest(root/"windows/generated"/(key+"_dxil.h")) == report["lighting"]["shaders"][key], key)
        else:
            check(report["lighting"]["d3d12"] == dict.fromkeys(["photometry","shadow"],"CAPABILITY_UNAVAILABLE"),
                  "Linux D3D12")
        net = read(root/(system+"-network.json"))
        check(net["handshake"] == read(root/(system+"-server")/"handshake.json") and
              net["mismatch"] == "REVISION_CONFLICT", "network rejection")
        save_format = (root/system/"b3d-save-format.txt").read_text(encoding="utf8").strip()
        with (out/"solo.jsonl").open(encoding="utf8") as trace:
            replay = json.loads(trace.readline())["format"]
        report["compatibility"] = dict(network=net["handshake"],save=save_format,replay=replay)
        systems[system] = report
    after = systems["windows"]["compatibility"]
    check(after == systems["linux"]["compatibility"] and
          systems["windows"]["mission_digest"] == systems["linux"]["mission_digest"], "platform drift")
    verify_compatibility(previous, before, after)
    return dict(previous=baseline["release_id"], before=before, platforms=systems)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Native checks require assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    root = args.build.resolve(strict=True)
    check(read(root/"profile.json")["previous"] in support.PREFLIGHT_BASELINES, "unexpected baseline")
    if args.verify:
        report = verify(root)
        destination = root/"seawall.json"
        if destination.exists():
            check(read(destination) == report,"preflight changed")
        else:
            save(destination,report)
    else:
        system = "windows" if os.name == "nt" else "linux"
        out = evidence_folder(root,system)
        if system == "linux":
            # DrvFS 無法保證原生鎖的私有權限，保留 ELF 在原建置根，狀態放入私有目錄。
            check(not out.exists(), "choose a fresh evidence directory")
            with tempfile.TemporaryDirectory(prefix="b3d-seawall-") as tmp:
                run = Path(tmp)/"evidence"
                try:
                    report = platform_gate(root,system,run)
                finally:
                    if run.exists():
                        shutil.copytree(run,out,ignore=shutil.ignore_patterns("*.sock"))
        else:
            report = platform_gate(root,system,out)
        destination = out/"report.json"
        save(destination,report)
    print(destination,digest(destination))
