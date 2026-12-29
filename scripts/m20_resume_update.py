"""Interrupt the second chunk of an authenticated Windows editor download, then resume."""
import argparse
from functools import partial
from hashlib import file_digest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from m20_tuf_fixture import BASE, create_fixture


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def check(ok, details):
    if not ok:
        raise ValueError(details)


def run(tool):
    index = json.loads((BASE/"beacon/packages/index.json").read_bytes())
    row, = [r for r in index["packages"] if r["platform"]=="windows-x64" and r["product"]=="editor"]
    parts = row["chunks"]
    check(len(parts)>1, "need a multi-chunk package")
    installer = BASE/"beacon/離線 測試/windows-x64/player/b3d-install.exe"
    ranges = []
    trace = []
    class Serve(SimpleHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_GET(self):
            if not self.path.endswith(row["filename"]):
                return super().do_GET()
            match = re.fullmatch(r"bytes=(\d+)-(\d+)",self.headers.get("Range",""))
            if not match:
                return self.send_error(416)
            first,last = map(int,match.groups())
            size = last-first+1
            ranges.append([first,last])
            self.send_response(206)
            self.send_header("Content-Length",str(size))
            self.send_header("Content-Range",f"bytes {first}-{last}/{row['size']}")
            self.end_headers()
            with open(self.translate_path(self.path),"rb") as f:
                f.seek(first)
                self.wfile.write(f.read(4096 if len(ranges)==2 else size))

    with TemporaryDirectory(prefix="b3d-resume-") as temp:
        home=Path(temp).resolve()
        fixture=create_fixture(parent=home)
        root=Path(fixture["root"])
        cache=home/"cache"
        target=home/"editor 安裝"
        app = [str(tool.resolve())] if tool else [sys.executable,"-m","b3d.m20_update"]
        handler=partial(Serve,directory=fixture["repositories"]["beacon"])
        with ThreadingHTTPServer(("127.0.0.1",0),handler) as http:
            t=Thread(target=http.serve_forever,daemon=True)
            t.start()
            cmd=[*app,"update","--repository",f"http://127.0.0.1:{http.server_port}",
                 "--root",str(root),"--root-sha256",sha(root),"--cache",str(cache),
                 "--product","editor","--installer",str(installer),"--installer-sha256",sha(installer),
                 "--expected-release-id","none","--release-id",index["release_id"],
                 "--idempotency-key","editor-retry","--target",str(target)]
            def invoke(*extra):
                proc=subprocess.run([*cmd,*extra],capture_output=True,timeout=400)
                check(proc.stdout,proc.stderr[-800:])
                reply=json.loads(proc.stdout)
                trace.append(reply)
                check(reply["success"]==(proc.returncode==0),reply)
                return reply
            try:
                budget=invoke("--max-bytes","0")
                check(budget["error"]["code"]=="RESOURCE_EXHAUSTED" and not ranges and not target.exists(),budget)
                failed=invoke()
                check(failed["error"]["retryable"] and len(ranges)==2 and not target.exists(),failed)
                check(sha(cache/"chunks"/parts[0]["sha256"])==parts[0]["sha256"],"first chunk")
                resumed=invoke()
                check(resumed["success"],resumed)
                result=resumed["result"]
                transfer=result["transfer"]
                check(transfer["reused_bytes"]==parts[0]["size"] and
                      transfer["downloaded_bytes"]+transfer["reused_bytes"]==row["size"],transfer)
                check(result["items"][0]["current"]==index["release_id"],"active release")
                again=invoke()
                check(again["success"] and again["result"]["items"][0]["replayed"],again)
                check(ranges==[[p["offset"],p["offset"]+p["size"]-1] for p in parts[:2]+parts[1:]],ranges)
            finally:
                http.shutdown()
                t.join()
        return dict(passed=True,release_id=index["release_id"],transfer=transfer,ranges=ranges,
                    updater_sha256=sha(tool) if tool else None,requests=trace)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updater",type=Path)
    parser.add_argument("--report",type=Path,required=True)
    args=parser.parse_args()
    if sys.platform!="win32":
        parser.error("The Windows editor is the multi-chunk package in this release.")
    result=run(args.updater)
    with args.report.open("x",encoding="utf8") as out:
        json.dump(result,out,indent=2)
    print(result["ranges"],result["transfer"]["reused_bytes"])
