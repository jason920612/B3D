"""Cross-check local release evidence against the actual packaged files; never grants publication."""
import argparse
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import re

from m20_compare import inventory


def require(test, reason):
    if not test:
        raise ValueError(reason)


def check_lamp(base, folder, report, product, host, player):
    require(report["host"]==host and report["player"]==player and
            report["source"]==product["game/editor/street_lamp.gltf"]["sha256"], "lamp inputs")
    require(report["passed"] and report["bundled"] and not report["legacy"] and
            report["photometry_verified"] and report["source_unchanged"] and
            report["missing_blender"]=="MISSING_DEPENDENCY", "lamp edit")
    before, after = report["versions"]
    for field in ("revision","manifest","instance","position","base_color","capture_sha256"):
        require(before[field]!=after[field], "unchanged lamp "+field)
    levels = []
    for name, version, intensity in (("before",before,120), ("after",after,320)):
        obs = version["observed"]
        lamp = obs["lighting"]
        require(obs["light"]==version["light"] and obs["position_m"]==version["position"] and
                lamp["position"]==version["position"] and lamp["color"]==version["light"]["color"] and
                lamp["unit"]=="cd" and lamp["intensity"]==intensity, "lamp readback")
        lux = lamp["ground_lux"]
        require(isclose(lux, intensity/(lamp["position"][2]**2), rel_tol=1e-9), "lamp intensity")
        require(sha256((base/folder/(name+".bmp")).read_bytes()).hexdigest()==version["capture_sha256"],
                "lamp frame")
        levels.append(lux)
    return dict(backend=report["backend"], ground_lux=levels)


def check_delivery(read, os, short, rid, index_hash, digest, installer):
    for case, stage in (("index","index"), ("archive","verify-player")):
        rejection = read(f"host-negative/test-{short}-{case}/evidence/report.json")
        require(rejection["passed"] is False and rejection["stage"]==stage, "offline "+case)
    for prefix, mode in (("host-", "both"), ("host-server-", "server")):
        host = read(prefix+short+"/report.json")
        require(host["schema"]=="b3d.host.1" and host["release_id"]==rid and
                host["index_sha256"]==index_hash and host["platform"]==os+"-x64" and
                host["passed"] and host["stage"]=="done" and host["server_ticks"]==[12,0] and
                host["mode"]==mode and host["graphics"]==(mode=="both") and
                host["mission_digest"]==(digest if mode=="both" else ""), "offline "+os+" "+mode)
    cuts = {"update-copying"} | {op+"-"+stage for op in ("update","rollback","remove")
                                 for stage in ("before_switch","after_switch")}
    for suffix, injected in (("-basic",False), ("",True)):
        fault = read("fault-"+short+suffix+".json")
        package = fault["packages"][1]
        require(fault["platform"]==os+"-x64" and fault["passed"] and fault["injected"]==injected and
                fault["package"]["sha256"]==installer and package["release_id"]==rid and
                package["trusted_index_sha256"]==index_hash and fault["endpoint"]==digest,
                "installer "+os+suffix)
        crashed = [c["label"] for c in fault["commands"] if c["code"]==91]
        require(len(crashed)==len(set(crashed)) and set(crashed)==(cuts if injected else set()) and
                len(fault["save_sha256"])==2 and fault["checks"][-1]["saves"]==fault["save_sha256"],
                "recovery "+os+suffix)
    return dict(interruptions=len(cuts), physical_removal=fault["physical_removal"])


def verify_upgrade(read, os, short, installer, current, previous, endpoint):
    def check_tool(report):
        require(report["installer_source"]=="new" and report["sha256"]==installer and
                report["capabilities"]["test_build"] is False and
                report["capabilities"]["remove_recovery"] and report["passed"], "new installer")

    for product in ("player","editor"):
        check_tool(read(f"install-{product}-{short}.json"))
    upgrade = read(f"install-previous-player-{short}.json")
    check_tool(upgrade)
    require([(p["release_id"],p["trusted_index_sha256"]) for p in upgrade["index_pair"]]
            ==[previous,current], "adjacent upgrade identity")
    progress = upgrade["same_format"]
    require(upgrade["save_formats"]==["island.save.2"]*2 and
            progress["tick"]==300 and progress["stage"]=="equipped" and
            progress["new_tick"]==5207 and progress["new_stage"]=="completed" and
            all(upgrade["endpoints"][key]==endpoint for key in
                ("upgraded","rolled_back","old_reads_new","after_removal")), "adjacent progress")
    fault = read(f"fault-{short}.json")
    require(fault["physical_removal"] and
            all(fault["refused"].get(key) for key in
                ("moved-root","user-save","open-file","running","replacement","edited")),
            "removal recovery "+os)


