"""使用候選建置的原生道路頂點，建立海角公路與燈塔微縮模型。"""

import json
from math import atan2, cos, pi, sin, tau
from pathlib import Path
from random import Random
import sys

import bpy
import bmesh
from mathutils import Vector


out = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
out.mkdir(parents=True, exist_ok=True)
if any((out / name).exists() for name in ("road.blend", "preview.png", "scenic.json")):
    raise FileExistsError("輸出位置已有交付檔，請改用新目錄")
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
scene = bpy.context.scene
rng = Random(15)
uniform = rng.uniform
palette = {}


def layer(name):
    global group
    group = bpy.data.collections.new(name)
    scene.collection.children.link(group)


def paint(ob, color):
    if color not in palette:
        mat = bpy.data.materials.new(color)
        mat.use_nodes = True
        shader = mat.node_tree.nodes.get("Principled BSDF")
        mat.diffuse_color = tuple((n / 255) ** 2.2 for n in bytes.fromhex(color)) + (1,)
        shader.inputs["Base Color"].default_value = mat.diffuse_color
        shader.inputs["Roughness"].default_value = .52
        if color == "FFDF74":
            shader.inputs["Emission Color"].default_value = mat.diffuse_color
            shader.inputs["Emission Strength"].default_value = 2.2
        palette[color] = mat
    ob.data.materials.clear()
    ob.data.materials.append(palette[color])
    return ob


def obj(name, pos, verts, faces, color, bevel=0, yaw=0):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.update()
    ob = bpy.data.objects.new(name, data)
    group.objects.link(ob)
    ob.location = pos
    ob.rotation_euler.z = yaw
    if bevel:
        mod = ob.modifiers.new("Round edges", "BEVEL")
        mod.width, mod.segments = bevel, 3
        mod.harden_normals = True
    return paint(ob, color)


def ring(name, pos, low, high, color, bevel=0, yaw=0):
    n = len(low)
    faces = [tuple(reversed(range(n))), tuple(range(n, n * 2))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, j + n, i + n))
    return obj(name, pos, low + high, faces, color, bevel, yaw)


def box(name, pos, size, color, bevel=0, yaw=0):
    x, y, z = (v * .5 for v in size)
    points = [(x, y), (-x, y), (-x, -y), (x, -y)]
    return ring(name, pos, [(a, b, -z) for a, b in points],
                [(a, b, z) for a, b in points], color, bevel, yaw)


def drum(name, pos, r, h, color, top=None, n=32, bevel=0):
    def points(rad, z):
        return [(rad * cos(tau * i/n), rad * sin(tau * i/n), z) for i in range(n)]
    return ring(name, pos, points(r, -h/2), points(top if top else r, h/2),
                color, bevel)


def rail(name, points, radius, color):
    data = bpy.data.curves.new(name, "CURVE")
    data.dimensions = "3D"
    data.bevel_depth, data.bevel_resolution = radius, 2
    line = data.splines.new("POLY")
    line.points.add(len(points)-1)
    for dot, co in zip(line.points, points):
        dot.co = (*co, 1)
    ob = bpy.data.objects.new(name, data)
    group.objects.link(ob)
    return paint(ob, color)


bm = bmesh.new()
bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1)
rock_shape = [tuple(v.co) for v in bm.verts]
bm.verts.index_update()
rock_faces = [tuple(v.index for v in f.verts) for f in bm.faces]
bm.free()


def rock(name, pos, size, color):
    verts = [tuple(a*b*uniform(.90, 1.10) for a, b in zip(size, xyz)) for xyz in rock_shape]
    return obj(name, pos, verts, rock_faces, color, yaw=uniform(0, tau))


ivory, gold, red, navy, glass = "FFF4D9", "FFC136", "DE3828", "173653", "285677"
layer("01 · Native road")
width, length, bend, n = 3.2, 24., 3.3, 160
if bpy.ops.mesh.b3d_road(width=width, length=length, segments=n, bend=bend) != {"FINISHED"}:
    raise RuntimeError("原生道路算子失敗")
road = bpy.context.active_object
if road is None or road.type != "MESH":
    raise RuntimeError("道路網格不存在")
for collection in list(road.users_collection):
    collection.objects.unlink(road)
group.objects.link(road)
paint(road, "36475D")
vertices = [list(v.co) for v in road.data.vertices]
if len(vertices) != 2*(n+1) or len(road.data.polygons) != n:
    raise RuntimeError("原生道路的頂點或面數量有誤")
rows = [(Vector(a), Vector(b)) for a, b in zip(vertices[::2], vertices[1::2])]
centers = [(a+b)/2 for a, b in rows]
err = max(abs(p.x - bend*sin(tau*i/n)) for i, p in enumerate(centers))
werr = max(abs((b-a).length-width) for a, b in rows)
if max(err, werr) > .00001:
    raise RuntimeError(f"候選道路輸出不符，中心線誤差 {err}，寬度誤差 {werr}")
