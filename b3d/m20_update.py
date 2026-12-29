"""Optional B3D repository client. Existing offline installations never depend on this module."""
import argparse
from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from uuid import uuid4

from . import B3DError

PRODUCTS = ("player", "editor", "server", "sdk")
PLATFORM = "windows-x64" if sys.platform == "win32" else "linux-x64"


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def sha(value):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise argparse.ArgumentTypeError("Expected SHA-256 hex digest")
    return value.lower()


def require(ok, reason, code="INVALID_ARGUMENT"):
    if not ok:
        raise B3DError(code, reason)


def directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and path.resolve()==path and
            not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "Update cache must be a local directory", "PERMISSION_DENIED")
    if os.name=="posix":
        require(info.st_uid==os.getuid() and not info.st_mode & 0o022,
                "Use a private update cache", "PERMISSION_DENIED")
    return path


@contextmanager
def exclusive(cache):
    path = directory(cache)/"writer.lock"
    require(path.resolve()==path and not path.is_symlink(), "Unsafe cache lock", "PERMISSION_DENIED")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os,"O_NOFOLLOW",0), 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1, "Invalid lock file", "PERMISSION_DENIED")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise B3DError("REVISION_CONFLICT","Update cache in use",retryable=True) from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def native_environment():
    """Keep frozen Python dependencies out of the native installer and its probes."""
    env = os.environ.copy()
    env.pop("B3D_INSTALL_CRASH", None)
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        yield env
        return
    if os.name=="nt":
        import ctypes
        reset = ctypes.windll.kernel32.SetDllDirectoryW
        require(reset(None), "Failed to restore native DLL search path", "EXECUTION_FAILED")
        try:
            env["PATH"] = os.pathsep.join(part for part in env.get("PATH","").split(os.pathsep)
                                          if part and not Path(part).is_relative_to(bundle))
            yield env
        finally:
            reset(bundle)
    else:
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH",None)
        yield env


def native(tool, pin, request=None):
    require(tool.is_file() and digest(tool)==pin, "Installer digest mismatch","PERMISSION_DENIED")
    args = [str(tool), "--json" if request else "capabilities"]
    try:
        with native_environment() as env:
            run = subprocess.run(args, cwd=tool.parent, capture_output=True, env=env,
                                 input=json.dumps(request,ensure_ascii=False).encode() if request else b"",
                                 timeout=300*len(request["targets"]) if request else 30)
        reply = json.loads(run.stdout)
    except subprocess.TimeoutExpired as exc:
        raise B3DError("EXECUTION_FAILED","Installer timed out. Inspect state before retrying.",
                       retryable=True) from exc
    except (ValueError,OSError) as exc:
        raise B3DError("EXECUTION_FAILED","Cannot read installer reply") from exc
    if not request:
        require(run.returncode==0 and reply.get("role")=="installer" and
                reply.get("platform")==PLATFORM and reply.get("test_build") is False,
                "Expected a production installer for this platform", "PERMISSION_DENIED")
        return reply
    require(reply.get("request_id")==request["request_id"] and reply.get("protocol")=="1.0" and
            reply.get("success") is (run.returncode==0), "Invalid installer response","EXECUTION_FAILED")
    return reply


