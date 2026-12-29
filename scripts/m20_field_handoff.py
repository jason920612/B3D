"""Prepare or verify one local field ZIP. Never run products, issue challenges or sign evidence."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive
from scripts import m20_host_tools as tools, m20_independent as field, m20_verify_offline as offline
from scripts.m20_readiness import require


def field_tools(path, pin):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == pin, "field_tools_digest")
    names = ["scripts/" + name for name in tools.KIT + tools.NATIVE + tools.SUPPLEMENTAL]
    names += ["M20_HOST_TOOLS.md", "README.md", "M20_FIELD_EDITOR.md", "M20_FIELD_NETWORK.md"]
    with ZipFile(BytesIO(data)) as kit:
        require(sorted(kit.namelist()) == sorted(names) and kit.testzip() is None, "field_plus_inventory")
    return data


def instructions(product, platform, release_id, index_pin, tools_pin):
    win = platform == "windows-x64"
    if product in ("player", "server"):
        command = (f"./scripts/m20_field.ps1 -Packages ./packages -TrustedIndexSha256 $pin "
                   f"-OutputDirectory $new -Challenge $challenge -Alias $alias -Mode {product}"
                   if win else f'bash scripts/m20_field.sh ./packages "$pin" "$new" {product} "$challenge" "$alias"')
    else:
        python = "python" if win else "python3"
        command = (f'{python} -B scripts/m20_host_tools.py run ./packages/index.json "$pin" '
                   f'"$new" {product} "$challenge" "$alias"')
        if product == "editor":
            command += " --editor-extra"
    shared = "-SharedHost" if win and product in ("player", "server") else "--shared-host"
    return f"""# B3D 外機驗收　{platform} / {product}

本機候選 `{release_id}`，限已授權的現場測試。未簽發資格或對外散布許可。

1. 向管理者另取本輪挑戰碼、匿名代號、發行識別及可信摘要，核對交接 ZIP、工具與索引。勿以本包內的摘要自行授信。
2. 在本機私人目錄解開交接 ZIP，再將 `field-plus.zip` 解到同一目錄。保留 `packages/` 內的產品原封不動。閱讀工具附帶的 README.md 了解環境要求。
3. 在該目錄設定 `$pin` 為管理者提供的索引摘要、`$challenge` 為本次挑戰碼、`$alias` 為匿名代號、`$new` 為未建立的私人輸出絕對路徑。避免使用家目錄或含身分資訊的路徑。共用硬體演練必須在下列指令末尾加 `{shared}`，不計獨立機。

```{"powershell" if win else "bash"}
{command}
```

成功後保留 `run.json`、`before.json`、`after.json` 和整份 `host/evidence/`，依管理者的見證與簽署流程交接。跨機配對另需獨立委派。

- index.json SHA-256 `{index_pin}`
- field-plus.zip SHA-256 `{tools_pin}`
""".encode("utf8")


def prepare(args):
    report = offline.verify(args.offline, args.offline_sha256)
    rid, pin = report["release_id"], report["index_sha256"]
    tools_pin = args.tools_sha256.lower()
    members = {"field-plus.zip": field_tools(args.tools, tools_pin)}
    prefix = f"dist/B3D-M20-preview-{rid[:8]}/"
    with ZipFile(args.offline) as bundle, TemporaryDirectory() as scratch:
        index_path = Path(scratch) / "index.json"
        members["packages/index.json"] = bundle.read(prefix + "index.json")
        index_path.write_bytes(members["packages/index.json"])
        index = field.read_index(index_path, pin)
        row = field.package(index, args.product, args.platform)
        require(row["external_distribution"] is False, "expected_local_product")
        name = row["filename"]
        raw = bundle.read(prefix + name)
        product_path = index_path.parent / name
        product_path.write_bytes(raw)
        m20_archive.verify(product_path, row)
        members["packages/" + name] = raw
    members["FIELD.md"] = instructions(args.product, args.platform, rid, pin, tools_pin)
    members["SHA256SUMS"] = "".join(f"{sha256(data).hexdigest()}  {name}\n"
                                    for name, data in sorted(members.items())).encode()
    # Fixed names and metadata make verification independent of the staging machine.
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(members.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return output.getvalue(), dict(release_id=rid, index_sha256=pin, artifact_id=row["artifact_id"],
                                   offline_sha256=report["archive_sha256"], tools_sha256=tools_pin,
                                   platform=args.platform, product=args.product)


def handoff(args):
    target = args.destination
    if args.verify:
        require(target.is_file() and not target.is_symlink(), "expected_regular_zip")
    else:
        require(not target.exists() and not target.is_symlink(), "destination_exists")
    expected, report = prepare(args)
    if args.verify:
        with target.open("rb") as stream:
            require(stream.read(len(expected) + 1) == expected, "handoff_mismatch")
    else:
        with target.open("xb") as stream:
            stream.write(expected)
    return dict(report, action="verify" if args.verify else "pack", handoff_sha256=sha256(expected).hexdigest(),
                size=len(expected), external_distribution=False, qualified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("offline", "tools"):
        parser.add_argument("--" + name, type=Path, required=True)
        parser.add_argument("--" + name + "-sha256", required=True, help="Independently trusted SHA-256")
    parser.add_argument("--platform", choices=("windows-x64", "linux-x64"), required=True)
    parser.add_argument("--product", choices=("player", "server", "sdk", "editor"), required=True)
    parser.add_argument("--destination", type=Path, required=True, help="New ZIP file, or existing ZIP with --verify")
    parser.add_argument("--verify", action="store_true", help="Compare with the trusted inputs without writing")
    args = parser.parse_args()
    try:
        print(json.dumps(dict(success=True, result=handoff(args))))
    except (ValueError, KeyError, TypeError, BadZipFile, OSError, field.B3DError) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
