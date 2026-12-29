"""M5 攜出範例，以一般 CLI 步驟製作三件包裹。尺寸為公尺。"""


def parcels():
    steps = []

    def add(operation, **params):
        steps.append({"operation": operation, "parameters": params})

    colors = {"Ivory": "#FFF5D9", "Ink": "#103045", "Sea": "#058B8B",
              "Coral": "#F45A40", "Honey": "#F9AA32", "Ice": "#9CCBCB",
              "Gold": "#EBA436", "Sky": "#DBEAD9", "Seam": "#803B23"}
    for material, color in colors.items():
        add("material.create", name=material, color=color,
            metallic=0.65 if material == "Gold" else 0., roughness=0.36)

    def shape(name, color, x, y, z, w, d, h, edge=0., disc=False):
        position = dict(name=name, location=[x, y, z])
        if disc:
            add("mesh.cylinder", **position, radius=w, depth=h, segments=96)
        else:
            add("mesh.cube", **position, dimensions=[w, d, h])
        if edge:
            add("mesh.bevel", name=name, width=edge, segments=4)
        add("material.assign", name=name, material=color)

    shape("Floor", "Ice", 0, 0, -0.35, 100, 100, 0.1)
    for label, color, width, height, base in [
            ("Foot", "Ink", 2.63, .11, -.24), ("Trim", "Gold", 2.64, .05, -.17),
            ("Tray", "Ivory", 2.78, .17, -.085)]:
        shape(label, color, 0, 0, base, width, 0, height, .018, True)

    def box(label, color, tape, x, y, w, d, h):
        shape(label, color, x, y, h / 2, w, d, h, min(w, h) * .046)
        shape(label+"Seam", "Ink", x, y, h+.002, w*.94, .014, .004)
        shape(label+"Top", tape, x, y, h+.007, w*.18, d-.045, .018, .006)
        for side in [-1, 1]:
            shape(label+str(side), tape, x, y+side*d/2, h/2, w*.18, .012, h-.045, .005)
        front = y - d/2
        shape(label+"Paper", "Ivory", x-.28*w, front-.005, .60*h, .29*w, .014, .33*h, .005)
        for i, length in enumerate([.18, .22, .12]):
            shape(label+"Row"+str(i), "Ink", x+(-.39+length/2)*w, front-.014,
                  (.705-i*.045)*h, length*w, .004, .015*h)
        for i, width in enumerate([1, 1, 2, 3, 1, 2, 1, 3, 1, 2]):
            shape(label+"Bar"+str(i), "Ink", x+(-.39+i*.023)*w, front-.014,
                  .525*h, width*.005*w, .004, .087*h)
        # 側邊兩支向上箭頭，面朝 +X。
        for i, offset in enumerate([-.075, .075]):
            mid = y+offset*d
            shape(label+"Arrow"+str(i), "Ink", x+w/2+.002, mid, .33*h, .006, .032*d, .14*h)
            add("mesh.data", name=label+"Tip"+str(i),
                vertices=[[x+w/2+.005, mid+dy*d, dz*h] for dy, dz in [(-.065, .394), (.065, .394), (0, .49)]],
                faces=[[0, 1, 2]])
            add("material.assign", name=label+"Tip"+str(i), material="Ink")
        shape(label+"Rule", "Ink", x+w/2+.002, y, .22*h, .006, .30*d, .025*h)

    box("Parcel", "Sea", "Honey", -.79, .51, 1.86, 1.86, 1.86)
    box("Cargo", "Honey", "Coral", 1.05, .38, 1.46, 1.64, 1.20)
    box("Express", "Coral", "Ivory", -.06, -1.15, 1.7, 1.14, .75)
    add("camera.create", name="Hero", type="ORTHO", ortho_scale=7.2,
        location=[5., -9., 5.7], target=[0, 0, .62])
    add("world.background", color="#E6F5FF", strength=.46)
    for name, location, color, energy, size in [
            ("Key", [-3, -5, 7], "#FFF3E8", 950, 4.3),
            ("Fill", [6, -1, 4], "#DAF4FF", 420, 4),
            ("Rim", [1, 4, 6], "#FFF3E1", 700, 3.8)]:
        add("light.create", name=name, type="AREA", location=location, color=color,
            target=[0, 0, .65], energy=energy, size=size)
    add("render.image", angle="camera", width=1080, height=810, samples=12)
    return steps
