"""Check a Foundry source checkout before invoking platform build tools."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCK = "docs/game/M20_FOUNDRY_SOURCE.json"
PIN = "28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b"


def verify(root):
    raw = (root / LOCK).read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("Foundry source manifest differs from the captured snapshot")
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
    return dict(inputs=len(expected), snapshot_sha256=PIN,
                missing=missing, changed=changed, extra=extra)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("usage: python scripts/m20_foundry_source.py [checkout]")
    result = verify(Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else ROOT)
    print(json.dumps(result, indent=2))
    sys.exit(int(any(result[k] for k in ("missing", "changed", "extra"))))
