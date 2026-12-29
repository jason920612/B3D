"""從本機可信索引挑選最多塊的封裝，透過回送 HTTP 真實斷線及續傳。"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError
from b3d.m20_transfer import fetch


@contextmanager
def serve(data, path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            target = self.headers.get("Range")
            mode = self.server.mode
            self.server.requests.append(dict(path=self.path, range=target, mode=mode))
            if self.path != path:
                self.send_error(404)
                return
            if mode == "redirect":
                self.send_response(302)
                self.send_header("Location", "/not-authorized")
                self.end_headers()
                return
            if mode == "reject-range" and target:
                self.send_error(416)
                return
            start, stop = 0, len(data)
            if target and mode not in ("full", "full-break"):
                match = re.fullmatch(r"bytes=(\d+)-(\d+)", target)
                if not match:
                    self.send_error(400)
                    return
                start, stop = int(match[1]), int(match[2])+1
                self.send_response(206)
                claimed = start + int(mode == "wrong-range")
                self.send_header("Content-Range", f"bytes {claimed}-{stop-1}/{len(data)}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(stop-start))
            self.end_headers()
            if mode == "wrong-range":
                return
            payload = data[start:stop]
            if mode == "corrupt":
                payload = bytes([payload[0]^1]) + payload[1:]
            if mode in ("break","full-break") and start <= self.server.cut < stop:
                payload = payload[:self.server.cut-start]
                self.close_connection = True
            self.wfile.write(payload)
            self.wfile.flush()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.mode = "range"
        server.cut = 0
        server.requests = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}{path}"
        finally:
            server.shutdown()
            thread.join()


def exercise(root, data, row, report):
    blocks = row["chunks"]
    assert len(blocks) >= 2 and len({p["sha256"] for p in blocks}) == len(blocks)
    name = row["filename"]
    path = f"/targets/{row['artifact_id']}.{name}"
    report["cases"] = []
    cache = root / "共用 快取"
    with serve(data, path) as (server, url):
        def attempt(label, mode="range", *, expected=None, folder=cache, output=None,
                    meta=row, budget=None):
            output = output or root / label / name
            server.mode = mode
            begin = len(server.requests)
            record = dict(label=label, mode=mode)
            report["cases"].append(record)
            try:
                result = fetch(meta, url, folder, output, max_bytes=budget)
            except B3DError as error:
                result = error.details
                record.update(error=error.code, retryable=error.retryable)
                assert expected == error.code and not output.exists(), (label,error.code,error.details)
            else:
                assert expected is None and output.read_bytes() == data
                record["verified"] = sha256(output.read_bytes()).hexdigest()
            record.update(result=result, server=server.requests[begin:])
            assert len(record["server"]) == result["requests"]
            assert not list(root.rglob(".m20-*"))
            return result

        low = attempt("capacity", budget=2*len(data)-1, expected="RESOURCE_EXHAUSTED")
        assert low["requests"] == 0 and low["required_bytes"] == 2*len(data)
        server.cut = blocks[1]["offset"] + blocks[1]["size"]//2
        failed = attempt("disconnected", "break", expected="EXECUTION_FAILED")
        assert failed["downloaded_bytes"] == server.cut and failed["downloaded_chunks"] == 1
        assert report["cases"][-1]["retryable"] and sorted(p.name for p in cache.iterdir()) == [blocks[0]["sha256"]]
        destination = root / "續傳 成品" / name
        resumed = attempt("resumed", output=destination, budget=2*len(data)-blocks[0]["size"])
        assert resumed["downloaded_bytes"] + blocks[0]["size"] == len(data)
        assert resumed["reused_chunks"] == 1 and resumed["mode"] == "range"
        assert [r["range"] for r in report["cases"][-1]["server"]] == [
            f"bytes={p['offset']}-{p['offset']+p['size']-1}" for p in blocks[1:]]
        assert attempt("published", output=destination, budget=0)["mode"] == "existing"
        assert attempt("warm", budget=len(data))["requests"] == 0
        (cache / blocks[0]["sha256"]).write_bytes(b"invalid cache")
        repaired = attempt("repair")
        assert repaired["invalid_chunks"] == repaired["requests"] == 1
        assert repaired["downloaded_bytes"] == blocks[0]["size"]
        target = "/targets/" + name
        with serve(data, target) as (plain, plain_url):
            try:
                fetch(dict(row, artifact_id="0"*64), plain_url, cache, root / "wrong-whole")
            except B3DError as error:
                assert error.code == "INTEGRITY_ERROR" and not plain.requests and not (root/"wrong-whole").exists()
                report["whole_digest_rejected"] = error.code
            else:
                raise AssertionError("wrong artifact digest accepted")
        for mode in ("wrong-range","corrupt","redirect"):
            rejected = attempt(mode, mode, folder=root / ("cache-"+mode),
                               expected="PERMISSION_DENIED" if mode=="redirect" else "INTEGRITY_ERROR")
            assert rejected["requests"] == 1
        for mode in ("full","reject-range"):
            full = attempt(mode, mode, folder=root / ("cache-"+mode))
            assert full["mode"] == "full" and full["downloaded_bytes"] == len(data)
            assert full["requests"] == (1 if mode=="full" else 2)
        assert sha256(destination.read_bytes()).hexdigest() == row["artifact_id"]
        report["passed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=Path(".runtime/m20/beacon/packages/index.json"))
    parser.add_argument("--index-sha256", default="66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Do not disable assertions")
    raw = args.index.read_bytes()
    if sha256(raw).hexdigest() != args.index_sha256.lower():
        parser.error("Unexpected index SHA-256")
    row = max(json.loads(raw)["packages"], key=lambda r:len(r["chunks"]))
    if Path(row["filename"]).name != row["filename"]:
        parser.error("Invalid file name")
    data = (args.index.parent / row["filename"]).read_bytes()
    assert len(data) == row["size"] and sha256(data).hexdigest() == row["artifact_id"]
    report = dict(platform=sys.platform, passed=False, index_sha256=args.index_sha256,
                  index=str(args.index.resolve()), row=row)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    with args.report.open("x", encoding="utf8") as out:
        try:
            with TemporaryDirectory(prefix="b3d-transfer-") as tmp:
                exercise(Path(tmp), data, row, report)
        finally:
            json.dump(report, out, ensure_ascii=False, indent=2)
    print("Passed", len(report["cases"]), "transfer cases + rejection of wrong whole-package digest", args.report)


if __name__ == "__main__":
    main()
