"""M20-A06. Prove incompatible original packages cannot replace an active authority."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_stage

WINDOWS = os.name == "nt"
SYSTEM = "windows-x64" if WINDOWS else "linux-x64"
WORLDS = ["island", "control"]


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


class Authority:
    def __init__(self, base, name, index, pin, report):
        self.name = name
        self.report = report
        self.home = base / name
        self.root = self.home / "service"
        self.index = self.home / "index.json"
        self.pin = pin
        self.home.mkdir()
        shutil.copyfile(index, self.index)
        need(sha(self.index) == pin, "index pin")
        data = load(self.index)
        self.lock_contract = data["compatibility"]["network"]
        self.release = data["release_id"]
        self.session = None
        need(data["external_distribution"] is False, "local preview only")
        self.record = report["groups"][name] = dict(index_sha256=pin, release_id=self.release,
            handshake=self.lock_contract, packages={}, locks=[])
        for product in ("player","server"):
            item, = [p for p in data["packages"] if p["product"] == product and p["platform"] == SYSTEM]
            filename = f"b3d-{product}-{SYSTEM}" + (".zip" if WINDOWS else ".tar.gz")
            need(item["filename"] == filename, "archive name")
            archive = self.home / filename
            shutil.copyfile(index.parent / filename, archive)
            need(sha(archive) == item["artifact_id"], "archive digest")
            self.record["packages"][product] = item
            if product == "player":
                m20_stage.stage(self.index, pin, item, archive, self.home/"player")
        self.client = self.home / "player" / ("b3d-client.exe" if WINDOWS else "b3d-client")
        self.record["client_sha256"] = sha(self.client)
        self.source = ["--index", str(self.index), "--index-sha256", pin]
        self.expected = ["--expected-release-id", self.release, "--expected-generation", "1"]

    def call(self, *args, request=None, peer=None, error=None):
        command = ([str(peer.client), "--root", str(self.state()), "--request"] if peer else
                   [sys.executable,"-B","-m","b3d.m20_handover","--root",str(self.root),*args])
        result = subprocess.run(command, input=(json.dumps(request)+"\n").encode() if request else b"",
                                cwd=self.home if peer else ROOT, capture_output=True, timeout=90)
        reply = json.loads(result.stdout)
        self.report["commands"].append(dict(group=self.name, role=peer.name if peer else "manager",
            command=command, request=request, response=reply, code=result.returncode))
        if error:
            need(result.returncode == {"REVISION_CONFLICT":5,"WAIT_TIMEOUT":6}[error]
                 and reply["success"] is False and reply["error"]["code"] == error, reply)
            return reply["error"]
        need(result.returncode == 0 and reply["success"] is True, reply)
        return reply["result"]

    def state(self):
        return Path(load(self.root/"service.json")["current"]["data"])

    def net(self, op, targets=None, peer=None, error=None, **params):
        targets = targets or ["island"]
        req = dict(protocol="1.0", request_id="lock-"+str(len(self.report["commands"])),
                   operation=op if "." in op else "game.net."+op, parameters=params, targets=targets)
        result = self.call("request", request=req, peer=peer, error=error)
        if error:
            return result
        items = result["items"]
        need([x["instance_id"] for x in items] == targets and not any("error" in x for x in items), items)
        return items if len(items)>1 else items[0]

    def lock(self, phase):
        lock = self.call("inspect")
        need(lock["release_id"] == self.release and lock["phase"] == phase and lock["generation"] == 1
             and lock["handshake"] == self.lock_contract and lock["last_switch"] is None
             and lock["authority_locked"] and lock["index_sha256"] == self.pin, lock)
        service = self.root/"service.json"
        need(sha(Path(load(service)["current"]["executable"])) == lock["sha256"], "managed executable")
        endpoint = self.state()/"network"/"endpoint.json"
        snap = dict(phase=phase, release_id=self.release, generation=lock["generation"],
                    server_sha256=lock["sha256"], pid=load(endpoint)["pid"], service_sha256=sha(service))
        self.record["locks"].append(snap)
        return snap

    def start(self, other):
        self.call("start", *self.source, "--target","island","--target","control")
        self.lock("running")
        denied = self.net("join",peer=other,caller="wrong",player_id="wrong",role="player",
                          handshake=other.lock_contract,error="REVISION_CONFLICT")
        need("simulation_digest" in denied["details"]["differences"], denied)
        join = self.net("join",peer=self,caller="alice",player_id="alice",role="player",
                        handshake=self.lock_contract)
        need(join["ready"] and join["handshake"] == self.lock_contract and join["baseline_tick"] == 0, join)
        self.session = dict(caller="alice", connection_id=join["connection_id"],
                            authority_epoch=join["authority_epoch"])

    def advance(self, tick):
        action = {"action":"ui","value":"accept"} if tick == 3 else {"action":"interact","value":True}
        ack = self.net("game.input.submit",peer=self,**self.session,player_id="alice",
                       target_tick=tick,input_seq=tick,actions=[action])
        need(ack["status"] == "queued", ack)
        self.net("step", ticks=1)
        self.snapshot(tick)

    def snapshot(self, tick):
        view = self.net("inspect",peer=self,**self.session)
        need(view["closed_seq"] == tick, "unprocessed player action")
        active, control = self.net("inspect",WORLDS)
        need(active["tick"] == tick and active["connections"] == 1 and control["tick"] == 0
             and control["connections"] == 0 and not control["state"]["players"]
             and active["authority_epoch"] == self.session["authority_epoch"]
             and active["handshake"] == control["handshake"] == self.lock_contract, "session isolation")
        if tick:
            need(active["state"]["key_owner"] == "alice", "key ownership")
        if tick == 3:
            need(any(e["type"] == "quest.changed" and e["result"] == "accepted" and
                     e["tick"] == 3 for e in active["events"]), "post-refusal quest")
        return active["state"],control["state"]

    def stop(self):
        if (self.root/"service.json").exists():
            latest = self.call("inspect")
            if latest["phase"] in ("running","draining"):
                done = self.call("stop","--expected-release-id",latest["release_id"],
                                 "--expected-generation",str(latest["generation"]))
                need(not done["authority_locked"] and done["phase"] == "stopped"
                     and not list(self.root.rglob("endpoint.json")), "incomplete shutdown")


def exercise(args, report, base):
    old = Authority(base,"old",args.old,args.old_pin,report)
    new = Authority(base,"new",args.new,args.new_pin,report)
    differences = sorted(k for k in old.lock_contract if new.lock_contract[k] != old.lock_contract[k])
    need(old.release != new.release and "simulation_digest" in differences, "expected incompatible packages")
    report["different_fields"] = differences
    try:
        old.start(new)
        old.advance(1)
        previous = old.snapshot(1)
        old.call("drain", *old.expected)
        frozen = old.lock("draining")
        refusal = old.call("switch",*old.expected,*new.source,error="REVISION_CONFLICT")
        need(refusal["message"] == "Incompatible release handshake", refusal)
        need(old.lock("draining") == frozen and old.snapshot(1) == previous, "rejected hot switch mutated old")
        old.net("join",caller="eve",player_id="eve",role="player",error="WAIT_TIMEOUT")
        old.advance(2)
        new.start(old)
        need(new.session["authority_epoch"] != old.session["authority_epoch"], "shared authority")
        need(new.session["connection_id"] != old.session["connection_id"], "shared connection")
        need(new.record["locks"][0]["pid"] != frozen["pid"], "shared process")
        new.net("inspect",peer=old,**old.session,error="REVISION_CONFLICT")
        initial = new.snapshot(0)
        old.advance(3)
        end = old.snapshot(3)
        need(new.snapshot(0) == initial and end[1] == previous[1], "unexpected state change")
        new.advance(1)
        need(old.snapshot(3) == end and new.snapshot(1)[1] == initial[1], "peer contamination")
        need(old.lock("draining") == frozen and new.lock("running") == new.record["locks"][0],
             "authority changed")
        old.stop()
        new.advance(2)
        need(new.lock("running") == new.record["locks"][0], "old stop affected new")
        report["ticks"] = {"old":[3,0],"new":[2,0]}
    finally:
        try:
            new.stop()
        finally:
            old.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old",type=Path)
    parser.add_argument("old_pin")
    parser.add_argument("new",type=Path)
    parser.add_argument("new_pin")
    parser.add_argument("output",type=Path)
    options = parser.parse_args()
    result = dict(platform=SYSTEM, groups={}, commands=[], passed=False,
                  scope="isolated local authorities; no release pointer or public channel writes",
                  controller_sha256=sha(ROOT/"b3d/m20_handover.py"))
    options.output.parent.mkdir(parents=True,exist_ok=True)
    with options.output.open("x",encoding="utf-8") as stream:
        try:
            with tempfile.TemporaryDirectory(prefix="b3d-lock-") as folder:
                exercise(options, result, Path(folder).resolve())
            result["passed"] = True
        finally:
            json.dump(result,stream,indent=2,ensure_ascii=False)
    print(json.dumps(dict(system=SYSTEM,commands=len(result["commands"]),
                          ticks=result["ticks"],sha256=sha(options.output))))