road["operator"] = "mesh.b3d_road"
road["bend"] = bend
road["segments"] = n
road["width"] = width
road["length"] = length
road.modifiers.new("Pavement", "SOLIDIFY").thickness = .12


def path(t, x=0, z=0):
    """以原生中心線為唯一資料源，線性補點。"""
    a = max(0., min(n, t*n/length))
    i = min(int(a), n-1)
    p = centers[i].lerp(centers[i+1], a-i)
    return (p.x+x, p.y, z)


def strip(name, lo, hi, x, size, z, color):
    pts = [path(yy, x+side*size/2, z)
           for yy in [lo, *(v.y for v in centers if lo < v.y < hi), hi] for side in (-1, 1)]
    faces = [(i, i+1, i+3, i+2) for i in range(0, len(pts)-2, 2)]
    return obj(name, (0, 0, 0), pts, faces, color)


for side in (-1, 1):
    strip("Fog line", 0, length, 1.46*side, .066, .009, ivory)
    strip("Gravel verge", 0, length, 1.8*side, .4, -.015, "D4B986")
for j in range(24):
    strip("Center stripe", j+.16, j+.79, 0, .094, .012, gold)
for lo, hi in [(0, 12.3), (13.5, 23.9)]:
    for j in range(1+int((hi-lo)/.68)):
        box("Fence post", path(lo+j*.68, 1.83, .174), (.095,.095,.44), "A56B48", .015)
    for z in (.17,.345):
        rail("Coast rail", [path(lo+(hi-lo)*i/96, 1.83, z) for i in range(97)], .035, ivory)

layer("02 · Cape")
box("Plinth", (1, 12, -2.65), (19, 24, .62), "174662", .15)
box("Tide", (1, 12, -2.10), (18.98, 23.98, .54), "13BFC5", .09)
box("Bedrock", (-4.25, 12, -1.05), (8.5, 24, 1.85), "D89D69")
box("Meadow", (-4.25, 12, -.0825), (8.5, 24, .085), "98BE51")


def bank(y):
    return 4.75+1.25*sin(tau*y/length)+.43*sin(y*1.3)+.32*cos(y*.72)


# 每一個濱海斷面共用同一條海岸線，避免道路與陸地縫隙。
for i in range(60):
    a, b = i*.4, (i+1)*.4
    x0, x1 = bank(a), bank(b)
    for z0, z1, color in ((-2.1, -.14, "D89D69"), (-.14, -.04, "98BE51")):
        outline = [(0,a),(x0,a),(x1,b),(0,b)]
        ring("Headland", (0,0,0), [(x,y,z0) for x,y in outline],
             [(x,y,z1) for x,y in outline], color)
    rock("Cliff", (x0-.06, a+.14, -1.1), (uniform(.64,1.08),.74,uniform(.85,1.16)),
         rng.choice(["B97451","E7B081","D38F58","C3875C"]))
    if i%2 == 0:
        rock("Surf rock", (x0+uniform(.5,1.88), a+.21, -1.94),
             (uniform(.38,.86), .54, uniform(.31, .89)), rng.choice(["806455","A57C64","936454"]))
for _ in range(123):
    y = uniform(.55,23.45)
    x = uniform(bank(y)+.69,10.3)
    box("Shimmer", (x,y,-1.823), (uniform(.026,.072),uniform(.18,.74),.016),
        rng.choice(["D0FFF5","7EEDD9","73DFDB","26CCC7"]), .006)
box("Seamless backdrop", (0,12,-3.03), (300,300,.1), "A1DFED")

layer("03 · Light station")
tx, ty = 1.63, 17.8


def tower(z, r, h, color, top=None, bevel=.025):
    return drum("Lantern", (tx, ty, z), r,h,color,top,48,bevel)


tower(.03,1.78,.16,"DDB681")
tower(.16,1.5,.23,navy)
tower(.39,1.37,.27,ivory)
for i in range(5):
    tower(1.02+i*1.04,1.26-i*.095,1.04,red if i%2==0 else ivory,1.165-i*.095,.008)
tower(5.8,.84,.28,ivory,1.19)
tower(6.,1.34,.18,navy)
tower(6.16,.79,.22,red)
tower(6.75,.51,1.12,"FFDF74")
for i in range(20):
    u = tau*i/20
    drum("Railing", (tx+1.26*cos(u),ty+1.26*sin(u),6.37),.025,.64,navy,n=8)
for i in range(8):
    u = tau*i/8
    drum("Lantern post",(tx+.66*cos(u),ty+.66*sin(u),6.75),.06,1.22,navy,n=10)
for z in (6.32,6.69):
    rail("Gallery", [(tx+1.26*cos(i*tau/48),ty+1.26*sin(i*tau/48),z) for i in range(49)],.038,navy)
