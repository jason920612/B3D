"""Compatibility entry point for the Foundry source check."""
if __package__:
    from . import m20_verify_source as source
else:
    import m20_verify_source as source

ROOT = source.ROOT
LOCK = "docs/game/M20_FOUNDRY_SOURCE.json"
PIN = source.PINS["foundry"]


def verify(root):
    return source.verify(root, "foundry")


if __name__ == "__main__":
    raise SystemExit(source.main("foundry"))
