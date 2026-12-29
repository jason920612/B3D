"""M10-A05　以 Blender 改港口標誌，兩局只更新一局，另一路真實程序城市繼續。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from threading import Lock
from uuid import uuid4

from check_m8_gui import ROOT, SOURCE, TestWorkspace, digest, game, m8_gui, m8_store, require, write_json


def read(path):
    return json.loads(path.read_bytes())


class Check(TestWorkspace):
    def __init__(self, out, binary, blender):
        super().__init__(out)
        self.binary = binary
        self.blender = blender
        self.requests = out / "native.jsonl"
        self.lock = Lock()
        self.originals = {}
        self.records = {}

    def author(self, stage, base=None):
        profile = self.out / (stage + "-profile")
        profile.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER_"))}
        env.update(BLENDER_USER_RESOURCES=str(profile), TEMP=str(profile), TMP=str(profile))
        command = [self.blender, "--background", "--factory-startup", "--disable-autoexec", "--threads", "2",
                   "--python-exit-code", "1", "--python", Path(__file__).with_name("m10_sign_blender.py").resolve(),
                   "--", stage, self.out]
        with (self.out / (stage + ".log")).open("xb") as log:
            subprocess.run(command, cwd=profile, stdout=log, stderr=subprocess.STDOUT, env=env,
                           check=True, timeout=300)
        path = self.out / (stage + ".blend")
        self.originals[path] = digest(path)
        packet = m8_gui.packet(self.cfg, "game.asset.import", "Harbor",
                               dict(format="blend", path=str(path), blender=str(self.blender)), base)
        req = self.out / (stage + "-import.json")
        write_json(req, packet)
        asset, = self.cli("execute", "--file", req)["items"]
        require(asset["original_digest"] == self.originals[path], asset)
        self.records[stage] = m8_store.read(self.root / "assets", "Harbor", asset["revision"])
        return self.package("island", asset)

    def package(self, world, asset):
        revision = asset["revision"]
        sources = [dict(asset_id=asset["asset_id"], revision=revision)]
        result = self.call("asset.compile", world, sources=sources, private=True)
        return dict(world=world, revision=revision, manifest=result["manifest_digest"])

    def prepare(self):
        self.cli("workspace", "init", "m10", "--path", self.ws)
        self.root, self.workspace = game._scope(self.ws, "main")
        self.originals[SOURCE] = digest(SOURCE)
        city = "city"
        plan = self.cli("world", "plan", city, "--file", SOURCE)
        self.cli("world", "build", city, "--plan-id", plan["plan_id"])
        state = self.cli("collab", "status", "--scene", "city_main")
        original = Path(state["blend"])
        self.originals[original] = digest(original)
        asset = self.call("asset.import", city, format="blend", collab_scene="city_main",
                          collab_revision=state["revision"])
        nodes = m8_store.read(self.root / "assets", city, asset["revision"])["asset"]["nodes"]
        require(nodes["city/west/homes/lot-01"]["source"]["facade"] == "blue", "city override lost")
        other = self.package(city, asset)
        print("procedural city ready", flush=True)
        old = self.author("baseline")
        write_json(self.out / "prepared.json", dict(old=old, other=other))
        return old, other

    def native(self, op, target, *, denied=None, **params):
        packet = dict(protocol="1.0", request_id=uuid4().hex, operation="game." + op,
                      workspace=self.workspace, branch="main", targets=[target], parameters=params)
        cmd = [self.binary, "--root", self.root]
        proc = subprocess.run(cmd, cwd=self.binary.parent, input=json.dumps(packet).encode() + b"\n",
                              capture_output=True, timeout=360, creationflags=subprocess.CREATE_NO_WINDOW)
        if not proc.stdout:
            raise RuntimeError((op, proc.returncode, proc.stderr.decode(errors="replace")[-1024:]))
        reply = json.loads(proc.stdout)
        with self.lock, self.requests.open("a", encoding="utf8") as log:
            log.write(json.dumps([packet, reply], ensure_ascii=False) + "\n")
        require(reply["request_id"] == packet["request_id"], reply)
        if denied:
            require(not reply["success"] and reply["error"]["code"] == denied, reply)
            return denied
        require(not proc.returncode and reply["success"], reply)
        item, = reply["result"]["items"]
        require("error" not in item, item)
        return item

    def capture(self, state, stage):
        view = {key: state[key] for key in ("world_id", "instance_id", "tick")}
        view["camera_id"] = "SignCamera"
        m = self.native("render.capture", "island", views=[view], width=384, height=256,
                        manifest_digest=state["manifest_digest"], shading="unlit", allow_degraded=False,
                        planes=["instance_id", "scene_linear", "color"])["manifest"]
        require(m["module_lock"]["manifest_digest"] == state["manifest_digest"], view)
        sign, = [item["id"] for item in m["mapping"] if item["entity_id"] == "PortSign"]
        planes = m["planes"]
        for item in planes.values():
            require(digest(self.root / item["path"]) == item["digest"], item)
        ids = (self.root / planes["instance_id"]["path"]).read_bytes()
        colors = (self.root / planes["scene_linear"]["path"]).read_bytes()
        hits = [i for i, (obj,) in enumerate(struct.iter_unpack("<I", ids)) if obj == sign]
        require(len(hits) > 500, ("missing sign pixels", len(hits)))
        rgb = read(self.out / (stage + ".json"))["color"][:3]
        error = max(abs(v - ref) for i in hits
                    for v, ref in zip(struct.unpack_from("<4e", colors, i * 8)[:3], rgb))
        require(error < .002, (error, rgb, struct.unpack_from("<4e", colors, hits[0] * 8)))
        masked = bytearray(colors)
        for i in hits:
            masked[i*8:i*8+8] = bytes(8)
        return dict(view=view, sign_pixels=len(hits), rgb=rgb, max_error=error,
                    outside_sign_sha256=sha256(masked).hexdigest(),
                    color_sha256=planes["color"]["digest"], id_sha256=planes["instance_id"]["digest"],
                    frame=m["manifest_path"], backend=m["backend"], degraded=m["degraded"])

    def edited(self, old):
        new = self.author("repaint", old["revision"])
        before, after = (self.records[key]["asset"] for key in ("baseline", "repaint"))
        require(new["revision"] != old["revision"] and old["manifest"] != new["manifest"], "stale import")
        require(self.records["repaint"]["base_revision"] == old["revision"], "broken source ancestry")
        for group in ("nodes", "meshes", "textures"):
            require(before[group] == after[group], "unrelated change to " + group)
        require(before["materials"].keys() == after["materials"].keys(), "material IDs changed")
        changed = [(name, k) for name, material in before["materials"].items()
                   for k in set(material) | set(after["materials"][name])
                   if material.get(k) != after["materials"][name].get(k)]
        require(changed == [("PortSignPaint", "base_color")], changed)
        return new

    def run(self):
        binary_sha = digest(self.binary)
        old, city = self.prepare()
        versions = dict(follow=old, pinned=old, city=city)
        active = list(versions)
        history, frames, snapshots = [], [], []
        n = self.native
        runs = {}

        def parallel(fn):
            with ThreadPoolExecutor(max_workers=len(active)) as pool:
                return dict(zip(active, pool.map(fn, active)))

        def start(key):
            source = versions[key]
            result = n("play.start", source["world"], manifest_digest=source["manifest"],
                       mode="headless", seed=42)
            require(result["tick"] == 0 and result["world_id"] == source["world"], result)
            return result["instance_id"]

        def send(key, seq, target):
            result = n("input.submit", runs[key], player_id="p1", input_seq=seq,
                       target_tick=target, actions=[dict(action="move", value=[0, 1])])
            require(result["accepted"] and result["input_seq"] == seq, result)

        def advance(before, after, stage):
            states = parallel(lambda key: n("play.step", runs[key], ticks=after-before,
                                             expected_tick=before)["observation"])
            for key, s in states.items():
                require(s["tick"] == after and s["manifest_digest"] == versions[key]["manifest"]
                        and s["instance_id"] == runs[key] and s["world_id"] == versions[key]["world"], s)
            for field in ("position_m", "yaw_rad", "stage", "beacon", "fuses", "rewards", "input_seq"):
                require(states["follow"][field] == states["pinned"][field], field)
            history.append({k: {f: s[f] for f in ("tick", "input_seq", "manifest_digest", "stage",
                                                  "position_m", "events", "rewards")} for k, s in states.items()})
            for key in ("follow", "pinned"):
                frame = self.capture(states[key], stage if key == "follow" else "baseline")
                require(not frame["degraded"], frame)
                frames.append(dict(frame, run=key))
            return states

        runs = parallel(start)
        require(len(set(runs.values())) == 3, runs)
        city_id = "city/west/homes/lot-01"

        def building(tick):
            result = n("play.entities", runs["city"], entity_ids=[city_id], expected_tick=tick)
            require(result["manifest_digest"] == city["manifest"], result)
            return result["entities"][city_id]

        blue = building(0)
        require(blue["visible"], blue)
        parallel(lambda key: n("player.bind", runs[key], player_id="p1", controller="cli", until_tick=36020))
        parallel(lambda key: send(key, 1, 1))
        initial = advance(0, 2, "baseline")
        require(all(s["stage"] == "available" for s in initial.values()), "unexpected quest state")
        for key in active:
            applied = n("player.observe", runs[key], player_id="p1", input_seq=1)["receipt"]
            require(applied["result"] == "applied", applied)
        snapshots.append(parallel(lambda key: n("play.save", runs[key])))
        print("three live sessions at tick 2, repainting", flush=True)
        edited = self.edited(old)
        n("play.update", runs["city"], target_tick=4, manifest_digest=edited["manifest"],
          denied="REVISION_CONFLICT")
        n("play.update", runs["follow"], target_tick=2, manifest_digest=edited["manifest"],
          denied="REVISION_CONFLICT")
        scheduled = n("play.update", runs["follow"], target_tick=4, manifest_digest=edited["manifest"])
        require(scheduled["pending"]["target_tick"] == 4, scheduled)
        advance(2, 3, "baseline")
        versions["follow"] = edited
        advance(3, 4, "repaint")
        snapshots.append(parallel(lambda key: n("play.save", runs[key])))
        n("play.update", runs["follow"], target_tick=5, manifest_digest=old["manifest"])
        versions["follow"] = old
        advance(4, 5, "baseline")
        require(len({f["id_sha256"] for f in frames}) == 1, "sign mask drift")
        require(len({f["outside_sign_sha256"] for f in frames}) == 1, "unrelated pixel drift")
        original, = {f["color_sha256"] for f in frames if f["run"] == "pinned"}
        require(all((f["color_sha256"] != original) ==
                    (f["run"] == "follow" and f["view"]["tick"] == 4) for f in frames), "color mismatch")
        parallel(lambda key: send(key, 2, 8))
        stopped = n("play.stop", runs["pinned"])
        require(stopped["stopped"] and not stopped["source_updated"] and stopped["tick"] == 5, stopped)
        active.remove("pinned")
        n("play.step", runs["pinned"], ticks=1, expected_tick=5, denied="REVISION_CONFLICT")
        n("player.bind", runs["follow"], player_id="p1", controller="bot",
          until_tick=36020, denied="PERMISSION_DENIED")
        handoff = parallel(lambda key: n("player.bind", runs[key], player_id="p1", controller="bot",
                                         until_tick=36020, handoff=True))
        require(all(v["effective_tick"] == 6 and v["next_input_seq"] == 3 for v in handoff.values()), handoff)
        receipts = {}
        for key, rid in runs.items():
            r = n("player.observe", rid, player_id="p1", input_seq=2)["receipt"]
            require(r["result"] == "revoked" and r["reason"] == ("stop" if key == "pinned" else "handoff"), r)
            receipts[key] = dict(reason=r["reason"], result=r["result"])
        print("tick 5, two bots continuing", flush=True)
        final = parallel(lambda key: n("play.run", runs[key], ticks=35995, trace=True, expected_tick=5))
        endings = {}
        for key, v in final.items():
            obs = v["observation"]
            require(v["policy"]["done"] and obs["returned"] and obs["rewards"] == 1 and
                    v["manifest_digest"] == versions[key]["manifest"] and 8 < v["tick"] <= 36000, v)
            endings[key] = dict(tick=v["tick"], reward=obs["rewards"], stage=obs["stage"],
                                digest=v["digest"], trace_sha256=digest(v["trace"]))
        require(blue == building(endings["city"]["tick"]), "city building changed")
        snapshots.append(parallel(lambda key: n("play.save", runs[key])))
        after = n("player.observe", runs["pinned"], player_id="p1")
        require(after["tick"] == 5 and after["stopped"] and not after["beacon"], after)
        closed = parallel(lambda key: n("play.stop", runs[key]))
        for key, result in closed.items():
            changes = [(e["tick"], e["target"]) for e in result["events"] if e["type"] == "manifest.changed"]
            require(changes == ([(4, edited["manifest"]), (5, old["manifest"])] if key == "follow" else []), changes)
            require(not result["source_updated"], result)
        for name, data in (("Harbor", edited), ("city", city)):
            require(m8_store.head(self.root / "assets", name) == data["revision"], "source head changed")
        require(all(digest(path) == h for path, h in self.originals.items()), "source overwritten")
        require(digest(self.binary) == binary_sha, "native binary changed")
        return dict(case="M10-A05", passed=True, native_sha256=binary_sha,
                    blender=read(self.out / "repaint.json")["blender"], blender_sha256=digest(self.blender),
                    sources={p.name: h for p, h in self.originals.items()}, old=old, edited=edited, city=city,
                    instances=runs, history=history, frames=frames, snapshots=snapshots,
                    rejected=dict(cross_world="REVISION_CONFLICT", old_tick="REVISION_CONFLICT",
                                  stopped="REVISION_CONFLICT", no_handoff="PERMISSION_DENIED"),
                    handoff=handoff, revoked=receipts, final=endings, stopped_tick=after["tick"],
                    requests_sha256=digest(self.requests))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / ".runtime/game/build/b3d-game.exe")
    parser.add_argument("--blender", type=Path, default=ROOT / ".runtime/blender/blender.exe")
    base = ROOT / ".runtime/m10"
    base.mkdir(exist_ok=True, parents=True)
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="sign-", dir=base))
    print(out, flush=True)
    check = Check(out, args.binary.resolve(strict=True), args.blender.resolve(strict=True))
    try:
        report = check.run()
    finally:
        write_json(out / "author.json", check.log)
    report["author_sha256"] = digest(out / "author.json")
    write_json(out / "report.json", report)
    print(report["case"], report["final"])


if __name__ == "__main__":
    main()
