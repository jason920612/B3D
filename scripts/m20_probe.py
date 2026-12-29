"""Probe only unpacked candidates produced by m20_candidate.py."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--ticks",type=int,default=36000)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    base = args.candidate.resolve()
    windows = os.name == "nt"
    system = "windows-x64" if windows else "linux-x64"
    index = json.loads((base/"packages/index.json").read_bytes())
    evidence = (args.evidence or base/"evidence"/system).resolve()
    evidence.mkdir(parents=True)
    records = []
    report = dict(release_id=index["release_id"],platform=system,os=platform.platform(),
                  cpu=platform.processor(), libc=platform.libc_ver(), commands=records)

    def run(exe, *params, json_output=True, cwd=evidence):
        cmd = [str(exe),*map(str,params)]
        record = dict(argv=cmd, cwd=str(cwd))
        records.append(record)
        try:
            proc = subprocess.run(cmd,cwd=cwd,stdin=subprocess.DEVNULL,env={
                **os.environ, "PYTHONUTF8":"1", "PYTHONDONTWRITEBYTECODE":"1"},
                capture_output=True,timeout=240)
            output = proc.stdout.decode("utf-8",errors="replace")
            record.update(code=proc.returncode,stderr=proc.stderr.decode("utf-8",errors="replace"),
                          stdout=output)
            if json_output:
                record["stdout"] = json.loads(output)
        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
            record["error"] = str(exc)
        (evidence/"probe.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(cmd,record.get("code"),record.get("error",""),flush=True)

    for row in index["packages"]:
        if row["platform"] != system:
            continue
        product = row["product"]
        folder = base/"離線 測試"/system/product
        manifest = (folder/"manifest.json").read_bytes()
        assert sha256(manifest).hexdigest() == row["manifest_digest"]
        for item in json.loads(manifest)["files"]:
            assert sha256((folder/item["path"]).read_bytes()).hexdigest()==item["sha256"],item
        ext = ".exe" if windows else ""
        exe = folder/("b3d-"+product+ext)
        run(folder/("b3d-install"+ext),"capabilities")
        flag = "--" if product in ("player","server") else ""
        run(exe,flag+"capabilities")
        run(exe,flag+"schema")
        if product=="editor":
            python = folder/"python/python.exe" if windows else "python3"
            ws = evidence/"lighthouse"
            source = folder/"game/editor/sample.gltf"
            before = sha256(source.read_bytes()).hexdigest()
            def cli(*args):
                run(python,"-B","-m","b3d",*args,"--json",cwd=folder)
            cli("workspace","init","lighthouse","--path",ws)
            cli("game","asset","import","lighthouse","--path",source,"--format","gltf",
                "--workspace",ws,"--idempotency-key","sample")
            cli("game","asset","inspect","lighthouse","--workspace",ws)
            report["example_preserved"] = before==sha256(source.read_bytes()).hexdigest()
        if product=="player":
            run(folder/("b3d-client"+ext),"--capabilities")
            run(folder/("b3d-client"+ext),"--schema")
            run(exe,"--headless","--trace","session.json","--ticks",args.ticks)
            run(exe,"--headless","--replay","session.json","--ticks",args.ticks)
            trace, replay = records[-2:]
            if not trace.get("code") and not replay.get("code"):
                initial = trace.get("stdout",{})
                repeated = replay.get("stdout",{})
                report["replay_match"] = (initial.get("digest") is not None
                                          and initial["digest"] == repeated.get("digest")
                                          and repeated.get("replayed") is True)
            # Linux file locks require a private POSIX filesystem. In WSL /mnt
            # normally cannot represent these permissions. Keep the evidence copy.
            with tempfile.TemporaryDirectory(prefix="B3D 離線進度 ") as data:
                progress = Path(data)/"progress.json"
                run(exe,"--headless","--ticks","300","--save",progress)
                run(exe,"--headless","--load",progress,"--ticks",args.ticks)
                if progress.exists():
                    (evidence/"progress.json").write_bytes(progress.read_bytes())
            stopped, resumed = records[-2:]
            save = stopped.get("stdout",{})
            loaded = resumed.get("stdout",{})
            # The autonomous player's 300-step goal is deliberately unfinished.
            stopped["expected_budget_stop"] = (stopped.get("code")==1 and isinstance(save,dict)
                and save.get("saved") is True and save.get("policy",{}).get("reason")=="tick_budget"
                and save["policy"].get("steps")==300)
            report["resume_match"] = (stopped["expected_budget_stop"] and isinstance(loaded,dict)
                and loaded.get("loaded") is True and loaded.get("policy",{}).get("status")=="completed"
                and loaded.get("digest")==trace["stdout"].get("digest"))
        if not windows and product in ("server","player"):
            run("ldd",exe,json_output=False)
    (evidence/"probe.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    if not records or any(report.get(k) is False for k in ("replay_match","resume_match","example_preserved")) or any(
            (r.get("code")!=0 and not r.get("expected_budget_stop")) or r.get("error") for r in records):
        sys.exit(1)


if __name__=="__main__":
    main()
