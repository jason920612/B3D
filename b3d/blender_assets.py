"""在 Blender 工作程序中套用已鎖定的 M2 外牆材質。"""

import json
from pathlib import Path
import re
import runpy
import sys

import bpy


def _material(binding):
    color = binding["color"]
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError(f"Invalid facade color: {color}")
    rgb = bytes.fromhex(color[1:])
    # 與原城市色票相同，sRGB 輸入轉為 Blender 的線性通道值。
    linear = tuple(c / 3294.6 if c <= 10 else ((c / 255 + .055) / 1.055)**2.4 for c in rgb)
    mat = bpy.data.materials.new(f"B3D {binding['asset_id']} {color}")
    mat.diffuse_color = (*linear, 1)
    mat.roughness = .68
    mat["b3d_asset_id"] = binding["asset_id"]
    mat["b3d_asset_version"] = binding["version"]
    return mat


def apply(bindings):
    """完整置換當前場景的外牆綁定，未出現在清單內的舊綁定恢復原值。"""
    scene = bpy.context.scene
    houses = {}
    for obj in scene.objects:
        key = obj.get("b3d_id")
        if key is not None and "facade" in obj:
            if key in houses:
                raise ValueError(f"Duplicate building ID: {key}")
            houses[key] = obj

    selected = {}
    for binding in bindings:
        target = binding["target"]
        if (target not in houses or not houses[target].material_slots
                or binding["world_id"] != scene.get("world_id")):
            raise ValueError(f"Unknown facade in this world: {target}")
        if target in selected:
            raise ValueError(f"Duplicate binding for facade: {target}")
        selected[target] = binding

    materials = {}
    for target, obj in houses.items():
        binding = selected.get(target)
        if not binding:
            if "b3d_asset_id" in obj:
                slot = obj.material_slots[0]
                slot.material = obj["b3d_asset_base"]
                slot.link = obj["b3d_asset_link"]
                for key in ("base", "link", "id", "version", "color"):
                    del obj["b3d_asset_" + key]
            continue
        # 只替換此物件上的外牆槽。即使兩個實例共用網格，底層材質及幾何仍不變。
        slot = obj.material_slots[0]
        if "b3d_asset_id" not in obj:
            obj["b3d_asset_base"] = slot.material
            obj["b3d_asset_link"] = slot.link
        key = (binding["asset_id"], binding["version"], binding["color"])
        if key not in materials:
            materials[key] = _material(binding)
        slot.link = "OBJECT"
        slot.material = materials[key]
        obj["b3d_asset_id"], obj["b3d_asset_version"], obj["b3d_asset_color"] = key


if __name__ == "__main__":
    op, source, output = sys.argv[sys.argv.index("--") + 1:]
    payload = json.loads(Path(source).read_text(encoding="utf-8"))
    if op == "build_with_assets":
        # 原版建置腳本及其版本摘要保持不變。原生中間檔只存在於隔離工作目錄。
        script = Path(__file__).with_name("blender_scene.py")
        runpy.run_path(str(script))["build"](payload, str(script.with_name("base.blend")))
        apply(payload["bindings"])
    elif op == "assets":
        apply(payload)
    else:
        raise ValueError(f"Unexpected material operation: {op}")
    bpy.ops.wm.save_as_mainfile(filepath=output, compress=True)
