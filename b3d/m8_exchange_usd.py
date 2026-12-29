"""OpenUSD 靜態 stage 交換。先鎖定引用，再以 session layer 選變體。"""
import base64

from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils

from . import B3DError
from .m8_exchange import IDENTITY, Y_TO_Z, loss, matrix, transpose, vector


def preflight(src, path, chain=(), visited=None):
    visited = visited if visited is not None else set()
    if path in chain:
        raise B3DError("INVALID_ARGUMENT", "USD 引用循環。", {"chain": list(map(str, (*chain, path)))})
    if path in visited:
        return
    visited.add(path)
    chain = (*chain, path)
    for group in UsdUtils.ExtractExternalReferences(str(path)):
        for ref in group:
            src.read(ref, path, list(map(str, chain)))
            child = (path.parent / ref).resolve()
            if child.suffix.lower() in (".usd", ".usda", ".usdc"):
                preflight(src, child, chain, visited)


def read_material(src, mat, time):
    prim = mat.GetPrim()
    uid = prim.GetCustomDataByKey("b3d_id") or str(prim.GetPath())
    if uid in src.asset["materials"]:
        return uid
    shader, _, _ = mat.ComputeSurfaceSource()
    result = dict(base_color=[1, 1, 1, 1], texture=None, roughness=0.5, metallic=0)
    if not shader or shader.GetIdAttr().Get(time) != "UsdPreviewSurface":
        loss(src.asset, src.params, uid, "surface")
    else:
        for name, field, space in [("diffuseColor", "base_color", "sRGB"), ("roughness", "roughness", "linear"),
                                   ("metallic", "metallic", "linear"), ("emissiveColor", "emissive", "sRGB"),
                                   ("normal", "normal", "linear")]:
            inp = shader.GetInput(name)
            if not inp:
                continue
            if inp.HasConnectedSource():
                parent, channel, _ = inp.GetConnectedSource()
                tex = UsdShade.Shader(parent.GetPrim())
                if tex.GetIdAttr().Get(time) != "UsdUVTexture":
                    loss(src.asset, src.params, uid, name + ".graph")
                    continue
                file = tex.GetInput("file").Get(time)
                raw = src.read(file.resolvedPath or file.path)
                tex_id = src.texture(raw, space)
                key = "texture" if field == "base_color" else field + "_texture"
                if field in ("metallic", "roughness") and channel == ("b" if field == "metallic" else "g"):
                    key = "metallic_roughness_texture"
                if key in result and result[key] and result[key] != tex_id:
                    loss(src.asset, src.params, uid, name + ".channel")
                result[key] = tex_id
                scale = tex.GetInput("scale")
                if scale and field == "base_color":
                    result[field] = list(scale.Get(time))
            else:
                value = inp.Get(time)
                if field == "base_color":
                    result[field] = list(value) + [1]
                elif field in ("emissive", "normal"):
                    result[field] = list(value)
                else:
                    result[field] = value
        opacity = shader.GetInput("opacity")
        if opacity and (opacity.HasConnectedSource() or opacity.Get(time) != 1):
            loss(src.asset, src.params, uid, "opacity")
    src.asset["materials"][uid] = result
    return uid


def sample(values, interp, face, corner, index):
    if not values:
        return None
    j = {"vertex": index, "varying": index, "faceVarying": corner, "uniform": face, "constant": 0}[interp]
    if j < 0 or j >= len(values):
        raise ValueError("primvar index")
    return values[j]


def read_mesh(src, prim, time, basis, unit):
    m = UsdGeom.Mesh(prim)
    points = m.GetPointsAttr().Get(time)
    counts = m.GetFaceVertexCountsAttr().Get(time)
    indices = m.GetFaceVertexIndicesAttr().Get(time)
    if sum(counts) != len(indices) or any(n != 3 for n in counts):
        raise B3DError("CAPABILITY_UNAVAILABLE", "USD 需要已三角化的靜態網格。", {"path": str(prim.GetPath())})
    if m.GetSubdivisionSchemeAttr().Get(time) != "none":
        loss(src.asset, src.params, str(prim.GetPath()), "subdivision")
    api = UsdGeom.PrimvarsAPI(prim)
    st = api.FindPrimvarWithInheritance("st")
    uv = st.ComputeFlattened(time) if st else []
    normal = api.GetPrimvar("normals")
    normals = normal.ComputeFlattened(time) if normal else m.GetNormalsAttr().Get(time)
    normal_mode = normal.GetInterpolation() if normal else m.GetNormalsInterpolation()
    out = dict(positions=[], normals=[], uv=[], indices=[], slots=[0] * len(counts))
    left = m.GetOrientationAttr().Get(time) == "leftHanded"
    seen = {}
    for f in range(len(counts)):
        for j in ((0, 2, 1) if left else (0, 1, 2)):
            corner = f * 3 + j
            i = indices[corner]
            if not 0 <= i < len(points):
                raise ValueError("faceVertexIndices")
            n = sample(normals, normal_mode, f, corner, i)
            t = sample(uv, st.GetInterpolation(), f, corner, i) if uv else None
            key = i, tuple(n) if n is not None else None, tuple(t) if t is not None else None
            if key not in seen:
                seen[key] = len(seen)
                out["positions"].append(vector(basis, points[i], unit))
                if n is not None:
                    out["normals"].append(vector(basis, n))
                if t is not None:
                    out["uv"].append(list(t))
            out["indices"].append(seen[key])
    bindings = UsdShade.MaterialBindingAPI(prim)
    mat, _ = bindings.ComputeBoundMaterial()
    mats = [read_material(src, mat, time)] if mat else []
    assigned = set()
    for subset in bindings.GetMaterialBindSubsets():
        mat, _ = UsdShade.MaterialBindingAPI(subset.GetPrim()).ComputeBoundMaterial()
        if not mat:
            raise ValueError("materialBind")
        for i in subset.GetIndicesAttr().Get(time):
            if i in assigned or not 0 <= i < len(counts):
                raise ValueError("materialBind.indices")
            assigned.add(i)
            out["slots"][i] = len(mats)
        mats.append(read_material(src, mat, time))
    uid = prim.GetCustomDataByKey("b3d_mesh") or str(m.GetPointsAttr().GetPropertyStack(time)[0].path)
    meshes = src.asset["meshes"]
    if uid in meshes and meshes[uid] != out:
        uid = str(prim.GetPath())
    meshes[uid] = out
    return uid, mats


