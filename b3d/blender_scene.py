"""Blender 內執行的微縮城市裝配及取景工具。僅使用可存入原生檔的資料。"""

import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Vector


# 手工模型單位，一格五列兩排。在世界座標下按格寬等比換算。
W = 18.0
D = W * 2.5
PALETTE = {
    "brick": "e59165", "blue": "2780c4", "honey": "edb265",
    "cream": "fff0c8", "glass": "25455d", "sea": "387f7d", "iron": "233b43",
    "butter": "fbc451", "tile": "c85432", "wine": "a93b28", "slate": "416474",
    "door": "954627", "oak": "bd7244", "grass": "97c46e", "leaf": "44834b",
    "mint": "63ae56", "lime": "a8bf3f", "deep": "286752", "rock": "9d8974",
    "chalk": "fff8ea", "paving": "d9cbb5", "asphalt": "566471", "tire": "19232f",
    "cherry": "da4337", "sky": "96bec4", "skin": "ffbc85",
}


def material(name, hexcolor):
    mat = bpy.data.materials.new(name)
    srgb = bytes.fromhex(hexcolor)
    rgb = tuple(c / 3294.6 if c <= 10 else ((c / 255 + .055) / 1.055)**2.4 for c in srgb)
    mat.diffuse_color = (*rgb, 1)
    mat.roughness = .68
    return mat


class Parts:
    """每個可編輯物件批次建立局部幾何，避免在 bpy.ops 逐次建立大量方塊。"""

    def __init__(self):
        self.verts, self.faces, self.colors = [], [], []

    def add(self, points, faces, color):
        base = len(self.verts)
        self.verts.extend(points)
        for face in faces:
            self.faces.append(tuple(base + i for i in face))
            self.colors.append(color)

    def box(self, x, y, z, w, d, h, color):
        points = [(x+i*w/2, y+j*d/2, z+k*h/2) for k in (-1, 1)
                  for i, j in ((-1,-1), (1,-1), (1,1), (-1,1))]
        self.add(points, [(0,3,2,1), (4,5,6,7), (0,1,5,4), (1,2,6,5),
                          (2,3,7,6), (3,0,4,7)], color)

    def ball(self, x, y, z, w, d, h, color):
        # 交錯五邊形截面，保留切面陰影。
        points = [(x, y, z-h)]
        for i in range(3):
            r = .78 if i != 1 else 1
            for j in range(7):
                a = math.tau * (j + .5 * i) / 7
                points.append((x+r*w*math.cos(a), y+r*d*math.sin(a), z+.62*h*(i-1)))
        points.append((x, y, z+h))
        faces = []
        for j in range(7):
            a, b = 1+j, 1+(j+1)%7
            faces.extend([(0,b,a), (22,a+14,b+14)])
            for t in (0,7):
                faces.extend([(a+t,b+t,a+t+7), (a+t+7,b+t,b+t+7)])
        self.add(points, faces, color)

    def finish(self, name, collection, center, scale, bevel=0):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.verts, [], self.faces)
        slots = {key: i for i, key in enumerate(dict.fromkeys(self.colors))}
        for key in slots:
            mesh.materials.append(bpy.data.materials[key])
        mesh.polygons.foreach_set("material_index", [slots[key] for key in self.colors])
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        obj.location = center
        obj.scale = (scale,) * 3
        if bevel:
            mod = obj.modifiers.new("Soft edges", 'BEVEL')
            mod.width, mod.segments = bevel, 2
        return obj


