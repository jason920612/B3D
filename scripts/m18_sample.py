"""產生可重建、內嵌網格的 M18 燈塔示範。"""
from base64 import b64encode
import json
from math import sin, cos, pi
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d.m8_exchange import export_asset, import_asset


def make(street=False):
    colors = {"chalk":[.9,.84,.68], "coral":[.76,.094,.047], "ink":[.033,.075,.09],
              "amber":[1,.59,.13], "grass":[.09,.32,.22], "rock":[.13,.16,.20], "sea":[.036,.29,.42]}
    scene = dict(nodes={},meshes={},materials={},textures={})
    for key, color in colors.items():
        scene["materials"][key] = dict(base_color=color+[1.],metallic=.15,roughness=.47,texture=None)

    def part(name, color, xyz, size, sides=4, taper=1):
        x,y,z = xyz
        a,b,h = size
        r = 2**-.5 if sides == 4 else 1
        verts = []
        faces = []
        for level,scale in enumerate((1,taper)):
            for i in range(sides):
                angle = (i+.5)*2*pi/sides
                verts.append([a*scale*cos(angle)/r,b*scale*sin(angle)/r,h*level])
        for i in range(sides):
            j=(i+1)%sides
            faces.extend([i,j,j+sides, i,j+sides,i+sides])
        for i in range(1,sides-1):
            faces.extend([0,i+1,i, sides,sides+i,sides+i+1])
        scene["meshes"][name] = dict(positions=verts,indices=faces,slots=[0]*(len(faces)//3))
        scene["nodes"][name] = dict(name=name,mesh=name,parent=None,materials=[color],visible=True,
            matrix=[1,0,0,x,0,1,0,y,0,0,1,z,0,0,0,1],components={},source={})

    if street:
        # 路燈原點位於發光罩中心，整組燈柱以此為父節點。
        scene["materials"]["amber"]["base_color"]=[1,.5,.1,1]
        part("street_lamp","amber",(-10,29,2.6),(.28,.28,.54),8,.88)
        for xyz in scene["meshes"]["street_lamp"]["positions"]:
            xyz[2]-=.27
        part("lamp-base","ink",(0,0,-2.6),(.24,.24,.15),12,.78)
        part("lamp-socket","coral",(0,0,-2.45),(.17,.17,.28),12,.64)
        part("lamp-post","ink",(0,0,-2.17),(.085,.085,1.78),12,.7)
        part("lamp-ring","coral",(0,0,-.43),(.13,.13,.09),12)
        part("lamp-tray","ink",(0,0,-.35),(.23,.23,.1),8,1.34)
        part("lamp-cap","ink",(0,0,.26),(.36,.36,.21),8,.19)
        part("lamp-finial","coral",(0,0,.47),(.07,.07,.1),8,.15)
        for n in range(4):
            a=pi/4+pi*n/2
            part("lamp-bar-"+str(n),"ink",(.265*cos(a),.265*sin(a),-.26),(.018,.018,.54),6)
        for name,node in scene["nodes"].items():
            if name!="street_lamp":
                node["parent"]="street_lamp"
        return scene

    part("harbor","sea",(0,0,-1.4),(12,12,.12),24)
    part("island","rock",(0,0,-1.3),(8,6,1.1),11,.85)
    part("grass","grass",(0,0,-.2),(6.85,5.15,.2),11,.96)
    part("walk","chalk",(0,-3.1,.01),(.85,1.55,.065))
    part("tower","chalk",(0,0,0),(2,2,3.8),16,.87)
    part("stripe","coral",(0,0,3.8),(1.74,1.74,1.6),16,.92)
    part("crown","chalk",(0,0,5.4),(1.6,1.6,1.4),16,.93)
    part("gallery","ink",(0,0,6.8),(1.98,1.98,.22),16)
    part("lantern","amber",(0,0,7.02),(1.15,1.15,1.2),12)
    part("roof","coral",(0,0,8.22),(1.46,1.46,.98),12,.06)
    part("door","ink",(0,-1.9,.07),(.54,.14,2.22))
    part("handle","amber",(.35,-2.06,1.15),(.055,.045,.12))
    for i in range(8):
        angle = i*pi/4
        part("post-"+str(i),"ink",(1.15*cos(angle),1.15*sin(angle),7.02),(.055,.055,1.2))
    for i in range(3):
        part("step-"+str(i),"rock",(-3.2+i*.6,1+i*.3,0),(.5,.8,.65+i*.16),6,.6)
    return scene


def game_door():
    src=make()
    door=src["nodes"]["door"]
    door.update(name="tower_door",mesh="tower_door",
                matrix=[1,0,0,605,0,1,0,32,0,0,1,1.8,0,0,0,1])
    mesh=src["meshes"]["door"]
    mesh["positions"]=[[.08 if x>0 else -.08,1.1 if y>0 else -1.1,1.2 if z>0 else -1.2]
                       for x,y,z in mesh["positions"]]
    return dict(nodes={"tower_door":door},meshes={"tower_door":mesh},
                materials={"ink":src["materials"]["ink"]},textures={})


def write(dest,scene):
    if dest.exists():
        raise FileExistsError(dest)
    if dest.with_suffix(".bin").exists():
        raise FileExistsError(dest.with_suffix(".bin"))
    export_asset(scene,dest,{})
    raw = json.loads(dest.read_text(encoding="utf8"))
    if "street_lamp" in scene["nodes"]:
        key="KHR_lights_punctual"
        raw["extensionsUsed"]=[key]
        raw["extensions"]={key:{"lights":[dict(type="point",color=[1,.5,.1],intensity=120)]}}
        lamp=next(node for node in raw["nodes"] if node["name"]=="street_lamp")
        lamp["extensions"]={key:{"light":0}}
    binary = dest.with_suffix(".bin")
    assert raw["buffers"][0]["uri"] == binary.name
    raw["buffers"][0]["uri"] = "data:application/octet-stream;base64," + b64encode(binary.read_bytes()).decode()
    dest.write_text(json.dumps(raw,indent=2),encoding="utf8")
    binary.unlink()
    loaded = import_asset(dest,{"format":"gltf","allow_loss":"street_lamp" in scene["nodes"]})
    assert set(loaded["nodes"])==set(scene["nodes"])
    print(dest)


if __name__ == "__main__":
    write(Path(sys.argv[1]),game_door() if "--door" in sys.argv else make("--lamp" in sys.argv))
