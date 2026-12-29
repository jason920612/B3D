"""M20 本地發行組。"""
from . import B3DError
from .game_commands import TEXT, UINT, native_operation, record

PRODUCTS = ("editor", "player", "sdk", "server")
PLATFORMS = ("linux-x64", "windows-x64")
DIGEST = {**TEXT, "pattern": "^[0-9a-f]{64}$"}


def run(root, request):
    from .m20 import execute
    return execute(root, request)


def choices(values):
    return {"type": "array", "items": {"type": "string", "enum": list(values)},
            "uniqueItems": True, "minItems": 1}


def _verify_request(request):
    params = request["parameters"]
    if "stable_intent" in params and {"evidence_dir", "evidence_manifest_sha256"} & params.keys():
        raise B3DError("INVALID_ARGUMENT", "stable 實機證據只能由主機管理端指定。")
    if "evidence_manifest_sha256" in params and "evidence_dir" not in params:
        raise B3DError("INVALID_ARGUMENT", "指定證據清單摘要時須同時提供 evidence_dir。")


def command(description, required, optional=None, read=False, validate_request=None, **results):
    schema, params = {}, {}
    for key, (kind, value) in required.items():
        schema[key], params[key] = kind, value
    return native_operation(description, {**schema, **(optional or {})}, params, tuple(required),
                            handler=run, runtime="python", target="world", multi=True,
                            persistent=not read, writes=not read, result=results, validate_request=validate_request)


index = {"release_id": (DIGEST, "0"*64)}
switch = {**index, "channel": (TEXT, "preview"),
          "expected_generation": (UINT, 0),
          "expected_release_id": ({"type": ["string", "null"]}, None)}
intent = record({"operation": {"enum": ["promote", "rollback"]}, "reason": TEXT,
                 "expected_generation": UINT, "expected_release_id": switch["expected_release_id"][0]},
                ("operation", "expected_generation", "expected_release_id"))
obj = {"type": "object"}
rows = {"type": "array", "items": obj}
COMMANDS = {
    "game.release.plan": command("固定世界、工具、平台與產品依賴，列出建置缺件",
        {"products": (choices(PRODUCTS), ["sdk"]), "platforms": (choices(PLATFORMS), ["windows-x64"])},
        {"entry_world_id": TEXT, "build_dirs": record(dict.fromkeys(PLATFORMS, TEXT)),
         "validation_id": TEXT, "notes": TEXT}, plan_id=DIGEST, plan=obj),
    "game.release.build": command("從已建置的產品建立本地候選及不可變索引",
        {"plan_id": (DIGEST, "0"*64)}, release_id=DIGEST, index_path=TEXT, items=rows),
    "game.release.verify": command("重開逐檔校驗。可附本機實測證據，或以 stable_intent 申請本機通道簽核。",
        index, {"evidence_dir": {**TEXT, "description": "本機絕對路徑或相對於工作空間的目錄。"},
                "evidence_manifest_sha256": DIGEST, "stable_intent": intent},
        validate_request=_verify_request, report=obj, items=rows),
    "game.release.inspect": command("查詢發行索引、來源、相容性、通道及驗證紀錄。以 compare_release_id 為舊版逐檔比較。",
        index, {"section": {"enum": ["packages","sources","compatibility","reports","channels","diff"]},
                "compare_release_id": DIGEST, "cursor": TEXT,
                "limit": {**UINT, "minimum": 1, "maximum": 200}},
        read=True, index=obj, channels=rows, reports=rows, items=rows, section=TEXT, total=UINT,
        release_id=DIGEST, compare_release_id=DIGEST, next_cursor={"type": ["string","null"]}),
    "game.release.promote": command("條件切換本機 preview 或經三方簽核的 stable 通道", switch, {"reason": TEXT}, event=obj),
    "game.release.rollback": command("以新代次回退本機 preview 或經三方簽核的 stable 通道", switch, {"reason": TEXT}, event=obj),
}