def villa(color, idx, rng):
    p = Parts()
    b = p.box
    width = rng.choice((11.8, 12.5, 13))
    depth, levels = rng.choice((11,12,13)), rng.choice((2,3,3,4))
    if color == 'blue':
        levels = 3
    h = levels * 3.55
    y = -depth / 2
    b(0,0,h/2, width,depth,h,color)
    b(0,0,.34, width+.38,depth+.38,.68,'rock')
    for z in (3.6, h):
        b(0,0,z, width+.56,depth+.56,.38,"cream")
    for s in (-1, 1):
        b(s*(width/2-.18),y,h/2,.4,.25,h,"cream")
    # 街邊帶遮陽棚的店鋪與住宅入口。
    awning = ("sea", "cherry", "butter")[idx % 3]
    for x in (-3.8, 0, 3.8):
        b(x,y-.04,1.4,3.06,.28,2.8,"cream")
        b(x,y-.16,1.36,2.63,.22,2.58,"door" if not x else "glass")
        b(x,y-.31,1.35,.09,.12,2.58,"cream")
        for j in range(7):
            b(x+(j-3)*.5, y-.64, 2.95, .5,1.55,.43, awning if j % 2 == 0 else "chalk")
    for level in range(1, levels):
        z = level*3.55 + 1.83
        for x in (-3.8, 0, 3.8):
            b(x,y,z,2.14,.3,2.45,"cream")
            b(x,y-.17,z,1.73,.16,2.02,"glass")
            b(x,y-.28,z,.12,.1,2.05,"cream")
            b(x,y-.32,z+.5,1.75,.13,.1,"cream")
            b(x,y-.23,z-1.17,2.46,.66,.21,"chalk")
            if level == 1:
                b(x,y-.56,z-.93,2.2,.47,.45,"oak")
                b(x,y-.6,z-.6,2.05,.47,.3,"leaf")
        for s in (-1,1):
            for yy in (-3.5,0,3.5):
                b(s*width/2,yy,z,.28,2.12,2.4,"cream")
                b(s*(width/2+.17),yy,z,.14,1.68,1.97,"glass")
                b(s*(width/2+.24),yy,z,.14,.14,1.97,"cream")
    # 四坡頂、屋脊、煙囪。
    w, d = width/2+.6, depth/2+.6
    z = h+.27
    roof = rng.choice(("tile","tile","wine","slate"))
    b(0,0,z-.16,2*w,2*d,.32,roof)
    p.add([(-w,-d,z), (w,-d,z), (w,d,z), (-w,d,z), (-3,0,z+3.8), (3,0,z+3.8)],
          [(0,1,5,4), (1,2,5), (2,3,4,5), (3,0,4), (0,3,2,1)], roof)
    b(0,0,z+3.8,6.28,.45,.42,roof)
    b(3.6,1.7,z+2,1.32,1.32,4.12,"cream")
    b(3.6,1.7,z+4.22,1.64,1.64,.46,"wine")
    return p, z + 4.5


def tree(p, x, y, r, rng):
    p.box(x,y,1.1*r,.32*r,.32*r,2.2*r,"door")
    color = rng.choice(("leaf","mint","lime","deep"))
    p.ball(x,y,3.2*r,1.62*r,1.55*r,2.12*r,color)
    p.ball(x+.81*r,y,2.66*r,1.17*r,1.29*r,1.38*r,color)


def car(p, x, y, color):
    p.box(x,y,.67,4.38,2.03,.83,color)
    p.box(x-.16,y,1.31,2.85,1.77,.73,"glass")
    p.box(x-.16,y,1.72,2.93,1.81,.2,color)
    p.box(x-.16,y,1.34,.13,1.81,.75,color)
    for s in (-1, 1):
        p.box(x+2.2,y+s*.66,.71,.1,.46,.3,"chalk")
        for i in (-1,1):
            p.ball(x+1.36*i,y+s*.96,.42,.47,.19,.45,"tire")


def block(idx, rng):
    p = Parts()
    b = p.box
    b(0,0,-1.16,W,D,2,"rock")
    b(0,0,-.12,W,D,.29,"grass")
    b(0,-14.3,-.03,W,8.2,.25,"asphalt")
    for y in (-19.6,-8.9):
        b(0,y,.09,W,2.67,.32,"paving")
    for y in (-18.18,-10.4):
        b(0,y,.11,W,.14,.05,"chalk")
    for x in (-6,0,6):
        b(x,-14.3,.11,3.3,.22,.05,"chalk")
    if idx in (0,4,7):
        for i in range(9):
            b(-7.03,-17.74+i*.86,.11,2.17,.43,.05,"chalk")
    car(p, rng.uniform(-2,4), -16.19, rng.choice(("butter","chalk","sea","cherry")))
    if idx % 2:
        car(p, -4.35,-12.35,"sky")
    b(0,-6.88,.08,6.4,2.5,.21,"paving")
    for x in (-7.71,7.71):
        b(x,2,.46,1,14,.95,"leaf")
    b(0,11,.07,18,2,.16,"paving")
    for x in (-6,0,6):
        tree(p,x,rng.uniform(14.5,18.6),rng.uniform(1.05,1.75),rng)
    tree(p,7.46,-7.12,rng.uniform(.84,1.24),rng)
    tree(p,-4.3,-21.64,.85,rng)
    b(-6.7,-9,1.88,.16,.16,3.55,"iron")
    b(-6.7,-9,3.62,.5,.5,.8,"butter")
    b(-6.7,-9,4.08,.68,.68,.18,"iron")
    return p