def check_editor_features(read, os, short, editor, package, host):
    report = read("bake-"+short+".json")
    require(report["archive_sha256"]==package["artifact_id"] and report["build_id"]==package["build_id"]
            and not report["overlay"] and not report["missing_before_overlay"] and
            report["source_unchanged"] and report["missing_blender"]=="MISSING_DEPENDENCY",
            os+" packaged Blender bridge")
    require({"m11_bake.py","m11_bake_worker.py","m11_bake_graph.py","game_commands_m11_bake.py"}
            <= set(report["files"]) and
            all(editor["b3d/"+name]["sha256"]==digest for name,digest in report["files"].items()),
            "material worker identity")
    sample = report["inspected"]
    require(sample["material"]=="card" and len(sample["base_color"])==3 and
            all(isclose(x,y,abs_tol=1e-6) for x,y in zip(sample["base_color"],(.18,.5,.75))) and
            isclose(sample["roughness"],.35,abs_tol=1e-6) and report["m8_revision"] and
            report["direct_candidate"] and report["pinned_candidate"], "material readback")
    result = dict(blender=report["blender"], base_color=sample["base_color"])
    if os=="windows":
        dxr = read("dxr-report.json")
        counts = dxr["totals"]
        require(dxr["exe_sha256"]==host and dxr["status"]=="pass" and dxr["overflow_rejected"]
                and not dxr["failures"] and counts["gpu_rays"]==62 and counts["empty_scene_rays"]==8
                and counts["rays"]==70 and counts["analytic_checks"]==counts["raw_count"]==96
                and counts["missing_count"]==counts["duplicate_count"]==0, "packaged DXR")
        result["dxr"] = counts
    return result


def check_editor_streams(read, products, packages, handshake, required=False):
    """Network-capable editors must ship and exercise their matching dedicated server."""
    systems = ("windows", "linux")
    prefix = ".runtime/game/build/"
    names = {"windows": "b3d-server.exe", "linux": "b3d-server"}
    editors = {os: products[packages[os, "editor"]["filename"]] for os in systems}
    present = {os: {name for name in names.values() if prefix + name in files}
               for os, files in editors.items()}
    if not required and not any(present.values()):
        return
    from m20_editor_stream import verify
    require(set(handshake) == {"network_version", "schema_digest", "action_digest",
                               "simulation_digest", "physics_profile", "tick_rate"},
            "network handshake fields")
    for os in systems:
        executable = names[os]
        require(present[os] == {executable}, os + " editor server missing or wrong platform")
        host = editors[os][prefix + "b3d-game.exe"]["sha256"]
        dedicated = products[packages[os, "server"]["filename"]][executable]["sha256"]
        require(editors[os][prefix + executable]["sha256"] == dedicated, os + " editor server mismatch")
        stream = read(f"evidence/editor-stream-{os}.json")
        verify(stream, host, dedicated, handshake)
        for row in stream["subscriptions"].values():
            require(re.fullmatch("[0-9a-f]{64}", row["applied_digest"]), os + " stream digest")


