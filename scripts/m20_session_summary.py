"""Read-only M20-A06 summary from two local preview histories and two live authority tests."""
import argparse
import json
from pathlib import Path
from m20_session_lock import WORLDS, load, need, sha
from b3d import m20_archive


def preview(path, pin):
    index = path/"packages/index.json"
    need(sha(index) == pin, "index identity")
    data = load(index)
    proof = path/"channels.json"
    record = load(proof)
    winner, = [r for r in record["results"] if r.get("status") == "succeeded"]
    loser, = [r for r in record["results"] if "error" in r]
    a,b,c = events = record["events"]
    need(len(record["results"]) == 2 and winner == record["replay"] and winner["event"] == a
         and loser["error"] == record["stale"]["error"] == "REVISION_CONFLICT", "channel competition")
    need(data["external_distribution"] is False and all(
        event["channel"] == "preview" and event["existing_sessions"] == "unchanged"
        and event["generation"] == n and event["targets"] == data["targets"]
        for n,event in enumerate(events,1)), "generation or session policy")
    need(a["previous"] is None and a["release_id"] == b["previous"] == c["release_id"] and
         a["release_id"] != b["release_id"] == c["previous"] and a["operation"] == b["operation"] == "promote"
         and c["operation"] == "rollback" and data["release_id"] in {a["release_id"],b["release_id"]},
         "channel lineage")
    return data, dict(channels_sha256=sha(proof), release_id=data["release_id"], index_sha256=pin,
        duplicate_equal=True, loser=loser["error"], stale=record["stale"]["error"],
        events=[{k:e[k] for k in ("generation","operation","previous","release_id","existing_sessions")}
                for e in events])


