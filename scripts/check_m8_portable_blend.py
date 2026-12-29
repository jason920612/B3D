"""M08-A04 真實 Blender，相對貼圖、兩份乾淨編譯及發布前故障注入。"""
import argparse
from base64 import b64decode
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
WORLD = "blend-lamp"
ASSET = "quay"
BLENDER_SCRIPT = """
from pathlib import Path
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
root = Path.cwd()
(root/'maps').mkdir()
for filename, color in [('cloth.png', (0.1, 0.25, 1.0)), ('next.png', (0.9, 0.1, 0.04))]:
    im = bpy.data.images.new('Color', width=8, height=8)
    im.pixels[:] = [*color, 1.0]*64
    im.file_format = 'PNG'
    im.filepath_raw = str(root/'maps'/filename)
    im.save()
    bpy.data.images.remove(im)
bpy.ops.mesh.primitive_plane_add(size=2, location=(2, 1, 1))
cloth = bpy.context.object
cloth['b3d_id'] = 'banner'
cloth.data['b3d_id'] = 'banner-mesh'
mat = bpy.data.materials.new('Cloth')
mat['b3d_id'] = 'cloth'
mat.use_nodes = True
cloth.data.materials.append(mat)
image = bpy.data.images.load(str(root/'maps'/'cloth.png'))
image['b3d_id'] = 'weave'
image.filepath = '//maps/cloth.png'
tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
tex.image = image
mat.node_tree.links.new(tex.outputs['Color'], mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
bpy.ops.mesh.primitive_cube_add(size=1, location=(1, 1, 0.5))
base = bpy.context.object
base['b3d_id'] = 'bollard'
base.data['b3d_id'] = 'bollard-mesh'
paint = bpy.data.materials.new('Paint')
paint['b3d_id'] = 'paint'
base.data.materials.append(paint)
bpy.ops.wm.save_as_mainfile(filepath=str(root/'quay.blend'), relative_remap=False)
bpy.ops.wm.open_mainfile(filepath=str(root/'quay.blend'))
texture = next(im for im in bpy.data.images if im.get('b3d_id')=='weave')
if texture.filepath.replace(chr(92), '/') != '//maps/cloth.png' or texture.packed_file:
    raise RuntimeError(('expected relative external image',texture.filepath))
"""

# Isolated subprocess only. The actual CLI and verifier remain unchanged.
FAULT = """
from pathlib import Path
import sys, runpy
from b3d import m8_compile
marker = Path(sys.argv.pop(1))
original = m8_compile.write
def damage(path, raw):
    original(path, raw)
    if path.parts[-4:-1] == ('package','assets','blocks') and not marker.exists():
        path.write_bytes(raw[:-1] + bytes([raw[-1]^1]))
        marker.write_text(path.name, encoding='ascii')
m8_compile.write = damage
runpy.run_module('b3d', run_name='__main__')
"""


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode()