def load(src, fmt):
    preflight(src, src.path)
    stage = Usd.Stage.Open(str(src.path))
    stage.SetEditTarget(stage.GetSessionLayer())
    params = src.params
    for path, choices in (params.get("variants") or {}).items():
        prim = stage.GetPrimAtPath(path)
        for name, value in choices.items():
            variants = prim.GetVariantSet(name)
            if value not in variants.GetVariantNames() or not variants.SetVariantSelection(value):
                raise B3DError("INVALID_ARGUMENT", "USD 變體不存在。", {"path": path, "name": name, "value": value})
    if stage.GetCompositionErrors():
        raise B3DError("MISSING_DEPENDENCY", "USD 組合失敗。", {"errors": list(map(str, stage.GetCompositionErrors()))})
    time = Usd.TimeCode(params["frame"]) if params.get("frame") is not None else Usd.TimeCode.Default()
    axis = UsdGeom.GetStageUpAxis(stage)
    basis = Y_TO_Z if axis == "Y" else IDENTITY
    unit = UsdGeom.GetStageMetersPerUnit(stage)
    if unit <= 0:
        raise ValueError("metersPerUnit")
    meta = src.asset["metadata"]
    meta.update(format=fmt, up_axis=axis, meters_per_unit=unit, frame=params.get("frame"),
                default_units=not stage.HasAuthoredMetadata("metersPerUnit"),
                default_axis=not stage.HasAuthoredMetadata("upAxis"),
                payloads=sorted(map(str, stage.GetLoadSet())), variants={},
                layers=sorted(l.realPath for l in stage.GetUsedLayers() if l.realPath),
                usd_version=list(Usd.GetVersion()))
    nodes = src.asset["nodes"]
    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        key = str(prim.GetPath())
        sets = prim.GetVariantSets()
        if sets.GetNames():
            meta["variants"][key] = {name: sets.GetVariantSelection(name) for name in sets.GetNames()}
        xf = UsdGeom.Xformable(prim)
        if not xf:
            continue
        parent = prim.GetParent()
        while parent and str(parent.GetPath()) not in nodes:
            parent = parent.GetParent()
        parent_id = str(parent.GetPath()) if parent and not xf.GetResetXformStack() else None
        transform = transpose([x for row in xf.GetLocalTransformation(time) for x in row])
        mesh, mats = None, []
        if prim.IsA(UsdGeom.Mesh):
            mesh, mats = read_mesh(src, prim, time, basis, unit)
        elif not prim.IsA(UsdGeom.Xform):
            loss(src.asset, params, key, prim.GetTypeName())
        nodes[key] = dict(name=prim.GetDisplayName() or prim.GetName(), parent=parent_id,
                          matrix=matrix(transform, basis, unit), mesh=mesh, materials=mats,
                          visible=UsdGeom.Imageable(prim).ComputeVisibility(time) != "invisible",
                          source=dict(format=fmt, persistent_id=prim.GetCustomDataByKey("b3d_id")), components={})