def pedestrians(records, group, center, scale, scene, road_id):
    # 每位居民對應一個可編輯頂點。以形態鍵保存整批軌跡，避免逐人建立動作資料塊。
    if not records:
        return
    def pos(i, phase, time):
        u = (phase + time * .5) % 1
        return ((1-4*abs(u-.5))*8.4, (-19.63,-8.97)[i%2]+.34*(i%3-1), .26)
    mesh = Parts()
    mesh.verts = [pos(i, motion['phase'], 0) for i, (_,motion) in enumerate(records)]
    obj = mesh.finish("Residents " + road_id, group, center, scale)
    obj["street_id"] = road_id
    obj["resident_ids"] = json.dumps([r["id"] for r,_ in records])
    obj["track_ids"] = json.dumps([m["id"] for _,m in records])
    obj.shape_key_add(name="Basis")
    # 可見人偶由同一軌跡取樣，保留居民索引。
    figures = []
    for i, (r, _) in enumerate(records[:6]):
        p = Parts()
        p.box(0,0,.84,.54,.36,.81,("cherry","iron","butter","sea","blue","cream")[i])
        p.ball(0,0,1.51,.28,.28,.32,"skin")
        for x in (-.16,.16):
            p.box(x,0,.27,.2,.2,.54,"iron")
        fig = p.finish(r["id"], group, center, scale)
        fig["resident_id"] = r["id"]
        figures.append(fig)
    steps = min(12, scene.frame_end-scene.frame_start)
    prev = None
    for i in range(steps+1):
        t = i / max(1,steps)
        frame = scene.frame_start + round(t*(scene.frame_end-scene.frame_start))
        coords = [pos(j, m["phase"], t) for j, (_,m) in enumerate(records)]
        for fig, v in zip(figures, coords):
            fig.location = Vector(center) + Vector(v)*scale
            fig.keyframe_insert(data_path="location", frame=frame)
        if i:
            key = obj.shape_key_add(name=f"Frame {frame}", from_mix=False)
            key.data.foreach_set("co", [c for xyz in coords for c in xyz])
            key.keyframe_insert(data_path="value", frame=prev_frame)
            key.value = 1
            key.keyframe_insert(data_path="value", frame=frame)
            if prev:
                prev.value = 0
                prev.keyframe_insert(data_path="value", frame=frame)
            prev = key
        prev_frame = frame


def frame_camera(scene, angle):
    bounds = list(scene["b3d_bounds"])
    corners = [Vector((x,y,z)) for x in bounds[:2] for y in bounds[2:4] for z in bounds[4:]]
    center = sum(corners, Vector()) / len(corners)
    cam = scene.camera
    direction = Vector({"perspective": (.56,-1,.9), "top": (0,0,1),
                        "front": (0,-1,0)}[angle]).normalized()
    rotation = (-direction).to_track_quat('-Z','Y')
    cam.rotation_euler = rotation.to_euler()
    # 以已建街區的真實投影取景，避免城市向右擴建時因空白分區縮小過度。
    local = [rotation.inverted() @ (obj.matrix_world @ Vector(v)-center)
             for obj in scene.objects if "b3d_id" in obj for v in obj.bound_box]
    if not local:
        local = [rotation.inverted() @ (pt-center) for pt in corners]
    offset = Vector(((min(v.x for v in local)+max(v.x for v in local))/2,
                     (min(v.y for v in local)+max(v.y for v in local))/2,0))
    center += rotation @ offset
    local = [v-offset for v in local]
    aspect = scene.render.resolution_x / scene.render.resolution_y
    width = 2*max(max(abs(p.x), aspect*abs(p.y)) for p in local)
    cam.location = center + direction*width*2
    cam.data.ortho_scale = width*1.11
    cam.data.clip_start = width/1000
    cam.data.clip_end = width*6


