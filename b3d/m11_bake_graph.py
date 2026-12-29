"""烘焙前證明所選輸入可獨立於視角取樣。這裡不載入 Blender。"""
import math

from . import B3DError

SOCKETS = {"base_color": "Base Color", "roughness": "Roughness", "metallic": "Metallic",
           "opacity": "Alpha", "emission": "Emission Color", "normal": "Normal"}
SAFE = {
    "VALUE", "RGB", "TEX_COORD", "UVMAP", "TEX_IMAGE", "TEX_NOISE", "TEX_VORONOI",
    "TEX_WAVE", "TEX_CHECKER", "TEX_BRICK", "TEX_MAGIC", "TEX_GRADIENT", "TEX_WHITE_NOISE",
    "MAPPING", "VECT_MATH", "MATH", "MAP_RANGE", "MIX", "MIX_RGB", "VALTORGB",
    "CURVE_RGB", "CURVE_FLOAT", "HUE_SAT", "INVERT", "GAMMA", "BRIGHTCONTRAST",
    "SEPARATE_COLOR", "COMBINE_COLOR", "SEPXYZ", "COMBXYZ", "RGBTOBW", "CLAMP",
    "NORMAL_MAP", "REROUTE", "VERTEX_COLOR",
}


def inspect_input(socket, uv, channel):
    nodes, seen, visiting = [], set(), set()

    def upstream(target):
        if not target.is_linked:
            return
        if len(target.links) != 1:
            raise B3DError("MATERIAL_UNSUPPORTED", "多重輸入連線不明確。", {"socket": target.name})
        link = target.links[0]
        n, output = link.from_node, link.from_socket.name
        key = n.name, output
        if key in visiting:
            raise B3DError("MATERIAL_INVALID", "材質連線有循環。", {"node": n.name, "socket": output})
        if key in seen:
            return
        detail = {"node": n.name, "op": n.type, "socket": output, "channel": channel}
        if (n.type not in SAFE or n.mute or n.type == "TEX_COORD" and output not in ("Generated", "UV", "Normal")
                or n.type == "NORMAL_MAP" and (channel != "normal" or n.space != "TANGENT")
                or n.type in ("UVMAP", "NORMAL_MAP") and n.uv_map not in ("", uv)
                or n.type == "TEX_IMAGE" and (not n.image or n.image.source not in ("FILE", "GENERATED"))):
            raise B3DError("MATERIAL_UNSUPPORTED", "無法證明此節點與視角無關且可在指定 UV 求值。",
                           dict(detail, bake_channels=[], fixed_frame_required=True,
                                view_independent=False, requires_explicit_copy_bake=True))
        visiting.add(key)
        for pin in n.inputs:
            upstream(pin)
        visiting.remove(key)
        seen.add(key)
        if n.type == "TEX_IMAGE":
            detail.update(image=n.image.name, color_space=n.image.colorspace_settings.name)
        nodes.append(detail)

    upstream(socket)
    return nodes


def verify_uv(triangles):
    # 先用掃描線找可能重疊的對，再對兩個三角形的六條邊做分離軸測試。
    # 共邊允許，面積為零、跨 UDIM 或有內部重疊則不生成單張貼圖。
    boxes = []
    for i, tri in enumerate(triangles):
        if len(tri) != 3 or any(not 0 <= v <= 1 for pair in tri for v in pair):
            raise B3DError("MATERIAL_INVALID", "UV 須位於單一 [0,1] 圖塊。", {"triangle": i})
        (ax, ay), (bx, by), (cx, cy) = tri
        if abs((bx-ax)*(cy-ay) - (cx-ax)*(by-ay)) < 1e-14:
            raise B3DError("MATERIAL_INVALID", "UV 退化。", {"triangle": i})
        us, vs = zip(*tri)
        boxes.append((min(us), max(us), min(vs), max(vs), i, tri))
    if not boxes:
        raise B3DError("MATERIAL_INVALID", "指定材質槽沒有可烘焙的面。")

    def separated(a, b):
        for t in (a, b):
            for j in range(3):
                x, y = t[j]
                dx, dy = t[j-1][0]-x, t[j-1][1]-y
                pa, pb = ([dx*(v-y)-dy*(u-x) for u, v in tri] for tri in (a, b))
                if max(pa) <= min(pb)+1e-15 or max(pb) <= min(pa)+1e-15:
                    return True
        return False

    active = []
    for box in sorted(boxes):
        left, _, bottom, top, index, tri = box
        active = [other for other in active if other[1] > left]
        for other in active:
            if other[2] < top and other[3] > bottom and not separated(tri, other[5]):
                raise B3DError("MATERIAL_INVALID", "UV 三角形重疊。", {"triangles": [index, other[4]]})
        active.append(box)


def texture(channel, rgba, w, h, scale=1.):
    color = channel in ("base_color", "emission")
    scalar = channel not in ("base_color", "emission", "normal")
    pixels = []
    for row in range(h):
        line = []
        for col in range(w):
            i = 4*(row*w+col)
            values = [v*scale for v in rgba[i:i+(1 if scalar else 3)]]
            # Cycles 4.5 的平面切線法線實測為 (.5000100,.5000100,1.0000100)。
            # 僅在法線編碼邊界允許這項浮點偏差，其他資料及顏色不截斷。
            if channel == "normal" and all(-2e-5 <= v <= 1+2e-5 for v in values):
                values = [max(0., min(1., v)) for v in values]
            if any(not math.isfinite(x) or x < 0 or (x > 1 and channel != "emission") for x in values):
                raise B3DError("MATERIAL_INVALID", "通道含超出範圍的值。",
                               {"channel": channel, "pixel": [col, row], "value": [str(v) for v in values]})
            if channel == "normal" and rgba[i+3] == 0:
                values = [.5, .5, 1.]
            line.append(values[0] if scalar else values)
        pixels.append(line)
    return {"id": "tex_" + channel, "op": "texture", "type": "color" if color else "scalar" if scalar else "data",
            "pixels": pixels, "color_space": "linear_srgb" if color else "data", "sampler": "clamp", "uv": "uv"}