def audit(report, platform, releases, summary, roots):
    raw = load(report)
    need(raw["passed"] is True and raw["platform"] == platform, "raw result")
    commands = raw["commands"]
    rows = {}
    for name, ticks in (("old",3),("new",2)):
        info = raw["groups"][name]
        release = releases[name]
        need(info["release_id"] == release["release_id"] and
             info["index_sha256"] == summary[name]["index_sha256"] and
             info["handshake"] == release["compatibility"]["network"], "release identity")
        locks = info["locks"]
        for product in ("server","player"):
            item, = [r for r in release["packages"] if (r["platform"],r["product"]) == (platform,product)]
            need(info["packages"][product] == item, "package mismatch")
            win = platform=="windows-x64"
            need(item["filename"] == f"b3d-{product}-{platform}"+(".zip" if win else ".tar.gz"), "package name")
            manifest = m20_archive.verify(roots[name]/"packages"/item["filename"],item)
            binary = ("b3d-server" if product=="server" else "b3d-client")+(".exe" if win else "")
            entry, = [e for e in manifest["files"] if e["path"]==binary]
            need(entry["sha256"]==(locks[0]["server_sha256"] if product=="server" else info["client_sha256"]),
                 "executable identity")
        need(all(r["generation"] == 1 and r["release_id"] == info["release_id"]
                 and r["pid"] == locks[0]["pid"] and r["server_sha256"] == locks[0]["server_sha256"]
                 for r in locks), "authority lock")
        need((name == "old" and len(locks)==4 and locks[1] == locks[2] == locks[3]
              and locks[1]["phase"]=="draining") or (name == "new" and len(locks)==3 and
              locks[0]==locks[1]==locks[2] and locks[0]["phase"]=="running"), "controller state")
        group = [r for r in commands if r["group"] == name]
        for r in group:
            if r["role"] == "manager" and r["command"][6] in ("start","inspect","stop"):
                state = r["response"]["result"]
                need(state["release_id"] == info["release_id"] and state["handshake"] == info["handshake"]
                     and state["generation"] == 1 and state["sha256"] == locks[0]["server_sha256"]
                     and state["last_switch"] is None, "server pointer changed")
        def requests(op, role):
            return [r for r in group if r["role"] == role and (r["request"] or {}).get("operation")==op]
        join, = requests("game.net.join", name)
        joined, = join["response"]["result"]["items"]
        need(joined["ready"] and joined["baseline_tick"] == 0 and joined["handshake"] == info["handshake"],
             "session establishment")
        other = "new" if name=="old" else "old"
        wrong, = requests("game.net.join",other)
        error = wrong["response"]["error"]
        need(error["code"]=="REVISION_CONFLICT" and "simulation_digest" in error["details"]["differences"]
             and wrong["request"]["parameters"]["handshake"] == raw["groups"][other]["handshake"],
             "cross version join")
        inputs = requests("game.input.submit",name)
        need(len(inputs)==ticks, "inputs")
        for seq,r in enumerate(inputs,1):
            p = r["request"]["parameters"]
            need(p["authority_epoch"]==joined["authority_epoch"] and p["connection_id"]==joined["connection_id"]
                 and p["input_seq"]==p["target_tick"]==seq and
                 r["response"]["result"]["items"][0]["status"]=="queued", "session lost")
        snapshots = {}
        for r in requests("game.net.inspect","manager"):
            island, control = r["response"]["result"]["items"]
            need(r["request"]["targets"]==WORLDS and control["tick"]==0 and control["connections"]==0
                 and not control["state"]["players"] and island["connections"]==1
                 and island["authority_epoch"]==joined["authority_epoch"], "world isolation")
            need(control["state"]==snapshots.setdefault("control",control["state"]) and
                 island["state"]==snapshots.setdefault(island["tick"],island["state"]), "world mutated")
        need(island["tick"]==ticks and island["state"]["key_owner"]=="alice" and
             requests("game.net.inspect",name)[-1]["response"]["result"]["items"][0]["closed_seq"]==ticks,
             "input not processed")
        if name=="old":
            need(any(e["type"]=="quest.changed" and e["result"]=="accepted" and e["tick"]==3
                     for e in island["events"]), "quest")
        stop, = [r for r in group if r["role"]=="manager" and "stop" in r["command"]]
        stopped = stop["response"]["result"]
        need(stopped["phase"]=="stopped" and not stopped["authority_locked"]
             and stopped["ticks"]=={"island":ticks,"control":0}, "shutdown")
        rows[name] = dict(server_sha256=locks[0]["server_sha256"],client_sha256=info["client_sha256"],
                          ticks=stopped["ticks"],closed_seq=ticks,generation=1)
    rejection, = [r for r in commands if "switch" in r["command"]]
    switch = rejection["response"]["error"]
    need(switch["code"]=="REVISION_CONFLICT" and switch["message"]=="Incompatible release handshake"
         and summary["new"]["index_sha256"] in rejection["command"], "switch rejection")
    sequence = [(r["group"], r["request"]["operation"] if r["request"] else r["command"][6])
                for r in commands]
    need(sequence.index(("old","switch")) < sequence.index(("new","start")) <
         max(i for i,x in enumerate(sequence) if x==("old","game.input.submit")) <
         sequence.index(("old","stop")) < max(i for i,x in enumerate(sequence) if x==("new","game.input.submit")),
         "expected overlapping sessions")
    need(any(r["group"]=="old" and r["role"]=="manager" and r["code"]==6 and
             r["response"]["error"]["code"]=="WAIT_TIMEOUT" for r in commands), "admission")
    need(any(r["group"]=="new" and r["role"]=="old" and r["request"]["operation"]=="game.net.inspect"
             and r["response"]["error"]["code"]=="REVISION_CONFLICT" for r in commands), "stale session")
    return dict(report_sha256=sha(report), controller_sha256=raw["controller_sha256"],
                commands=len(commands), switch=switch["code"], groups=rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old",type=Path)
    parser.add_argument("old_pin")
    parser.add_argument("new",type=Path)
    parser.add_argument("new_pin")
    parser.add_argument("windows",type=Path)
    parser.add_argument("linux",type=Path)
    parser.add_argument("summary",type=Path)
    args=parser.parse_args()
    releases, summary = {}, {}
    for name in ("old","new"):
        releases[name], summary[name] = preview(getattr(args,name),getattr(args,name+"_pin"))
    differences = [k for k,v in releases["old"]["compatibility"]["network"].items()
                   if releases["new"]["compatibility"]["network"][k]!=v]
    need("simulation_digest" in differences, "compatible contracts")
    roots = dict(old=args.old,new=args.new)
    hosts = {os+"-x64":audit(getattr(args,os),os+"-x64",releases,summary,roots) for os in ("windows","linux")}
    data = dict(scope="independent preview histories and isolated local sessions on Windows and WSL2",
                live_channel_write=False, different_fields=differences, previews=summary, sessions=hosts)
    with args.summary.open("x",encoding="utf8") as file:
        json.dump(data,file,indent=2)
        file.write("\n")
    print(sha(args.summary))


if __name__=="__main__":
    main()
