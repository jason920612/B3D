"""Causeway 原封包的本機回環驗收，無獨立主機資格，不讀寫實機資料庫。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse
import json
import os
import secrets
import sys

INDEX = "551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727"
FIELD = "1c463ea0457113a3403bbd8091e7aaddeef6de0d966ecff38e7b126adb6ef346"
FLEET_MANIFEST = "92868d80490b42c23463233c000967be423acf4d3b4c18a0cb08a856e26413bb"


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def check(args, tmp):
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    assert digest(args.field) == FIELD and digest(args.index) == INDEX
    assert digest(args.fleet/"manifest.json") == FLEET_MANIFEST
    with ZipFile(args.field) as bundle:
        for name in ("m20_pair_capture.py", "m19_authoring.py"):
            bundle.extract("scripts/"+name, tmp)
    sys.path[:0] = [str(tmp/"scripts"), str(args.checks.resolve())]
    import m20_pair_capture as capture
    import check_m15_player_link as link
    import check_m20_fleet_portable as fleet

    assert Path(capture.__file__).parent == tmp/"scripts"
    index = capture.unique(args.index.read_bytes())
    scope = dict(schema="b3d.field.pair.1", index_sha256=INDEX,
                 release_id=index["release_id"], handshake=index["compatibility"]["network"])
    challenge = dict(nonce=secrets.token_hex(32), scope=scope)
    bins = {}
    runs = {}
    for role in capture.ROLES:
        row, = [r for r in index["packages"] if r["product"] == role and r["platform"] == platform]
        archive = args.index.parent/row["filename"]
        files = capture.kit.archive(capture.kit.pinned(archive, row["artifact_id"]), os.name != "nt")
        name = ("b3d-server" if role == "server" else "b3d-client") + (".exe" if os.name == "nt" else "")
        scope[role] = dict(product=role, platform=platform, artifact_id=row["artifact_id"],
                           binary_sha256=sha256(files[name]).hexdigest())
        del files
        bins[role] = capture._source(args.index, challenge, role, tmp)
        (tmp/role).mkdir(mode=0o700)
        runs[role] = dict(mode="rehearsal")
    with ThreadPoolExecutor(1) as pool:
        tasks = []

        def offer(path, address):
            tasks.append(pool.submit(capture._execute, "player", bins["player"], tmp/"player", challenge,
                                     runs["player"], grant=path, endpoint=address))

        capture._execute("server", bins["server"], tmp/"server", challenge, runs["server"], offer=offer)
        tasks[0].result()
    assert runs["server"]["player_link"] == runs["player"]["player_link"]
    capture._modules(runs["server"]["modules"], platform)
    assert capture.replay(challenge, runs)
    assert b'"key":' not in capture.encode(runs)
    state = runs["server"]["trace"]["status"]["response"]["result"]["items"][0]
    island, control = runs["server"]["trace"]["inspect"]["response"]["result"]["items"]
    verdicts = runs["player"]["trace"]["inspect"]["response"]["result"]["items"][0]["verdicts"]
    pair = dict(replay=True, modules_checked=True, events_match=True, quest_accepted=True,
                rejected_handshakes=state["rejected_handshakes"], accepted_joins=state["accepted_joins"],
                ticks=[island["tick"], control["tick"]], inputs=[verdicts[str(i)]["status"] for i in range(1,4)],
                revoked=runs["server"]["trace"]["revoke"]["response"]["result"]["items"][0]["revoked"])
    for name in ("link", "fleet"):
        (tmp/name).mkdir(mode=0o700)
    access = link.exercise(tmp, tmp/"link")
    multi = fleet.verify(tmp/"fleet", argparse.Namespace(folder=args.fleet, index=args.index, index_sha256=INDEX))
    assert multi["server_sha256"] == scope["server"]["binary_sha256"] == access["server_sha256"]
    assert access["client_sha256"] == scope["player"]["binary_sha256"]
    assert multi["release_id"] == scope["release_id"]
    return dict(mode="rehearsal", independent_hosts=False, external_tunnel=False, platform=platform,
                source=scope, field_sha256=FIELD, pair_capture_sha256=digest(Path(capture.__file__)),
                fleet_manifest_sha256=FLEET_MANIFEST, pair=pair, access=access, fleet=multi, passed=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("field", type=Path)
    parser.add_argument("fleet", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--checks", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="causeway-") as scratch:
        result = check(args, Path(scratch).resolve())
    with args.output.open("x", encoding="utf8", newline="\n") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(result["platform"], result["pair"], result["fleet"]["verified_worlds"])
