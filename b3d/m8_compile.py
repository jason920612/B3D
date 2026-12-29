"""將固定來源依實際相依組成唯讀資料塊。時間與工作路徑只出現在報告。"""
from base64 import b64decode, b64encode
from contextlib import closing
from io import BytesIO
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import time
import tracemalloc

from . import B3DError
from .m8_store import PORTABLE, checked, digest, encode, index, load, read, write

KINDS = ("textures", "materials", "meshes", "nodes", "proxies")
COMPILER = "static/1"


def check_release(value):
    """拒絕未經轉換的編輯指令及本機路徑，保留公開的邏輯 ID。"""
    if isinstance(value,dict):
        for key,item in value.items():
            if key.lower() in {"script","python","executable","blend_path","workspace","editor"}:
                raise B3DError("PERMISSION_DENIED","平台包包含編輯欄位。",{"field":key})
            check_release(key)
            if key!="data" and key!="mips":
                check_release(item)
    elif isinstance(value,list):
        for item in value:
            check_release(item)
    elif isinstance(value,str) and (Path(value).drive or value.startswith(("/", "\\"))):
        raise B3DError("PERMISSION_DENIED","平台包不可包含本機路徑。")


def package(folder, destination, world, manifest_id, blocks):
    if destination.exists() or destination.is_symlink():
        raise B3DError("REVISION_CONFLICT","攜出目錄已存在。")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        temp = Path(staging)/"package"
        for kind,ids in (("blocks",set(b["digest"] for b in blocks)),("manifests",[manifest_id])):
            for key in ids:
                path = temp/"assets"/kind/key
                write(path,load(folder/kind/key,key))
                load(path,key)
        write(temp/"assets"/"worlds"/digest(world.encode()),manifest_id.encode())
        temp.rename(destination)


def validate_matrix(m):
    if (len(m) != 16 or not all(type(x) in (int, float) and math.isfinite(x) for x in m)
            or m[12:] != [0, 0, 0, 1]):
        raise B3DError("INVALID_ARGUMENT", "變換必須是有限的仿射矩陣。")
    a,b,c,_,d,e,f,_,g,h,i = m[:11]
    if a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g) == 0:
        raise B3DError("INVALID_ARGUMENT", "不接受奇異變換。")


def multiply(a, b):
    return [sum(a[r*4+k]*b[k*4+c] for k in range(4)) for r in range(4) for c in range(4)]


def missing(*chain):
    raise B3DError("MISSING_DEPENDENCY", "缺少資產依賴。", {"chain": list(chain)})