tower(7.37,.88,.15,navy)
tower(7.77,.93,.66,red,.13)
tower(8.25,.055,.41,navy)
tower(8.45,.105,.145,gold)
for i in range(3):
    radius = 1.13-.18*i
    for angle in (-.6, .73, -1.95):
        p = (tx+radius*cos(angle),ty+radius*sin(angle),1.88+1.5*i)
        box("Window trim", p, (.16,.43,.64),navy,.055,angle)
        box("Window", (p[0]+.09*cos(angle),p[1]+.09*sin(angle),p[2]), (.06,.30,.50),glass,.02,angle)
for x, z, size, color in [(1.24,.88,(.12,.67,1.32),ivory),(1.31,.86,(.12,.54,1.26),navy)]:
    box("Entrance",(tx+x,ty,z),size,color,.04)
for i in range(3):
    box("Steps",(tx+1.51+.16*i,ty,.095-.052*i),(.27,.86,.16),"D7B99A",.025)


def cottage(x,y):
    box("Keeper's house",(x,y,.72),(1.9,2.45,1.53),ivory,.05)
    for sign in (-1,1):
        roof = box("Gable",(x+sign*.56,y,1.72),(1.32,2.83,.18),red,.038)
        roof.rotation_euler.y = sign*.52
    box("Ridge",(x,y,2.045),(.19,2.87,.19),"B33525",.036)
    for side in (-1,1):
        points = [(x-1,y+side*1.225,1.42),(x+1,y+side*1.225,1.42),(x,y+side*1.225,2.025)]
        obj("Gable wall",(0,0,0),points,[(0,1,2)],ivory)
    box("Chimney",(x+.47,y+.62,2.),(.32,.38,1.15),ivory,.04)
    box("Chimney cap",(x+.47,y+.62,2.58),(.41,.49,.12),navy,.015)
    for offset in (-.75,.75):
        box("Pane",(x+.97,y+offset,.85),(.08,.56,.53),glass,.02)
        box("Mullion",(x+1.015,y+offset,.85),(.04,.042,.53),ivory)
        box("Sill",(x+1.02,y+offset,.56),(.15,.62,.083),red)
    box("Front door",(x+.97,y,.5),(.08,.47,1.05),navy,.02)
    box("Pane",(x,y-1.24,.84),(.73,.07,.69),glass,.02)
    box("Mullion",(x,y-1.28,.84),(.045,.05,.69),ivory)


cottage(1.57,14.45)
layer("04 · Coastal pines")
for j in range(17):
    x, y = uniform(-7.48,-6.36), uniform(.9,22.9)
    if y > 20.1:
        continue
    rock("Hillside",(x,y,-.23),(uniform(.78,1.45),uniform(1.,2.1),uniform(1.2,3.1)),
         rng.choice(["60975C","628C57","A4B958","90B358"]))


def pine(x,y,h):
    drum("Cedar trunk",(x,y,.18*h),.066*h,.48*h,"824229",n=8)
    green = rng.choice([("126054","1F8272"),("226658","468758"),("4D8C40","7BA541")])
    for i in range(3):
        drum("Evergreen",(x,y,h*(.38+i*.19)), h*(.27-.046*i), .48*h,green[i>0],.021,n=11)


for i in range(47):
    y = uniform(.67,23.33)
    x = uniform(-7.86, path(y,-3.13)[0])
    if y > 20.1:
        continue
    pine(x,y,uniform(1.3,3.65))
for x,y,h in [(1.45,21.,1.8),(.5,20.7,1.35),(1.54,22.7,1.6),(-.12,16.09,1.8)]:
    pine(x,y,h)
for _ in range(108):
    y = uniform(.42,23.58)
    x = uniform(-7.75,bank(y)-.4)
    if abs(x-path(y)[0])<2.47 or (12<y<20 and x>-.42):
        continue
    s = uniform(.27,.68)
    rock("Scrub",(x,y,.06),(s,s*.85,s),rng.choice(["97C441","729F2B","348C4C","477E46"]))
    if rng.random()<.48:
        for j in range(3):
            rock("Flowers",(x+uniform(-.15,.15),y+s*.9+uniform(-.16,.16),.13),(.12,.13,.18),gold)

layer("05 · Touring")