class Check:
    def __init__(self, out, exe):
        self.out, self.exe = out, exe
        self.log = out/'cli.jsonl'
        self.marker = out/'fault.txt'

    def cli(self, *args, request=None, fault=False):
        prefix = ['-c', FAULT, str(self.marker)] if fault else ['-m','b3d']
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', *prefix, *args, '--json'],
                              cwd=ROOT, capture_output=True, timeout=300,
                              input=encoded(request) if request else None)
        if not proc.stdout:
            raise RuntimeError(proc.stderr.decode('utf8', errors='replace'))
        reply = json.loads(proc.stdout)
        with self.log.open('a', encoding='utf8') as log:
            log.write(json.dumps([list(args), request, reply], ensure_ascii=False)+'\n')
        if fault:
            require(proc.returncode != 0 and not reply['success'] and
                    reply['error']['code']=='INTEGRITY_ERROR', reply)
            return reply['error']
        require(proc.returncode == 0 and reply['success'], reply)
        return reply['result']

    def call(self, ws, op, *, base=None, fault=False, **params):
        req = dict(protocol='1.0', request_id=uuid4().hex, operation='game.asset.'+op,
                   targets=[WORLD if op=='compile' else ASSET], workspace=str(ws),
                   branch='main', parameters=params, options={})
        if op!='inspect':
            req['options'] = dict(idempotency_key=uuid4().hex)
        if base:
            req['base_revision'] = base
        result = self.cli('execute','--stdin',request=req,fault=fault)
        return result if fault else result['items'][0]

    def source(self, ws, path, base=None):
        row = self.call(ws,'import',base=base,format='blend',path=str(path/'quay.blend'),
                        blender=str(self.exe),authorized=True,portable=True)
        require(row['original_digest']==self.blend and set(row['entities'])=={'bollard','banner'},row)
        texture = sha(path/'maps/cloth.png')
        require(any(d.get('sha256')==texture for d in row['dependencies']), row)
        return dict(revision=row['revision'],texture_sha256=texture,packed_sha256=row['source_digest'],
                    build_id=row['metadata']['build_id'])

    def compile(self, ws, key, source, fault=False):
        output = self.out/key
        result = self.call(ws,'compile',sources=[dict(asset_id=ASSET,revision=source['revision'])],
                           portable=True,release=True,quality='full',package_path=str(output),fault=fault)
        if fault:
            require(not output.exists() and self.marker.is_file(), 'fault did not intercept staging')
            item = result['details']['items'][0]['error']
            require(item['details']['expected']==self.marker.read_text('ascii'), 'wrong failed block')
            return result
        ref = result['manifest_digest']
        require(result['published'] and self.pointer(ws).read_text('ascii')==ref, result)
        pack = output/'assets'
        require((pack/'worlds'/self.pointer(ws).name).read_text('ascii')==ref, 'package pointer')
        manifest = pack/'manifests'/ref
        require(sha(manifest)==ref, 'manifest hash')
        data = json.loads(manifest.read_bytes())
        require(data['release'] and data['world_id']==WORLD and result['portable_sources']==data['sources'],
                'missing portable binding')
        for kind, blocks in data['blocks'].items():
            for digest in blocks.values():
                require(sha(pack/'blocks'/digest)==digest,kind)
        blob = pack/'blocks'/data['blocks']['textures']['weave']
        texture = b64decode(json.loads(blob.read_bytes())['value']['data'])
        require(sha256(texture).hexdigest()==source['texture_sha256'], 'compiled texture')
        return dict(**source,manifest_digest=ref,portable_sources=data['sources'],
                    blocks=data['blocks'],cache=[{k:r[k] for k in ('kind','id','reason')} for r in result['blocks']])

    def pointer(self, ws):
        return ws/'.b3d/game'/sha256(b'main').hexdigest()/'assets/worlds'/sha256(WORLD.encode()).hexdigest()

    def inspect(self, ws, row):
        item = self.call(ws,'inspect',revision=row['revision'],include_asset=True)
        require(item['revision']==row['revision'] and item['source_digest']==row['packed_sha256'], 'source')
        texture = b64decode(item['asset']['textures']['weave']['data'])
        require(sha256(texture).hexdigest()==row['texture_sha256'], 'pinned texture')
        return item['references']

    def run(self):
        src = self.out/'original'
        src.mkdir()
        cmd = [self.exe,'--background','--factory-startup','--disable-autoexec','--threads','2',
               '--python-exit-code','1','--python-expr',BLENDER_SCRIPT]
        with (self.out/'create.log').open('wb') as log:
            subprocess.run(cmd,cwd=src,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180,
                           env=dict(os.environ,BLENDER_USER_RESOURCES=str(self.out/'blender')))
        self.blend = sha(src/'quay.blend')
        a,b = self.out/'a', self.out/'b'
        first, second = self.out/'first',self.out/'移動 副本'
        for ws,path in ((a,first),(b,second)):
            shutil.copytree(src,path)
            self.cli('workspace','init','quay','--path',str(ws))
        old = self.compile(a,'old',self.source(a,first))
        moved = self.compile(b,'moved',self.source(b,second))
        require(old['build_id']==moved['build_id'] and old['texture_sha256']==moved['texture_sha256'],
                'engine or dependency changed during relocation')
        require(old['manifest_digest']==moved['manifest_digest'] and old['blocks']==moved['blocks'], 'path drift')
        require(all(x['reason']=='new_input' for row in (old,moved) for x in row['cache']), 'not cold builds')
        shutil.copyfile(second/'maps/next.png',second/'maps/cloth.png')
        changed = self.source(b,second,moved['revision'])
        require(changed['texture_sha256']!=old['texture_sha256'], 'external texture unchanged')
        updated = self.compile(b,'updated',changed)
        require(updated['build_id']==old['build_id'], 'engine changed with texture')
        fault_source = self.source(a,second,old['revision'])
        error = self.compile(a,'broken',fault_source,True)
        pointer = self.pointer(a).read_text('ascii')
        require(pointer==old['manifest_digest'] and self.inspect(a,fault_source)==[], 'broken publication')
        require(updated['manifest_digest']!=pointer and updated['portable_sources']!=old['portable_sources'],
                'texture change missed')
        cache = {x['id']:x['reason'] for x in updated['cache']}
        require(cache['weave']==cache['cloth']=='new_input' and
                cache['banner-mesh']==cache['bollard-mesh']==cache['paint']=='verified_hit',cache)
        require(updated['blocks']['meshes']==old['blocks']['meshes'], 'mesh drift')
        require(all(updated['blocks'][kind]==old['blocks'][kind] for kind in ('nodes','proxies'))
                and updated['blocks']['materials']['paint']==old['blocks']['materials']['paint'],
                'unrelated data changed')
        require(self.marker.read_text('ascii') in {v for ids in updated['blocks'].values() for v in ids.values()},
                'injected block unrelated')
        for row in (moved,updated):
            require(dict(world_id=WORLD,manifest_digest=row['manifest_digest']) in self.inspect(b,row),
                    'revision lookup')
        require(all(sha(p/'quay.blend')==self.blend for p in (src,first,second)), 'blend changed')
        return dict(case='M08-A04',world_id=WORLD,blend_sha256=self.blend,original_texture='//maps/cloth.png',
                    old=old,moved=moved,updated=updated,staging_failure=dict(code=error['code'],
                    damaged_block=self.marker.read_text('ascii'),pointer_after_failure=pointer,
                    published=False),requests_sha256=sha(self.log))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender',type=Path,default=ROOT/'.runtime/blender/blender.exe')
    args=parser.parse_args()
    base=ROOT/'.runtime/m8'
    base.mkdir(parents=True,exist_ok=True)
    out=Path(mkdtemp(prefix='pb-',dir=base))
    print(out,flush=True)
    report=Check(out,args.blender.resolve(strict=True)).run()
    (out/'report.json').write_bytes(encoded(report)+b'\n')
    print(report['old']['manifest_digest'],report['updated']['manifest_digest'])