def build(model, filepath):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = model["world_id"] + "_main"
    scene["world_id"] = model["world_id"]
    scene["summary"] = json.dumps(model["summary"])
    scene.unit_settings.system = 'METRIC'
    for name, rgb in PALETTE.items():
        material(name, rgb)
    timeline = model.get("timeline", {})
    scene.frame_start = timeline.get("start", 1)
    scene.frame_end = timeline.get("end", 240)
    scene.render.fps, scene.render.fps_base = timeline.get("fps", (24,1))
    size = model.get("tile_size", 1000)
    scale = size/(5*W)
    groups, tiles = {}, {}
    for tile in model["tiles"]:
        group = bpy.data.collections.new(tile["id"])
        scene.collection.children.link(group)
        groups[tile["id"]] = group
        tiles[tile["id"]] = tile["xy"]
    plots = {(q["tile"], q["index"]):q for q in model.get("plots", [])}
    streets = {(q["tile"], q["index"]):q for q in model.get("streets", [])}
    people = defaultdict(list)
    for r, m in zip(model.get("residents", []), model.get("motion", [])):
        people[(r["tile"],r["index"])].append((r,m))
    xbounds, ybounds = [], []
    height = 0
    for home in model["buildings"]:
        name, idx = home["tile"], home["index"]
        group = groups[name]
        tx, ty = tiles[name]
        plot = plots.get((name,idx))
        if plot:
            x, y = plot["center"]
        else:
            x = (tx+(idx%5+.5)/5)*size
            y = (ty+(idx//5+.5)/2)*size
        xbounds.extend((x-size/10,x+size/10))
        ybounds.extend((y-size/4,y+size/4))
        center = (x,y,0)
        rng = random.Random(f"{model.get('seed',42)}:{home['id']}")
        house, h = villa(home["facade"], idx, rng)
        height = max(height,h)
        obj = house.finish(home["id"],group,center,scale,.045)
        obj["b3d_id"], obj["facade"] = home["id"], home["facade"]
        street = streets.get((name,idx), {}).get("id",f"{name}-road-{idx}")
        street_obj = block(idx,rng).finish(street,group,center,scale)
        street_obj["b3d_id"] = street
        pedestrians(people[(name,idx)], group, center, scale, scene, street)
    if not xbounds:
        xbounds, ybounds = [0,size], [0,size]
    xmin,xmax,ymin,ymax = min(xbounds),max(xbounds),min(ybounds),max(ybounds)
    span = max(xmax-xmin,ymax-ymin)
    scene["b3d_bounds"] = (xmin,xmax,ymin,ymax,-2*scale,height*scale)
    backdrop = Parts()
    backdrop.box(0,0,-.5,12,12,1,"sky")
    backdrop.finish("Studio",scene.collection,((xmin+xmax)/2,(ymin+ymax)/2,-2.18*scale),span)
    scene.world = bpy.data.worlds.new("Daylight")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (.78,.88,1,1)
    bg.inputs["Strength"].default_value = .84
    sun = bpy.data.lights.new("Sun",'SUN')
    sun.energy, sun.angle = 4.0, math.radians(8)
    sun.color = (1,.86,.69)
    light = bpy.data.objects.new("Sun",sun)
    scene.collection.objects.link(light)
    elevation = math.radians(model["sun_angle"])
    ray = Vector((.77*math.cos(elevation), .638*math.cos(elevation), -math.sin(elevation)))
    light.rotation_euler = ray.to_track_quat('-Z','Y').to_euler()
    light.location = (xmin,ymin,span)
    camera = bpy.data.objects.new("Camera",bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    camera.data.type = 'ORTHO'
    scene.camera = camera
    scene.render.resolution_x,scene.render.resolution_y = 1280,880
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 5
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 3
    scene.cycles.seed = 42
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    scene.frame_set(scene.frame_start)
    frame_camera(scene,"perspective")
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                view = area.spaces.active
                view.clip_end = span*12
                view.region_3d.view_perspective = 'CAMERA'
                view.shading.color_type = 'MATERIAL'
                view.overlay.show_overlays = False
    bpy.ops.wm.save_as_mainfile(filepath=filepath,compress=True)


if __name__ == "__main__":
    op, src, arg = sys.argv[sys.argv.index("--")+1:]
    if op == "build":
        build(json.loads(Path(src).read_text(encoding="utf-8-sig")), arg)
    elif op == "capture":
        scene = bpy.context.scene
        frame_camera(scene,arg)
        scene.render.filepath = src
        bpy.ops.render.render(write_still=True)
    else:
        raise ValueError(op)
