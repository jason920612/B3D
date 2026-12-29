"""Create the Pulse kinetic sculpture via separate CLI processes and render the result."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import showcase_design as design
import showcase_film
import showcase_tool

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--draft',action='store_true',help='Test placement with a simplified arch and one still')
    args=parser.parse_args()
    output=ROOT/'demo/m3/showcase'
    if args.draft:
        output=Path(tempfile.mkdtemp(prefix='pulse-draft-'))
    elif output.exists():
        output=Path(tempfile.mkdtemp(dir=output,prefix='run-'))
    output.mkdir(exist_ok=True,parents=True)
    print(output,flush=True)
    workspace = output/'workspace'
    actions=[]

    def call(operation, parameters, targets=None):
        req = dict(protocol='1.0',request_id=f'pulse-{len(actions)+1:02}',operation=operation,parameters=parameters)
        if targets:
            req['targets']=targets
        if operation!='workspace.init':
            req['workspace']=str(workspace)
        raw=json.dumps(req,allow_nan=False,separators=(',',':')).encode()
        print(operation,len(raw),flush=True)
        run = subprocess.run([sys.executable,'-m','b3d','execute','--stdin','--json'],cwd=ROOT,
                             input=raw,capture_output=True,env={**os.environ,'PYTHONUTF8':'1'})
        if run.returncode:
            raise RuntimeError(run.stdout[-1500:].decode('utf8','replace')+run.stderr[-1500:].decode('utf8','replace'))
        res=json.loads(run.stdout)['result']
        actions.append({'operation':operation,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
                        'revision':res.get('revision')})
        return res

    call('workspace.init',{'name':'Pulse','path':str(workspace)})
    steps = design.steps()
    if args.draft:
        steps += showcase_tool.draft_steps()
    base = call('scene.create',{'name':'pulse','steps':steps})
    if args.draft:
        print(showcase_film.render(Path(base['artifacts']['blend']),output,draft=True))
        return
    canopy = showcase_tool.run(call)
    config=design.simulation()
    simulation=call('sim.run',{'config':config,'workers':2})
    baked = call('sim.bake',{'run_id':simulation['run_id'],'existing':True},['pulse'])
    scene = call('scene.inspect',{},['pulse'])
    artifact = scene['artifacts']['blend']
    names={x['name'] for x in scene['objects']}
    required={b['name'] for b in config['bodies']}|{canopy['object'],'Studio'}
    if not required<=names:
        raise ValueError(f'Missing scene objects: {required-names}')
    report=dict(calls=actions,canopy=canopy,config=config,run_id=simulation['run_id'],source=artifact,
                scene_revision=scene['scene_revision'],objects=len(names),animation_revision=baked.get('revision'))
    print('Rendering',artifact,flush=True)
    report['film']=showcase_film.render(Path(artifact),output)
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(report['film'])


if __name__=='__main__':
    main()