def write_material(stage, path, uid, m, files):
    types = Sdf.ValueTypeNames
    material = UsdShade.Material.Define(stage, path)
    material.GetPrim().SetCustomDataByKey("b3d_id", uid)
    shader = UsdShade.Shader.Define(stage, path + "/Shader")
    shader.CreateIdAttr("UsdPreviewSurface")
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    shader.CreateInput("roughness", types.Float).Set(m.get("roughness", 1))
    shader.CreateInput("metallic", types.Float).Set(m.get("metallic", 0))
    emission = [x * m.get("emission_strength", 1) for x in m.get("emissive", [0, 0, 0])]
    shader.CreateInput("emissiveColor", types.Color3f).Set(Gf.Vec3f(*emission))
    color = shader.CreateInput("diffuseColor", types.Color3f)
    color.Set(Gf.Vec3f(*m["base_color"][:3]))
    if m.get("texture"):
        reader = UsdShade.Shader.Define(stage, path + "/UV")
        reader.CreateIdAttr("UsdPrimvarReader_float2")
        reader.CreateInput("varname", types.String).Set("st")
        reader.CreateOutput("result", types.Float2)
        tex = UsdShade.Shader.Define(stage, path + "/Texture")
        tex.CreateIdAttr("UsdUVTexture")
        tex.CreateInput("file", types.Asset).Set(Sdf.AssetPath("./" + files[m["texture"]]))
        tex.CreateInput("sourceColorSpace", types.Token).Set("sRGB")
        tex.CreateInput("scale", types.Float4).Set(Gf.Vec4f(*m["base_color"]))
        tex.CreateInput("st", types.Float2).ConnectToSource(reader.ConnectableAPI(), "result")
        tex.CreateOutput("rgb", types.Float3)
        color.ConnectToSource(tex.ConnectableAPI(), "rgb")
    return material


def save(asset, dest, fmt, params):
    stage = Usd.Stage.CreateNew(str(dest))
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    asset["losses"].append({"path": "/", "feature": "flattened_static_stage"})
    files, materials, prototypes = {}, {}, {}
    for i, (uid, tex) in enumerate(asset["textures"].items()):
        if tex.get("sampler"):
            loss(asset, params, uid, "custom_sampler")
        ext = ".png" if tex["mime"] == "image/png" else ".jpg"
        name = f"{dest.name}.t{i}{ext}"
        dest.with_name(name).write_bytes(base64.b64decode(tex["data"], validate=True))
        files[uid] = name
    for i, (uid, m) in enumerate(asset["materials"].items()):
        for key in ("metallic_roughness_texture", "normal_texture", "occlusion_texture", "emissive_texture",
                    "roughness_texture", "metallic_texture"):
            if m.get(key):
                loss(asset, params, uid, key)
        materials[uid] = write_material(stage, f"/Looks/M{i}", uid, m, files)
    stage.CreateClassPrim("/Geometry")
    for i, (uid, m) in enumerate(asset["meshes"].items()):
        if m.get("tangents"):
            loss(asset, params, uid, "tangents")
        path = f"/Geometry/G{i}"
        mesh = UsdGeom.Mesh.Define(stage, path)
        mesh.GetPrim().SetCustomDataByKey("b3d_mesh", uid)
        mesh.CreatePointsAttr(m["positions"])
        mesh.CreateFaceVertexCountsAttr([3] * (len(m["indices"]) // 3))
        mesh.CreateFaceVertexIndicesAttr(m["indices"])
        mesh.CreateSubdivisionSchemeAttr("none")
        if m.get("normals"):
            mesh.CreateNormalsAttr(m["normals"])
            mesh.SetNormalsInterpolation("vertex")
        if m.get("uv"):
            UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, "vertex").Set(m["uv"])
        prototypes[uid] = path
    nodes = asset["nodes"]
    ids = {uid: f"N{i}" for i, uid in enumerate(nodes)}
    paths = {}

    def locate(uid):
        if uid not in paths:
            p = nodes[uid].get("parent")
            paths[uid] = (locate(p) if p is not None else "") + "/" + ids[uid]
        return paths[uid]

    for uid, n in nodes.items():
        path = locate(uid)
        for field in ("camera", "light", "components"):
            if n.get(field):
                loss(asset, params, uid, field)
        if n.get("mesh"):
            obj = UsdGeom.Mesh.Define(stage, path)
            obj.GetPrim().GetReferences().AddInternalReference(prototypes[n["mesh"]])
            binding = UsdShade.MaterialBindingAPI.Apply(obj.GetPrim())
            if n["materials"]:
                binding.Bind(materials[n["materials"][0]])
            if len(n["materials"]) > 1:
                slots = asset["meshes"][n["mesh"]]["slots"]
                for i, mat in enumerate(n["materials"][1:], 1):
                    subset = binding.CreateMaterialBindSubset(f"S{i}", [j for j, k in enumerate(slots) if k == i])
                    UsdShade.MaterialBindingAPI.Apply(subset.GetPrim()).Bind(materials[mat])
                binding.SetMaterialBindSubsetsFamilyType("nonOverlapping")
        else:
            obj = UsdGeom.Xform.Define(stage, path)
        obj.GetPrim().SetDisplayName(n["name"])
        obj.GetPrim().SetCustomDataByKey("b3d_id", uid)
        obj.AddTransformOp().Set(Gf.Matrix4d(*transpose(matrix(n["matrix"], IDENTITY))))
        if not n.get("visible", True):
            obj.CreateVisibilityAttr("invisible")
    stage.GetRootLayer().Save()