def build(base, editor_win, delivery=False, previous_index=None, authoring=False,
          require_editor_streams=False):
    evidence = {}
    def read(name):
        raw = (base/name).read_bytes()
        evidence[name] = sha256(raw).hexdigest()
        return json.loads(raw)

    rid, products = inventory(base/"packages/index.json", qa_worlds=True)
    index = read("packages/index.json")
    if previous_index:
        require(delivery, "adjacent upgrade needs delivery evidence")
        raw = previous_index.read_bytes()
        prior_index = json.loads(raw)
        previous = (prior_index["release_id"], sha256(raw).hexdigest())
        require(previous[0]!=rid, "same release")
    require(not index["external_distribution"], "local preview expected")
    systems = {"windows":"win", "linux":"linux"}
    packages = {(r["platform"].removesuffix("-x64"), r["product"]): r for r in index["packages"]}
    require(len(products)==len(packages)==8, "expected exactly eight packages")
    def binary(os, product, stem):
        name = stem + (".exe" if os=="windows" else "")
        return products[packages[os,product]["filename"]][name]["sha256"]

    repack = read("archive-check/archive-report.json")
    require(repack["release_id"]==rid and len(repack["packages"])==8, "repack identity")
    require({x["filename"] for x in repack["packages"]}==set(products), "repack coverage")
    for row in repack["packages"]:
        require(row["same_bytes"] and not row["differences"], row["filename"])
        for issue in ("missing_license", "modified_member"):
            fault = row["faults"][issue]
            require(fault["inner"] and fault["outer"], issue)

    network = read("evidence/headless-cross.json")
    require({(p["server"],p["player"]) for p in network["passed"]}==
            {(a,b) for a in systems for b in systems}, "pair coverage")
    require(network["handshake"]==index["compatibility"]["network"], "handshake")
    check_editor_streams(read, products, packages, network["handshake"], require_editor_streams)
    door = read("door-cross/report.json")
    require(door["passed"], "door replay")
    route_summary, digests, lamps = {}, set(), {}
    recovery = {}
    features = {}
    for os, short in systems.items():
        player = binary(os,"player","b3d-player")
        client = binary(os,"player","b3d-client")
        server = binary(os,"server","b3d-server")
        editor = products[packages[os,"editor"]["filename"]]
        host = editor[".runtime/game/build/b3d-game.exe"]["sha256"]
        if authoring:
            features[os] = check_editor_features(read,os,short,editor,packages[os,"editor"],host)
        trace = read(f"trace-{os}/report.json")
        require(trace["release_id"]==rid and trace["passed"] and trace["checks"] and
                all(trace["checks"].values()), os+" runtime trace")
        require(trace["player"]["sha256"]==player and trace["server"]["sha256"]==server, "trace identity")
        check = read(f"evidence/headless-{os}.json")
        if "game/editor/street_lamp.gltf" in editor:
            sdk = read(f"sdk-{os}/report.json")
            require(sdk["case"]=="M20-A03" and sdk["passed"] and sdk["release_id"]==rid and
                    sdk["package"]==packages[os,"sdk"] and
                    sdk["sdk_sha256"]==binary(os,"sdk","b3d-sdk"), "SDK identity")
            require(len(sdk["modules"])==2 and
                    [c["exit"] for c in sdk["commands"]]==[0,0,0,0,0,0,1,1,0], "SDK consumer")
            folder = "lamp-"+short
            embedded = binary(os,"editor",".runtime/game/build/b3d-island")
            require(embedded==player, "editor / player binary mismatch")
            lamps[os] = check_lamp(base, folder, read(folder+"/report.json"), editor, host, embedded)
            require([c["instance_id"] for c in check["cities"]]==["coast-a","coast-b"], "city pair")
            for i, city in enumerate(check["cities"]):
                require(city["seed"]==42+i and city["tick"]==13 and city["moves"]==13000 and
                        city["population"]==[100,900,9000] and city["updated"]==[500,1800,9000] and
                        city["quest"]=="accepted", "city progress")
        require(check["mismatch"]=="REVISION_CONFLICT" and check["quest"]=="accepted" and
                check["npc"] and check["bodies"], "authority")
        require(check["handshake"]==network["handshake"], "authority handshake")
        require(server==check["server_sha256"]==network["artifacts"][os+"-server"]["sha256"] and
                client==check["client_sha256"]==network["artifacts"][os+"-player"]["sha256"], "network identity")

        other = "linux" if os=="windows" else "windows"
        doors = door["directions"][os+"-to-"+other]
        require(len(doors)==2 and {d["x"] for d in doors}=={605,606}, "door coverage")
        for d in doors:
            require(d["passed"] and d["source_digest"]==d["replay_digest"] and d["host_sha256"]==host
                    and d["player_sha256"]==binary(other,"player","b3d-player"), "door identity")

        route = read(f"route-{short}/report.json")
        require(route["passed"] and route["executable"]==player and route["release_id"]==rid and
                route["artifact_id"]==packages[os,"player"]["artifact_id"], "route identity")
        runs = route["runs"]
        ref = runs["reference"]
        require(ref["tick"]==5207 and ref["renderer"]["backend"]=="none", "default mission")
        digests.add(ref["digest"])
        if delivery:
            recovery[os] = check_delivery(read, os, short, rid, evidence["packages/index.json"],
                                          ref["digest"], binary(os,"player","b3d-install"))
        if previous_index:
            installer = binary(os,"player","b3d-install")
            require(all(binary(os,p,"b3d-install")==installer for p in ("editor","sdk","server")),
                    "installer inconsistent across products")
            verify_upgrade(read, os, short, installer, (rid,evidence["packages/index.json"]),
                           previous,ref["digest"])
            recovery[os].update(upgraded_from=previous[0], installer_sha256=installer)
        for backend in (["vulkan","d3d12"] if os=="windows" else ["vulkan"]):
            run = runs[backend]
            gfx = run["renderer"]
            require(gfx["backend"]==backend and not gfx["fallbacks"] and gfx["frames"]>1, "renderer")
            require(gfx["capture"]["hud"] and gfx["capture"]["sha256"]==
                    sha256((base/f"route-{short}"/(backend+".bmp")).read_bytes()).hexdigest(), "frame")
            require(run["digest"]==ref["digest"]==runs[backend+"-restore"]["digest"], "resume")
            route_summary[os+"-"+backend] = dict(device=gfx["device"]["name"],
                                                 frames=gfx["frames"], tick=run["tick"])
        for product in ("player","editor"):
            name = editor_win if (os,product)==("windows","editor") else f"install-{product}-{short}.json"
            install = read(name)
            require(install["passed"] and not install["fixture"] and len(install["commands"])>=19, name)
            calls = [c["request"]["parameters"] for c in install["commands"]]
            require(any(p.get("release_id")==rid and p.get("product")==product and
                        p.get("platform")==os+"-x64" and p.get("trusted_index_sha256")==evidence["packages/index.json"]
                        for p in calls), "update identity "+name)
            if product=="player":
                migration = install["migration"]
                require(migration["source_format"]=="island.save.1" and
                        migration["destination_format"]=="island.save.2", "migration")
                for step in ("upgraded","rolled_back","after_removal"):
                    require(install["endpoints"][step]==ref["digest"], step)

    require(len(digests)==1, "default mission diverged across platforms")
    require(not lamps or set(lamps)==set(systems), "lamp missing on one platform")
    if lamps:
        for folder, route, ticks in (("builtin","builtin",5207), ("edited","moved-door",4905)):
            replay = read(f"cross-{folder}/report.json")
            require(replay["passed"] and not replay["issues"] and replay["ticks"]==ticks and
                    replay["route"]==route, "cross-platform save replay")
            results = replay["results"]
            expected = results["windows"]["digest"]
            require((expected in digests)==(folder=="builtin"), "save endpoint")
            for dest, source in (("windows","linux"), ("linux","windows")):
                for key in (dest, source+"-to-"+dest):
                    row = results[key]
                    require(row["binary_sha256"]==binary(dest,"player","b3d-player") and
                            row["code"]==0 and row["digest"]==expected, key+" "+route)
    channel = read("channels.json")
    if "adjacent" in channel or (previous_index and len(index["targets"]) > 1
                                 and prior_index["targets"] == index["targets"]):
        from scripts.m20_channel_pair import causeway_baseline, check_history
        check_history(channel, index, causeway_baseline())
        if previous_index:
            require(channel["adjacent"]["index"] == prior_index, "installer / channel predecessor")
    require([e["generation"] for e in channel["events"]]==[1,2,3] and
            rid in {e["release_id"] for e in channel["events"]} and
            all(e["channel"]=="preview" and e["targets"]==index["targets"]
                for e in channel["events"]), "generation or target group")
    require(sum(r.get("status")=="succeeded" for r in channel["results"])==1 and
            channel["replay"]["event"]==channel["events"][0] and
            channel["stale"]["error"]=="REVISION_CONFLICT" and
            channel["denied"]["error"]=="PERMISSION_DENIED" and
            channel["blocked"]["error"]=="EXECUTION_FAILED", "publication checks")
    return dict(scope="local preview evidence only", release_id=rid, external_distribution=False,
                **({"authoring":features} if features else {}),
                routes=route_summary, lamps=lamps, recovery=recovery, mission_digest=next(iter(digests)),
                limitations=["Windows and WSL share hardware", "Linux uses software Vulkan",
                             "local networking only",
                             *([] if lamps else ["SDK binaries verified by inventory only"]),
                             "no clean hosts, performance qualification, signing or public release"],
                artifacts={r["filename"]:r["artifact_id"] for r in index["packages"]},
                evidence_sha256=evidence)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--editor-win", default="install-editor-win.json")
    parser.add_argument("--delivery", action="store_true", help="require offline hosts and recovery checks")
    parser.add_argument("--previous-index", type=Path, help="verify adjacent upgrade and safe removal replay")
    parser.add_argument("--authoring", action="store_true", help="verify packaged material baking and DXR")
    parser.add_argument("--require-editor-streams", action="store_true",
                        help="require streamed views even if both editor packages omit the server")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.candidate.resolve(),args.editor_win,args.delivery,args.previous_index,args.authoring,
                   args.require_editor_streams)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n", encoding="utf8")
    print(result["release_id"], args.output)