def car(y,side,color,van=False):
    x = path(y,.76*side)[0]
    angle = atan2(path(y-.1)[0]-path(y+.1)[0],.2)+(pi if side<0 else 0)
    def loc(a,b,z):
        return x+a*cos(angle)-b*sin(angle),y+a*sin(angle)+b*cos(angle),z
    def part(a,b,z,size,mat,bev=.018):
        box("Camper" if van else "Tourer",loc(a,b,z),size,mat,bev,angle)
    l = 1.77 if van else 1.5
    part(0,0,.37,(.82,l,.43),color,.115)
    part(0,0,.21,(.83,l+.03,.105),ivory,.043)
    top = .89 if van else .746
    cabin = 1.61 if van else .89
    offset = 0 if van else -.08
    part(0,offset,(top+.43)*.5,(.736,cabin,top-.43),glass,.1)
    part(0,offset,top,(.74,cabin,.136),ivory if van else color,.063)
    for a in (-1,1):
        for b in (-1,1):
            for off,r,mat in ((.415,.159,navy),(.48,.085,ivory)):
                wheel = drum("Wheel",loc(off*a,l*.306*b,.166),r,.12 if r>.1 else .026,mat,n=20,bevel=.01)
                wheel.rotation_euler = (0,pi/2,angle)
            part(.24*a,b*l*.5,.408,(.158,.046,.11), "FFDF74" if b>0 else "B13B24",.02)
        for offset2 in ((-.52,-.12,.31,.59) if van else (-.07,)):
            part(.365*a,offset2,.67 if van else .60,(.039,.048,.36 if van else .24),ivory if van else color)
    if van:
        for sign in (-1,1):
            part(0,.54*sign,1.,(.69,.062,.077),navy)
        part(0,0,1.078,(.31,1.69,.105),gold,.05)
        part(0,0,1.138,(.055,1.52,.019),ivory)


car(6,1,"F35328",True)
car(17.76,-1,"FFA013")
car(10.12,-1,"4DD9CD")
car(2.05,-1,"BC3146")
car(21.54,1,"EC5247",True)

layer("06 · Bay")
for x,y,s in [(8.,14.85,1.),(8.57,8.0,.65)]:
    drum("Buoy",(x,y,-1.68),.34*s,.32*s,red,.2*s,n=16)
    drum("Buoy",(x,y,-1.68+.27*s),.145*s,.25*s,ivory,n=16)
    drum("Buoy",(x,y,-1.68+.5*s),.1*s,.27*s,red,n=16)
for i in range(3):
    x,y,z = -.21+i*.53, 12.45+i*1.48, 8.94+i*.37
    for sign in (-1,1):
        rail("Tern",[(x,y,z),(x+.07,y+.21*sign,z+.16),(x+.22,y+.45*sign,z+.10)],.043,ivory)

layer("07 · Studio")
target = Vector((.7,12,.64))


def aim(ob, location):
    ob.location = location
    ob.rotation_euler = (target-Vector(location)).to_track_quat("-Z","Y").to_euler()
    group.objects.link(ob)


scene.camera = bpy.data.objects.new("Camera",bpy.data.cameras.new("Orthographic"))
scene.camera.data.type = "ORTHO"
scene.camera.data.ortho_scale = 34.
aim(scene.camera,target+Vector((34,-17,25)))
sun = bpy.data.lights.new("Golden hour","SUN")
sun.energy,sun.angle,sun.color = 3.25,.19,(1.,.85,.66)
aim(bpy.data.objects.new("Sun",sun),(8,-8,24))
soft = bpy.data.lights.new("Skylight","AREA")
soft.energy,soft.shape,soft.size = 2600,"DISK",16.
aim(bpy.data.objects.new("Skylight",soft),(-8,17,21))
scene.world.use_nodes = True
bg = scene.world.node_tree.nodes["Background"]
bg.inputs[0].default_value = (.61,.8,1,1)
bg.inputs[1].default_value = .74
scene.render.engine = "CYCLES"
scene.render.resolution_x,scene.render.resolution_y = 1600,1200
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = "//preview.png"
scene.cycles.samples = 48
scene.cycles.max_bounces = 5
scene.cycles.use_denoising = True
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == "VIEW_3D":
            view = area.spaces.active
            view.region_3d.view_perspective = "CAMERA"
            view.overlay.show_overlays = False
            view.shading.color_type = "MATERIAL"
bpy.ops.wm.save_as_mainfile(filepath=str(out/"road.blend"), compress=True)
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.refresh_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "OPTIX"
    if any(dev.use for dev in prefs.devices):
        scene.cycles.device = "GPU"
except (RuntimeError, TypeError):
    pass
if scene.cycles.device == "CPU":
    scene.cycles.samples = 16
bpy.ops.render.render(write_still=True)
(out/"scenic.json").write_text(json.dumps({
    "operator": "mesh.b3d_road", "blender_version": bpy.app.version_string, "objects": len(scene.objects),
    "bend_gain": road.get("b3d_bend_gain"),
    "width": width, "length": length, "segments": n, "bend": bend, "vertex_count": len(vertices),
    "face_count": len(road.data.polygons), "max_centerline_error": err, "max_width_error": werr,
    "max_shift": max(p.x for p in centers), "min_shift": min(p.x for p in centers),
    "vertices": vertices,
}, indent=2),encoding="utf-8")
