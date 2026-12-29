"""M20 transfer invariants. All sockets are local; no installed package is needed."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError
from b3d.m20_transfer import fetch
from scripts.m20_transfer_check import serve


def sample(parts):
    data = b"".join(parts)
    chunks = []
    offset = 0
    for block in parts:
        chunks.append(dict(size=len(block), offset=offset, sha256=sha256(block).hexdigest()))
        offset += len(block)
    return dict(size=len(data), filename="test.zip", chunks=chunks,
                artifact_id=sha256(data).hexdigest()), data


class Transfer(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cache = self.root/"快取"
        self.target = self.root/"包"/"download"
        self.row, self.data = sample([b"one", b"two", b"one", b"end"])
        self.url = "http://127.0.0.1:1/test.zip"

    def reject(self, code, *, row=None, url=None, target=None, cache=None, **options):
        with self.assertRaises(B3DError) as error:
            fetch(row if row is not None else self.row, url or self.url,
                  cache or self.cache, target or self.target, **options)
        self.assertEqual(error.exception.code,code)
        self.assertFalse(list(self.root.rglob(".m20-*")))
        return error.exception.details

    def test_layout_and_digest_validation(self):
        for field, value in (("offset",1),("size",0),("size",True),("size",4194305),
                             ("sha256","../chunk"),("sha256","bad")):
            row = deepcopy(self.row)
            row["chunks"][0][field] = value
            self.assertEqual(self.reject("INVALID_ARGUMENT",row=row)["requests"],0)
        for row in (dict(self.row, size=1), dict(self.row, chunks=[]),
                    dict(self.row, artifact_id="1"*63)):
            self.reject("INVALID_ARGUMENT", row=row)
        self.assertFalse(self.cache.exists())

    def test_endpoints_are_not_files_or_redirects(self):
        for url in ("file:///test.zip","http://example.com/test.zip","http://192.0.2.1/test.zip",
                    "http://127.0.0.1/%2e%2e/test.zip", "http://user@localhost/test.zip",
                    "https://example.com/../test.zip","http://127.0.0.1/wrong.zip",
                    "https://example.com/"+"0"*64+".test.zip"):
            self.assertEqual(self.reject("PERMISSION_DENIED",url=url)["requests"],0)
        with serve(self.data, "/test.zip") as (server, url):
            server.mode = "redirect"
            self.reject("PERMISSION_DENIED",url=url)
            self.assertEqual(len(server.requests),1)

    def test_no_overwrite_or_path_escape(self):
        self.reject("PERMISSION_DENIED",target=self.root/"folder"/".."/"escaped")
        self.reject("PERMISSION_DENIED",target=self.cache/self.row["chunks"][0]["sha256"])
        self.target.parent.mkdir()
        self.target.write_bytes(b"existing unrelated content")
        self.reject("REVISION_CONFLICT")
        self.assertEqual(self.target.read_bytes(),b"existing unrelated content")

    def test_linked_chunk_rejected(self):
        self.cache.mkdir()
        source = self.root/"outside"
        source.write_bytes(b"one")
        try:
            (self.cache/self.row["chunks"][0]["sha256"]).symlink_to(source)
        except OSError:
            self.skipTest("Symlinks not enabled for this account")
        self.reject("PERMISSION_DENIED")
        self.assertEqual(source.read_bytes(),b"one")

    def test_duplicate_chunks_and_cross_package_reuse(self):
        with serve(self.data, "/test.zip") as (server, url):
            self.reject("RESOURCE_EXHAUSTED",url=url,max_bytes=20)
            self.assertFalse(server.requests)
            result = fetch(self.row,url,self.cache,self.target,max_bytes=21)
            self.assertEqual(result["downloaded_bytes"],9)
            self.assertEqual(result["reused_bytes"],3)
            self.assertEqual(len(server.requests),3)
        row,data = sample([b"extra",b"one",b"two"])
        with serve(data, "/test.zip") as (server,url):
            output = self.root/"other"
            result = fetch(row,url,self.cache,output,max_bytes=16)
            self.assertEqual(output.read_bytes(),data)
            self.assertEqual(result["downloaded_bytes"],5)
            self.assertEqual([r["range"] for r in server.requests], ["bytes=0-4"])

    def test_full_fallback_break_and_resume(self):
        with serve(self.data, "/test.zip") as (server,url):
            server.mode = "full-break"
            server.cut = 4
            stats = self.reject("EXECUTION_FAILED",url=url)
            self.assertEqual(stats["cached_bytes_written"],3)
            self.assertFalse(self.target.exists())
            server.mode = "range"
            result = fetch(self.row,url,self.cache,self.target)
            self.assertEqual(result["downloaded_bytes"],6)
            self.assertEqual(self.target.read_bytes(),self.data)

    def test_existing_valid_destination_verified_offline(self):
        self.target.parent.mkdir()
        self.target.write_bytes(self.data)
        result = fetch(self.row,"https://example.com/test.zip",self.cache,self.target,max_bytes=0)
        self.assertEqual((result["mode"], result["requests"]),("existing",0))

    def test_concurrent_different_publication_preserved(self):
        with serve(self.data, "/test.zip") as (_,url):
            def other_publish(src,dest):
                Path(dest).write_bytes(b"another publisher")
                raise FileExistsError()
            with patch("b3d.m20_transfer.os.rename" if os.name=="nt"
                       else "b3d.m20_transfer.os.link", side_effect=other_publish):
                self.reject("REVISION_CONFLICT",url=url)
            self.assertEqual(self.target.read_bytes(),b"another publisher")


if __name__ == "__main__":
    unittest.main()
