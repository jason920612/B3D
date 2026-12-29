"""Compare HTTP loopback transfers against an identical authorized target."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
from tempfile import TemporaryDirectory
import zlib

from m20_delta_fixture import repository, rows
from b3d import B3DError, m20_archive, m20_delta, m20_transfer, m20_trust


PLATFORM = "windows-x64" if os.name == "nt" else "linux-x64"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(args):
    old, new = args.before.resolve(), args.after.resolve()
    for folder, digest in ((old, args.before_pin), (new, args.after_pin)):
        check(sha256((folder / "index.json").read_bytes()).hexdigest() == digest, folder)
    bases, targets = rows(old), rows(new)
    summary = dict(host=platform.platform(), platform=PLATFORM, python=platform.python_version(),
                   zlib=zlib.ZLIB_RUNTIME_VERSION, source_index=args.before_pin,
                   target_index=args.after_pin, products={}, fallback={})

    def trial(repo, filename, mode, *, bad_auth=False, reject=False):
        folder = home / (filename + "-" + mode)
        folder.mkdir()
        dest, cache = folder / "archives", folder / "chunks"
        dest.mkdir()
        cache.mkdir()
        base = bases[filename]["artifact_id"]
        shutil.copyfile(old / filename, dest / base)
        target = targets[filename]
        context = {}
        begin = len(repo["requests"])
        try:
            _, pin, row, url, auth = m20_trust.resolve(
                repo["invalid" if bad_auth else "current"], repo["root"], sha256(repo["root"].read_bytes()).hexdigest(),
                folder / "trust", target["product"], PLATFORM, delta_context=context)
        except B3DError as exc:
            check(bad_auth and exc.code == "PERMISSION_DENIED" and not context and
                  all(r["path"].startswith("/metadata/") for r in repo["requests"][begin:]), exc)
            return dict(reason=exc.code, published=False, target_requests=0)
        check(not bad_auth and row == target and pin == args.after_pin and auth["target_sha256"] == row["artifact_id"],
              "TUF pair")
        output = dest / row["artifact_id"]
        first = len(repo["requests"])
        try:
            if mode == "original":
                result = m20_transfer.fetch(row, url, cache, output)
            else:
                result = m20_delta.fetch(row, url, cache, output, base=base, context=context)
        except B3DError as exc:
            check(reject and exc.code == "INTEGRITY_ERROR" and not output.exists()
                  and sha256((dest / base).read_bytes()).hexdigest() == base, exc)
            return dict(reason=exc.code, published=False, targets=repo["requests"][first:])
        check(not reject and not list(dest.glob(".delta-*")), "unexpected publication")
        check(output.read_bytes() == (new / filename).read_bytes(), "byte equality")
        m20_archive.verify(output, row)
        check(sha256((dest / base).read_bytes()).hexdigest() == base, "unchanged previous")
        received = repo["requests"][first:]
        wire = sum(r.get("size", 0) for r in received)
        check(wire == result["downloaded_bytes"] and len(received) == result["requests"] and
              result["request_log"] == [dict(status=r["status"], range=r["range"]) for r in received],
              (wire, result))
        if mode == "delta":
            check(result["mode"] == "delta" and wire < row["size"] and len(received) == 1
                  and ".b3d-delta-" in received[0]["path"], result)
        else:
            check(result["mode"] == "range" and wire >= row["size"], result)
        return dict(mode=result["mode"], target_bytes=wire, elapsed_ms=result["elapsed_ms"],
                    observed_requests=received, transfer=result.get("delta"), byte_equal=True,
                    target_sha256=row["artifact_id"], previous_sha256=base)

    with TemporaryDirectory(prefix="b3d-d-") as temp:
        home = Path(temp).resolve()
        with repository(home, old, new, platform=PLATFORM) as repo:
            for filename, row in targets.items():
                if row["platform"] != PLATFORM:
                    continue
                info = dict(original=trial(repo, filename, "original"), delta=trial(repo, filename, "delta"))
                summary["products"][row["product"]] = info
            example, = [r for r in targets.values() if r["platform"] == PLATFORM and r["product"] == "sdk"]
            name = example["filename"]
            fail = summary["fallback"]
            fail["bad_auth"] = trial(repo, name, "unauthorized", bad_auth=True)
            patch = repo["deltas"][name]
            patch.write_bytes(bytes(patch.stat().st_size))
            fail["damaged"] = trial(repo, name, "damaged")
            full = repo["targets"] / (example["artifact_id"] + "." + name)
            full.write_bytes(bytes(full.stat().st_size))
            fail["both_damaged"] = trial(repo, name, "both", reject=True)
        with repository(home, old, new, platform=PLATFORM, product="sdk",
                        mutate=lambda filename, data: None) as repo:
            fail["missing"] = trial(repo, name, "missing")
        with repository(home, old, new, platform=PLATFORM, product="sdk",
                        mutate=lambda filename, data: zlib.compress(b"{}\n")) as repo:
            fail["invalid_recipe"] = trial(repo, name, "invalid_recipe")
    check(set(summary["products"]) == {"player", "editor", "sdk", "server"}, "matrix")
    for mode in ("original", "delta"):
        summary[mode + "_bytes"] = sum(pair[mode]["target_bytes"] for pair in summary["products"].values())
    summary["passed"] = True
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("before", "after", "report"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--before-pin", required=True)
    parser.add_argument("--after-pin", required=True)
    options = parser.parse_args()
    outcome = run(options)
    with options.report.open("x", encoding="utf8") as stream:
        json.dump(outcome, stream, indent=2)
    print(outcome["platform"], outcome["original_bytes"], outcome["delta_bytes"])
