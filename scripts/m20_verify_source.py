"""Verify the build inputs in a source checkout before invoking platform build tools."""
from hashlib import sha256
import json
from pathlib import Path
import argparse

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "inlet": "02498da7489acbc4f8a6cc08e842e3cb80a542a5b19535c927e083e2d21844b2",
    "estuary": "f42ff174b5c789697ded58dc60550db26880b9c51076e88be8fabe7bc64fcb15",
    "causeway": "7aea9dbb596a83e561e31ef4b06d992deb8b970158503e2707c25e1fcf03a66f",
    "headland": "3bab511ace476ac98a6e0c895c525f5bfec33696bfdf9219eeb42da0061ca02d",
    "seawall": "ffc1dac9297de1d700707f819e9549012261b255b2958b52eaea4a02a40ba498",
    "foundry": "28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b",
    "harborlight": "614295af91e9b29fb028d142e9d9332014625133ccabe1452526c31cb31a54a6",
}


def verify(root, candidate):
    pin = PINS[candidate]
    lock = ROOT / "docs/game" / f"M20_{candidate.upper()}_SOURCE.json"
    raw = lock.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"{candidate} source manifest differs from the captured snapshot")
    expected = json.loads(raw)
    actual = {p.relative_to(root).as_posix() for folder in ("b3d", "game")
              for p in (root / folder).rglob("*")
              if p.is_file() and "__pycache__" not in p.parts}
    extra = sorted(actual - expected.keys())
    missing, changed = [], []
    for name, digest in expected.items():
        path = root / name
        if not path.is_file():
            missing.append(name)
        elif path.is_symlink() or sha256(path.read_bytes()).hexdigest() != digest:
            changed.append(name)
    return dict(inputs=len(expected), snapshot_sha256=pin,
                missing=missing, changed=changed, extra=extra)


def main(default=None):
    parser = argparse.ArgumentParser(description=__doc__)
    if default is None:
        parser.add_argument("candidate", choices=sorted(PINS))
    parser.add_argument("checkout", nargs="?", type=Path, default=ROOT)
    args = parser.parse_args()
    result = verify(args.checkout.resolve(), default or args.candidate)
    print(json.dumps(result, indent=2))
    return int(any(result[k] for k in ("missing", "changed", "extra")))


if __name__ == "__main__":
    raise SystemExit(main())
