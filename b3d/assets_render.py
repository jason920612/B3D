"""現有場景的資產變更，一次產生新的 .blend 與重新開啟後的預覽。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import B3DError, engine


def materialize(artifacts: dict, bindings: list[dict], directory: Path) -> dict:
    source = Path(artifacts["blend"]).resolve()
    if not source.is_file():
        raise B3DError("MISSING_DEPENDENCY", "找不到來源場景。", {"path": str(source)})
    directory = directory.resolve()
    blend, preview = directory / "scene.blend", directory / "preview.png"
    if blend.exists() or preview.exists():
        raise B3DError("REVISION_CONFLICT", "工作目錄已有成果，請使用新目錄。")
    info = engine._require(artifacts.get("engine"))
    if not info.get("asset_adapter_id"):
        raise B3DError("CAPABILITY_UNAVAILABLE", "缺少材質適配器。")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        cancel = directory / ".cancel"
        with TemporaryDirectory(dir=directory) as tmp:
            params = Path(tmp) / "bindings.json"
            params.write_text(json.dumps(bindings, allow_nan=False), encoding="utf-8")
            engine._run(info, directory, ["assets", params, blend], blend=source, cancel=cancel)
        engine._check_output(blend)
        engine._capture(info, blend, preview, "perspective", cancel=cancel)
        return {**artifacts, "blend": str(blend), "preview": str(preview), "engine": info}
    except OSError as exc:
        raise B3DError("EXECUTION_FAILED", f"無法套用外牆材質，{exc}") from exc
