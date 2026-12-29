"""Prepare the isolated 17b4d51a server diagnostic build from the locked source bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".runtime/headless20-repro"
ENTRY = "game/network/server.cpp"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def prepare(output):
    sources = (BASE / "sources.json").read_bytes()
    if sha(sources) != "c7c05ff7f9c3818ef18af8b1619795fa9ce53f12eabf5177b51559558df32805":
        raise ValueError("Source inventory changed")
    expected = json.loads(sources)
    output.mkdir(parents=True)
    with zipfile.ZipFile(BASE / "sources.zip") as bundle:
        if sorted(bundle.namelist()) != sorted(expected):
            raise ValueError("Unexpected archive inventory")
        for name, digest in expected.items():
            content = bundle.read(name)
            if sha(content) != digest:
                raise ValueError(name)
            target = output / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(content)
    source = output / ENTRY
    body = source.read_text(encoding="utf-8")
    fragment = Path(__file__).with_name("m20_checkpoint_summary.inc").read_text(encoding="utf-8")
    edits = {
        "J schema() {": fragment + "\nJ schema() {",
        '    return {{"protocol","1.0"},{"transport","tcp.loopback"},':
            '    return {{"protocol","1.0"},{"transport","tcp.loopback"},\n'
            '#ifndef B3D_NET_CLIENT\n'
            '            {"diagnostics",{{"--checkpoint-summary","checkpoint.json"}}},\n'
            '#endif\n            ',
        "        if (argc == 2) {": r'''#ifndef B3D_NET_CLIENT
        if (argc == 3 && Path(argv[1]) == "--checkpoint-summary") {
            J reply;
            try {
                reply = checkpoint_summary(Path(argv[2]));
            } catch (const Error& error) {
                reply = failure("checkpoint-summary", error);
            } catch (const J::exception&) {
                reply = failure("checkpoint-summary", Error("INVALID_ARGUMENT", "Malformed checkpoint"));
            }
            std::cout << reply.dump(-1,' ',true) << '\n';
            return exit_code(reply);
        }
#endif
        if (argc == 2) {'''
    }
    for before, after in edits.items():
        if body.count(before) != 1:
            raise ValueError(before)
        body = body.replace(before, after)
    source.write_text(body, encoding="utf-8", newline="\r\n")
    actual = {name: sha((output / name).read_bytes()) for name in expected}
    changed = [name for name in expected if actual[name] != expected[name]]
    if changed != [ENTRY]:
        raise ValueError(changed)
    print(json.dumps({"source_files": len(expected), "changed": changed,
                      "before_sha256": expected[ENTRY], "after_sha256": actual[ENTRY]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    prepare(parser.parse_args().output.resolve())
