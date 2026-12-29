"""從封裝與原始報告交叉驗證 Tide 的本機整合紀錄。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20, m20_archive


def check(ok, label):
    if not ok:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def summary(base, rebuilt=None):
    evidence = {}

    def read(name):
        data = (base/name).read_bytes()
        evidence[name] = sha(data)
        return json.loads(data)

    index = read("packages/index.json")
    rid = index.pop("release_id")
    check(m20.digest(index) == rid and index["external_distribution"] is False, "local candidate")
    packages = index["packages"]
    check(len(packages) == 8 and {(p["product"],p["platform"]) for p in packages} == set(m20.MATRIX),
          "eight products")
    network = index["compatibility"]["network"]
    products = {}
    for p in packages:
        m20_archive._validate_name(p["filename"])
        path = base/"packages"/p["filename"]
        manifest = m20_archive.verify(path, p)
        if len(index["targets"]) > 1:
            from m20_compare import check_world_manifest
            check_world_manifest(index, manifest, {f["path"]:f for f in manifest["files"]})
        folder = base/"離線 測試"/p["platform"]/p["product"]
        check(sha((folder/"manifest.json").read_bytes()) == p["manifest_digest"], str(folder))
        files = {f["path"]:f["sha256"] for f in manifest["files"]}
        for name, expected in files.items():
            check(sha((folder/name).read_bytes()) == expected, name)
        products[p["platform"].split("-")[0],p["product"]] = files
    delta = read("comparison.json")
    check(delta["current"] == rid and delta["previous"] != rid, "comparison")
    artifacts = {p["filename"]:p["artifact_id"] for p in packages}
    check(set(delta["packages"]) == set(artifacts), "comparison coverage")
    if rebuilt is not None:
        import m20_native_support as support
        source_digest = sha((rebuilt/"snapshot.json").read_bytes())
        baseline = support.prior_release(rebuilt, ROOT)
        report = read("rebuilt.json")
        check(report["release_id"] == rid and report["snapshot_sha256"] == source_digest, "build lock")
        check(delta["previous"] == baseline["release_id"], "prior release baseline")
        for system in support.SYSTEMS:
            check(support.verify_build(rebuilt, system) == report["platforms"][system], system+" build")
        networked = support.read(rebuilt/"profile.json").get("previous") in support.NETWORK_BASELINES
        support.verify_files(report["platforms"], products, json.loads((rebuilt/"snapshot.json").read_bytes()),
                             networked=networked)
        if support.read(rebuilt/"profile.json").get("previous") in support.PORTABLE_BASELINES:
            check(report["portable"] == dict(files=support.portable_files(rebuilt, base, products),
                                             missing_launcher="CAPABILITY_UNAVAILABLE"),
                  "portable Windows payload")
        previous = support.read(rebuilt/"profile.json").get("previous")
        if previous in support.MULTIWORLD_BASELINES:
            from m20_causeway_worlds import verify_worlds
            worlds = read("causeway-worlds.json")
            check(worlds == verify_worlds(base/"packages/index.json", rebuilt/"source"),
                  "Causeway world source mismatch")
            if previous in support.PORTABLE_WORLD_BASELINES:
                check(worlds.get("portable") is True and set(worlds["portable_sources"]) == {"gate", "lamp"},
                      "portable asset source evidence")
        if previous in support.PREFLIGHT_BASELINES:
            import m20_seawall
            gate = read("seawall.json")
            check(gate == m20_seawall.verify(rebuilt) and
                  gate["platforms"]["windows"]["compatibility"] == index["compatibility"],
                  "Seawall preflight mismatch")
    for name, row in delta["packages"].items():
        changes = [c["path"] for c in row["product_changes"]]
        check(not any(v.startswith("python/") or v == "b3d-editor" for v in changes), name)
        if rebuilt is None:
            check(not any(v.startswith("b3d-install") for v in changes), name)
        if name.startswith("b3d-sdk-") and rebuilt is None:
            check(not changes, "SDK payload")
    archive = read("archive-check/archive-report.json")
    check(archive["release_id"] == rid and len(archive["packages"]) == 8 and
          all(p["same_bytes"] and p["input"]["artifact_id"] == artifacts[p["filename"]]
              for p in archive["packages"]), "archive reconstruction")
    channels = read("channels.json")
    if (rebuilt is not None and previous in support.PORTABLE_WORLD_BASELINES) or "adjacent" in channels:
        from scripts.m20_channel_pair import check_history
        check_history(channels, dict(index, release_id=rid), previous if rebuilt is not None else None, delta)
    check([event["generation"] for event in channels["events"]] == [1,2,3] and
          all(event["targets"] == index["targets"] for event in channels["events"]) and
          channels["denied"]["error"] == "PERMISSION_DENIED" and
          channels["blocked"]["error"] == "EXECUTION_FAILED", "preview channel")
    pairs = read("evidence/headless-cross.json")
    systems = ("windows", "linux")
    check(pairs["handshake"] == network and {(r["server"], r["player"]) for r in pairs["passed"]}
          == {(a,b) for a in systems for b in systems}, "connection matrix")
    platforms = {}
    for system in systems:
        suffix = ".exe" if system == "windows" else ""
        player = products[system, "player"]
        server = products[system, "server"]["b3d-server"+suffix]
        client = player["b3d-client"+suffix]
        editor = products[system,"editor"]
        prefix = ".runtime/game/build/"
        check(editor[prefix+"b3d-island"+suffix] == player["b3d-player"+suffix], system+" embedded player")
        probe = read(f"evidence/{system}-x64/probe.json")
        calls = probe["commands"]
        check(probe["release_id"] == rid and probe["platform"] == system+"-x64" and
              all(probe[key] is True for key in ("replay_match","resume_match","example_preserved")) and
              all("error" not in call and (call["code"] == 0 or
                  (call["code"] == 1 and call.get("expected_budget_stop"))) for call in calls),
              system+" probe")
        if rebuilt is not None:
            installers = [r["stdout"] for r in calls if r["argv"][0].endswith("b3d-install"+suffix)]
            check(len(installers) == 4 and all(r == report["platforms"][system]["support"]["installer"]
                                               for r in installers), "actual packaged installers")
        caps, = [r["stdout"] for r in calls if r["argv"][0].endswith("b3d-player"+suffix)
                 and r["argv"][1:] == ["--capabilities"]]
        check(caps["sun_shadows"]["compiled"] == bool(suffix), system+" DXR")
        if rebuilt is not None:
            check(caps["dock"]["compiled"] is True and caps["dock"]["enable"] == "--dock",
                  system+" missing dock runtime")
        mission, = [r["stdout"] for r in calls if "--trace" in r["argv"]]
        check(mission["tick"] == 5207 and mission["observation"]["returned"], system+" mission")
        if rebuilt is not None and previous in support.MULTIWORLD_BASELINES:
            check(mission["digest"] == gate["platforms"][system]["mission_digest"],
                  system+" packaged coast gameplay differs from preflight")
            if previous in support.PORTABLE_WORLD_BASELINES:
                check(mission["content_world_id"] == "coast" and mission["content_source"] == "embedded"
                      and mission["world_revision"] == index["worlds"]["coast"]["world_revision"],
                      system+" packaged coast revision")
        headless = read(f"evidence/headless-{system}.json")
        check(headless["handshake"] == network and headless["mismatch"] == "REVISION_CONFLICT" and
              headless["server_sha256"] == server == pairs["artifacts"][system+"-server"]["sha256"] and
              headless["client_sha256"] == client == pairs["artifacts"][system+"-player"]["sha256"],
              system+" packaged authority")
        cities = headless["cities"]
        check([r["instance_id"] for r in cities] == ["coast-a","coast-b"] and
              all(r["moves"] == 13000 and r["seed"] == 42+i and r["tick"] == 13 and
                  r["population"] == [100,900,9000] for i,r in enumerate(cities)), system+" cities")
        sdk = read(f"sdk-{system}/report.json")
        check(sdk["passed"] and sdk["release_id"] == rid and sdk["package"] in packages and
              sdk["sdk_sha256"] == products[system,"sdk"]["b3d-sdk"+suffix] and
              [c["exit"] for c in sdk["commands"]] == [0,0,0,0,0,0,1,1,0], system+" SDK")
        trial = read(f"trial-{system}/summary.json")
        cases = trial["cases"]
        check(trial["passed"] and trial["host_sha256"] == editor[prefix+"b3d-game.exe"] and
              [(r["world"],r["seed"]) for r in cases] == [(w,s) for w in ("harbor","orchard") for s in (7,11,19)]
              and len({r["positions_sha256"] for r in cases}) == 6, system+" layouts")
        compact = []
        for row in cases:
            name = f"trial-{system}/{row['world']}-{row['seed']}.json"
            data = read(name)
            coords = data["state_fields"].index("position_m")
            positions = [r[coords] for r in data["states"]]
            check(evidence[name] == row["report_sha256"] and data["lock"]["binary"] == trial["host_sha256"]
                  and data["last"]["returned"] and data["reward_count"] == 1 and data["verdict"] == "pass"
                  and data["initial"]["world_id"] == row["world"] and data["initial"]["seed"] == row["seed"]
                  and data["initial"]["weather"] == row["weather"] and data["ticks"] == len(positions) == row["ticks"]
                  and data["initial"]["door_bindings"]["warehouse_door"]["center_m"] == row["door"]
                  and sha(json.dumps(positions).encode()) == row["positions_sha256"], name)
            compact.append({key:row[key] for key in ("world","seed","weather","door","ticks","positions_sha256")})
        platforms[system] = dict(probe_commands=len(calls), sdk_commands=len(sdk["commands"]),
                                 mission_digest=mission["digest"], server=server, client=client,
                                 sun_shadows=caps["sun_shadows"], editor_host=trial["host_sha256"], trial=compact,
                                 cities=[{key:c[key] for key in ("instance_id","moves","actor_digest","events_digest")}
                                         for c in cities])
        if rebuilt is not None:
            builds = report["platforms"][system]
            if networked:
                from m20_editor_stream import verify
                stream = read(f"evidence/editor-stream-{system}.json")
                verify(stream, editor[prefix+"b3d-game.exe"], server, network)
                platforms[system]["editor_stream"] = stream
            platforms[system].update(dock=caps["dock"], modules=builds["editor"]["modules"],
                                     installer=builds["support"]["installer_sha256"], sdk=sdk["sdk_sha256"],
                                     embedded_shaders=builds["editor"]["embedded_shaders"])
    for key in ("cities", "mission_digest", "trial"):
        check(platforms["windows"][key] == platforms["linux"][key], "cross-platform "+key)
    return dict(scope="local Windows and WSL only", external_distribution=False, release_id=rid,
                previous=delta["previous"], network=network, artifacts=artifacts, platforms=platforms,
                pairings=pairs["passed"], evidence_sha256=evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--rebuilt", type=Path, help="全套重編，指定包含快照與建置紀錄的 Breakwater 建置根")
    parser.add_argument("--write", action="store_true", help="首次產生摘要，拒絕覆寫")
    args = parser.parse_args()
    result = summary(args.candidate.resolve(), args.rebuilt)
    out = args.candidate/"integration.json"
    if args.write:
        with out.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(result, indent=2)+"\n")
    check(json.loads(out.read_bytes()) == result, "summary mismatch")
    print(result["release_id"], out, sha(out.read_bytes()))