def update(args):
    from .m20_trust import resolve
    from .m20_transfer import fetch
    from .m20_stage import stage

    targets = [p.absolute() for p in args.target]
    cache = args.cache.absolute()
    require(args.idempotency_key.strip(), "Empty idempotency key")
    require(len(set(targets))==len(targets),"Duplicate target")
    for i, path in enumerate([cache,*targets]):
        require(path==path.resolve() and path!=path.parent, "Expected a non-root path without links")
        for other in [cache,*targets][:i]:
            require(not (path.is_relative_to(other) or other.is_relative_to(path)),
                    "Cache and installation roots must not overlap")
    require(args.max_bytes is None or args.max_bytes>=0, "Invalid installation budget")
    tool = args.installer.resolve(strict=True)
    require(not tool.is_relative_to(cache), "Installer must be independent of downloaded content")
    require(digest(tool)==args.installer_sha256, "Installer digest mismatch","PERMISSION_DENIED")
    with exclusive(cache):
        state = directory(cache/"trust")
        delta = {} if getattr(args, "delta_base_sha256", None) else None
        index, pin, row, url, trust = resolve(args.repository,args.root.resolve(strict=True),
                                             args.root_sha256,state,args.product,PLATFORM,
                                             delta_context=delta)
        require(digest(index)==pin and json.loads(index.read_bytes())["release_id"]==args.release_id,
                "Repository release differs from requested release","REVISION_CONFLICT")
        require(row["product"]==args.product and row["platform"]==PLATFORM and
                re.fullmatch("[a-f0-9]{64}",row["artifact_id"]), "Unexpected target","PERMISSION_DENIED")
        package = directory(cache/"archives")/row["artifact_id"]
        chunks = directory(cache/"chunks")
        if delta is not None:
            from . import m20_delta
            transfer = m20_delta.fetch(row,url,chunks,package,base=args.delta_base_sha256,
                                       context=delta,max_bytes=args.max_bytes)
        else:
            transfer = fetch(row,url,chunks,package,max_bytes=args.max_bytes)
        source = directory(cache/"staged")/row["artifact_id"]
        params = stage(index,pin,row,package,source)
        require(params["release_id"]==args.release_id and params["product"]==args.product and
                params["platform"]==PLATFORM and params["trusted_index_sha256"]==pin and
                Path(params["source"])==source, "Staged product mismatch","PERMISSION_DENIED")
        params["expected_release_id"] = None if args.expected_release_id=="none" else args.expected_release_id
        if args.max_bytes is not None:
            params["max_bytes"] = args.max_bytes
        native(tool,args.installer_sha256)
        request = dict(protocol="1.0",operation="game.install.update",request_id=uuid4().hex,
                       parameters=params,options=dict(idempotency_key=args.idempotency_key),
                       targets=[str(path) for path in targets])
        response = native(tool,args.installer_sha256,request)
        body = response["result"] if response["success"] else response["error"]["details"]
        items = body.get("items",[])
        for item in items:
            item["ok"] = "error" not in item
        if response["success"]:
            require(len(items)==len(targets) and all(x["ok"] for x in items),
                    "Incomplete installer response","EXECUTION_FAILED")
        summary = dict(release_id=args.release_id,platform=PLATFORM,product=args.product,items=items,
                       trust=trust,index_sha256=pin,transfer=transfer,installer_sha256=args.installer_sha256)
        if not response["success"]:
            error = response["error"]
            raise B3DError(error["code"],error["message"],summary)
        return summary


class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise B3DError("INVALID_ARGUMENT",message)


def main(argv=None):
    response = {"protocol":"1.0","request_id":uuid4().hex,"success":False}
    try:
        parser = Parser(description=__doc__,allow_abbrev=False)
        sub = parser.add_subparsers(dest="command",required=True)
        sub.add_parser("capabilities")
        p = sub.add_parser("update",allow_abbrev=False)
        for key in ("repository","root","root-sha256","cache","installer","installer-sha256",
                    "release-id","idempotency-key"):
            kind = Path if key in ("root","cache","installer") else sha if key.endswith("sha256") or key=="release-id" else str
            p.add_argument("--"+key,type=kind,required=True)
        p.add_argument("--expected-release-id",type=lambda x: x if x=="none" else sha(x),required=True)
        p.add_argument("--product",choices=PRODUCTS,required=True)
        p.add_argument("--target",action="append",type=Path,required=True)
        p.add_argument("--delta-base-sha256",type=sha,
                       help="Try a signed delta from a previously cached archive; full download on failure")
        p.add_argument("--max-bytes",type=int,help="Independent transfer and per-installation budget")
        args=parser.parse_args(argv)
        result = (dict(role="repository-client",platform=PLATFORM,products=PRODUCTS,
                       operations=["update"],multiple_targets=True,publication=False,
                       optional_delta="--delta-base-sha256")
                  if args.command=="capabilities" else update(args))
        response.update(success=True,result=result)
    except B3DError as exc:
        response["error"] = dict(code=exc.code,message=exc.message,details=exc.details,retryable=exc.retryable)
    except ImportError as exc:
        response["error"] = dict(code="MISSING_DEPENDENCY",message=str(exc))
    except (ValueError,OSError,KeyError,TypeError) as exc:
        response["error"] = dict(code="EXECUTION_FAILED",message=str(exc))
    print(json.dumps(response,ensure_ascii=True,allow_nan=False,default=str))
    if response["success"]:
        return 0
    return {"INVALID_ARGUMENT":2,"MISSING_DEPENDENCY":3,"PERMISSION_DENIED":4,
            "REVISION_CONFLICT":5,"IDEMPOTENCY_CONFLICT":5,"RESOURCE_EXHAUSTED":6,
            "PARTIAL":8}.get(response["error"]["code"],7)


if __name__=="__main__":
    sys.exit(main())
