"""M07-A04 著色器候選、失敗後的觀測、相容切換與還原。"""
import hashlib
import re


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def run(session):
    source = (session.exe.parent / "shaders" / "baseline.hlsl").read_text(encoding="utf-8")

    def build(text=None, *, activate=True, failure=None, targets=("vulkan", "d3d12")):
        params = dict(source_digest="builtin", entries=["VSMain", "PSMain"], defines={},
                      backends=list(targets), activate=activate)
        if text is not None:
            params.update(source=text, source_digest=hashlib.sha256(text.encode()).hexdigest())
        result = session.call("game.shader.build", params, error="INVALID_ARGUMENT" if failure else None)
        if failure:
            diagnostics = result["details"]["diagnostics"]
            require(re.search(r"baseline\.hlsl:\d+:\d+:", diagnostics) and failure in diagnostics, diagnostics)
            return result["details"]
        require(result["activated"] is activate, result)
        for name, entry in result["manifest"]["outputs"].items():
            data = (session.root / result["manifest_path"]).with_name(name).read_bytes()
            require(hashlib.sha256(data).hexdigest() == entry["sha256"] and entry["validator"], name)
        return result["shader_digest"]

    def observe(expected):
        m = session.capture("quad", 64)
        require(m["shader_digest"] == expected, m)
        return dict(lock=expected, manifest=m["manifest_path"],
                    planes={name: p["digest"] for name, p in m["planes"].items()})

    old = build()
    baseline = observe(old)
    swapped = source.replace("float4 forward;", "float4 placeholder;").replace(
        "float4 light;", "float4 forward;").replace("float4 placeholder;", "float4 light;")
    errors = [build(swapped, failure="reflection mismatch", activate=False, targets=(backend,))
              for backend in ("d3d12", "vulkan")]
    errors.append(build(source + "\n#error expected_compile_failure\n", failure="expected_compile_failure"))
    errors.append(build('#include "outside.hlsl"\n' + source, failure="unsupported directive"))
    compatible = source.replace("base * intensity", "base * intensity * 0.5")
    new = build(compatible, activate=False)
    unchanged = observe(old)
    require(new != old and unchanged["planes"] == baseline["planes"], "候選污染了原觀測")
    try:
        require(build(compatible) == new, "同一輸入重新建置不一致")
        changed = observe(new)
        for name, previous in baseline["planes"].items():
            require((changed["planes"][name] != previous) == (name in ("color", "scene_linear")),
                    f"版本切換時的平面差異錯誤 {name}")
    finally:
        require(build() == old, "無法還原原版")
    restored = observe(old)
    require(restored["planes"] == baseline["planes"], "還原後的平面不一致")
    return dict(errors=errors, observations=[baseline, unchanged, changed, restored])