def validate(asset):
    nodes = asset["nodes"]
    visited = set()
    for key, node in nodes.items():
        validate_matrix(node["matrix"])
        parent, chain = key, []
        while parent is not None and parent not in visited:
            if parent in chain:
                raise B3DError("INVALID_ARGUMENT", "節點父子關係成環。", {"chain": chain + [parent]})
            if parent not in nodes:
                missing(*chain, parent)
            chain.append(parent)
            parent = nodes[parent].get("parent")
        visited.update(chain)
        mesh = node.get("mesh")
        if mesh is not None and mesh not in asset["meshes"]:
            missing(key, mesh)
        for mat in node.get("materials", []):
            if mat is not None and mat not in asset["materials"]:
                missing(key, mat)
    for key, value in asset["materials"].items():
        for field, ref in value.items():
            if field.endswith("texture") and isinstance(ref, str) and ref not in asset["textures"]:
                missing(key, ref)
    for key, mesh in asset["meshes"].items():
        pos, idx = mesh["positions"], mesh["indices"]
        if (len(idx)%3 or any(type(i) is not int or not 0 <= i < len(pos) for i in idx)
                or any(len(p)!=3 for p in pos)
                or (mesh.get("slots") and len(mesh["slots"]) != len(idx)//3)
                or any(mesh.get(a) and len(mesh[a]) != len(pos) for a in ("uv", "normals"))):
            raise B3DError("INVALID_ARGUMENT", "三角形或頂點屬性超出範圍。", {"mesh": key})


def runtime_value(value):
    return {k: v for k, v in value.items()
            if k not in ("source", "path", "uri", "filename", "metadata", "extras")}


def portable_revision(entry):
    """Identify the unmounted authoring input, without checkout paths or local history."""
    asset, params = entry["asset"], entry["params"]
    meta = asset.get("metadata", {})
    original = entry["source_digest"]
    # A packed Blender copy can contain relocation information. Only use the
    # original fingerprint when this is the very copy produced by the importer.
    if params["format"] == "blend" and meta.get("packed_sha256") == original:
        original = checked(meta["source_sha256"])
    dependencies = sorted(checked(item["sha256"]) for item in asset.get("dependencies", []))
    # Manual edits and evaluated geometry can differ even for identical input files.
    values = {kind: {key: runtime_value(item) for key, item in asset[kind].items()}
              for kind in KINDS[:-1]}
    return digest(encode(dict(identity=PORTABLE, asset_id=entry["asset_id"], original=original,
                              format=params["format"], build=params.get("build_id"),
                              target_build=meta.get("target_build_id"), dependencies=dependencies,
                              values=values)))


def normalized(folder, sources, release, proxies, portable_sources=None):
    scene = {k:{} for k in KINDS}
    builds = {}
    for ref in sources:
        asset_id = ref["asset_id"]
        entry = read(folder, asset_id, ref["revision"])
        if release and not entry["params"].get("authorized"):
            raise B3DError("PERMISSION_DENIED", "發布前須確認資產的使用權。", {"asset_id":asset_id})
        source = entry["asset"]
        validate(source)
        if portable_sources is not None:
            portable_sources.append(dict(ref, revision=portable_revision(entry)))
        prefix = asset_id + "::" if len(sources)>1 else ""
        for kind in KINDS[:-1]:
            for name, value in source[kind].items():
                key = prefix + name
                if key in scene[kind]:
                    raise B3DError("INVALID_ARGUMENT", "資產識別重複。", {"key": key})
                value = runtime_value(value)
                if kind == "nodes":
                    for field in ("mesh", "parent"):
                        value[field] = prefix + value[field] if value.get(field) is not None else None
                    value["materials"] = [prefix + m if m is not None else None for m in value.get("materials", [])]
                    if "transform" in ref and value["parent"] is None:
                        validate_matrix(ref["transform"])
                        value["matrix"] = multiply(ref["transform"], value["matrix"])
                if kind == "materials":
                    for field, texture in value.items():
                        if field.endswith("texture") and isinstance(texture,str):
                            value[field] = prefix + texture
                scene[kind][key] = value
                builds[kind,key] = entry["params"].get("build_id",entry["params"].get("format"))
    for spec in proxies:
        key = spec["entity_id"]
        if key not in scene["nodes"] or scene["nodes"][key]["mesh"] is None:
            missing("proxies",key)
        mesh_id = scene["nodes"][key]["mesh"]
        mesh = scene["meshes"][mesh_id]
        if spec["shape"] == "mesh":
            shape = {k:mesh[k] for k in ("positions","indices")}
        else:
            axes = list(zip(*mesh["positions"]))
            if not axes:
                raise B3DError("INVALID_ARGUMENT", "無法對空網格產生碰撞盒。")
            shape = {"min":[min(axis) for axis in axes],"max":[max(axis) for axis in axes]}
        scene["proxies"][key] = dict(spec, source_mesh=mesh_id, **shape)
        builds["proxies",key] = builds["meshes",mesh_id]
    return scene, builds


def derive(kind, value, quality):
    if quality == "base":
        return value
    if kind == "meshes":
        # 保留完整三角形，低細節預覽以穩定順序抽樣，碰撞只採原網格。
        ids = value["indices"]
        if len(ids) >= 12:
            value = dict(value, lods=[{"indices":[i for j in range(0,len(ids),6) for i in ids[j:j+3]],
                                       "slots":value.get("slots",[])[::2]}])
    if kind == "textures":
        try:
            from PIL import Image
        except ImportError:
            raise B3DError("CAPABILITY_UNAVAILABLE", "完整紋理分級需要 Pillow。") from None
        levels = []
        with Image.open(BytesIO(b64decode(value["data"],validate=True))) as src:
            image = src.convert("RGBA")
            while max(image.size)>1:
                image = image.resize(tuple(max(1,n//2) for n in image.size),Image.Resampling.BOX)
                out = BytesIO()
                image.save(out,format="PNG")
                levels.append(b64encode(out.getvalue()).decode())
        value = dict(value,mips=levels)
    return value


def _compile(folder, world, params, cancelled):
    start = time.perf_counter()
    refs = params["sources"]
    portable = [] if params.get("portable") else None
    scene, builds = normalized(folder,refs,params.get("release",False),params.get("proxies",[]),portable)
    info = dict(format="b3d.assets/1", compiler=COMPILER, platform=params.get("platform","windows-x64"),
                quality=params.get("quality","full"), requires=["static.triangles/1"], sources=refs,
                world_id=world, release=params.get("release",False))
    if portable is not None:
        info.update(source_identity=PORTABLE, sources=portable)
    if info["release"] or portable is not None:
        check_release(info)
        check_release(scene)
    blocks = {kind:{} for kind in KINDS}
    results = []
    size = 0
    estimate = params.get("estimate",False)
    for kind in KINDS:
        for key,value in scene[kind].items():
            if cancelled():
                raise B3DError("CANCELLED","已在資料塊邊界取消。",{"committed":0})
            before = time.perf_counter()
            deps = []
            if kind=="materials":
                deps = [blocks["textures"][v] for k,v in value.items() if k.endswith("texture") and isinstance(v,str)]
            if kind=="proxies":
                deps = [blocks["meshes"][value["source_mesh"]]]
            cache_key = digest(encode([COMPILER,info["format"],info["platform"],info["quality"],
                                       builds[kind,key],kind,value,deps]))
            cache = folder/"cache"/cache_key
            hit = cache.is_file()
            if hit:
                block_id = checked(cache.read_text("ascii"))
                payload = load(folder/"blocks"/block_id,block_id)
                if json.loads(payload)["key"] != cache_key:
                    raise B3DError("INTEGRITY_ERROR","快取與來源不相符。")
            else:
                payload = encode(dict(kind=kind,key=cache_key,value=derive(kind,value,info["quality"])))
                block_id = digest(payload)
            size += len(payload)
            if size > min(params.get("storage_bytes",256<<20),256<<20):
                raise B3DError("RESOURCE_EXHAUSTED","平台包超過儲存預算。", {"bytes":size})
            if not hit and not estimate:
                block = folder/"blocks"/block_id
                write(block,payload,immutable=True)
                load(block,block_id)
                write(cache,block_id.encode(),immutable=True)
            blocks[kind][key] = block_id
            results.append(dict(kind=kind,id=key,digest=block_id,bytes=len(payload),
                                reason="verified_hit" if hit else "new_input",
                                elapsed_ms=(time.perf_counter()-before)*1000))
    raw = encode(dict(info,blocks=blocks))
    manifest_id = digest(raw)
    if size+len(raw)>min(params.get("storage_bytes",256<<20),256<<20):
        raise B3DError("RESOURCE_EXHAUSTED","平台包清單超過儲存預算。")
    if not estimate:
        for block in results:
            load(folder/"blocks"/block["digest"],block["digest"])
        if cancelled():
            raise B3DError("CANCELLED","已在發布前取消。",{"committed":0})
        write(folder/"manifests"/manifest_id,raw,immutable=True)
        load(folder/"manifests"/manifest_id,manifest_id)
        if "package_path" in params:
            package(folder,params["package_path"],world,manifest_id,results)
        with closing(index(folder)) as db, db:
            db.executemany("INSERT OR IGNORE INTO refs VALUES(?,?,?,?)",
                           [(s["asset_id"],s["revision"],world,manifest_id) for s in refs])
            if not params.get("private"):
                write(folder/"worlds"/digest(world.encode()),manifest_id.encode())
    return dict(manifest_digest=manifest_id, published=not estimate and not params.get("private",False),
                **({"portable_sources": portable} if portable is not None else {}),
                estimate=estimate, blocks=results, bytes=size+len(raw),
                elapsed_ms=(time.perf_counter()-start)*1000, peak_python_bytes=tracemalloc.get_traced_memory()[1])


_trace_lock = Lock()
_trace_users = 0
_trace_owned = False


def compile_assets(folder, world, params, cancelled=lambda:False):
    # tracemalloc is process-wide. The worker that starts it can finish
    # before its peers. Never stop a caller's existing tracing session.
    global _trace_users, _trace_owned
    with _trace_lock:
        if _trace_users == 0:
            _trace_owned = not tracemalloc.is_tracing()
            if _trace_owned:
                tracemalloc.start()
        _trace_users += 1
    try:
        return _compile(folder,world,params,cancelled)
    finally:
        with _trace_lock:
            _trace_users -= 1
            if _trace_users == 0 and _trace_owned:
                tracemalloc.stop()
