"""供主程序探索的場景步驟，無須載入 Blender。"""

def _command(description, params, required, **schema):
    return {"description": description, "target": "scene", "params": params,
            "required": required, "result": ["revision", "results"],
            "writes": True, "blender": True, "schema": schema}


_COLOR = {"type": ["string", "array"]}
COMMANDS = {
    "material.create": _command(
        "新增 Principled 材質。色碼為 sRGB，數字陣列為線性 RGB。object 可直接指定套用物件",
        {"name": "Ceramic", "color": "#228A99", "metallic": 0.0, "roughness": 0.3,
         "transmission": 0.0, "ior": 1.5, "coat": 0.2, "emission": "#000000",
         "emission_strength": 0.0, "object": "Vase"}, ["name"], color=_COLOR, emission=_COLOR),
    "material.assign": _command("將材質套用至指定物件的所有表面",
                                {"name": "Vase", "material": "Ceramic"}, ["name", "material"]),
    "camera.create": _command(
        "建立作用中攝影機，朝向世界座標 target。焦距 lens 使用毫米，aperture 指光圈 f 值",
        {"name": "Hero", "location": [5, -7, 3], "target": [0, 0, 1],
         "type": "PERSP", "lens": 52.0, "ortho_scale": 8.0,
         "focus_distance": 8.8, "aperture": 5.6, "clip_start": 0.01,
         "clip_end": 1000.0}, ["name", "location", "target"]),
    "light.create": _command(
        "建立 AREA、SUN、POINT 或 SPOT 燈光。size 為公尺，angle 為弧度",
        {"name": "Key", "location": [-4, -3, 6], "target": [0, 0, 1],
         "type": "AREA", "color": "#FFEDDB", "energy": 750.0, "size": 4.0,
         "angle": 0.1}, ["name", "location"], color=_COLOR),
    "world.background": _command("設定均勻的環境顏色與照明強度",
                                 {"color": "#e9ecff", "strength": 0.4}, ["color"], color=_COLOR),
    "animation.timeline": _command("設定起迄影格、每秒影格數與當前影格",
                                   {"start": 1, "end": 120, "fps": 24, "frame": 1},
                                   ["start", "end"]),
    "animation.track": _command(
        "寫入位置、XYZ 旋轉（弧度）或縮放關鍵幀。replace_location 可只重設位置軌",
        {"name": "Vase", "frames": [{"frame": 1, "location": [0, 0, 1]},
                                     {"frame": 24, "location": [0, 0, 2]}],
         "interpolation": "LINEAR", "replace_location": False},
        ["name", "frames"]),
}
