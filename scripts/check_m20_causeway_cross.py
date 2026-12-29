from pathlib import Path
from hashlib import sha256
import json,sys,os,subprocess
def read(p):return json.loads(p.read_bytes())
def sha(p):
    import hashlib
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
win=os.name=='nt'
base=Path(sys.argv[1]).resolve()
other=Path(sys.argv[2]).resolve()
cmd=base/'causeway'/('b3d-player.exe' if win else 'b3d-player')
work=base/'cross'
work.mkdir(mode=0o700)
env=dict(os.environ,LOCALAPPDATA=str(work),XDG_DATA_HOME=str(work),HOME=str(work))
own=read(base/'record/worlds.json')
peer=read(other/'worlds.json')
assert own['platform']!=peer['platform'] and own['runs']==peer['runs'] and own['worlds']==peer['worlds']
assert own['player']==sha(cmd)
def run(*params):
    p=subprocess.run([cmd,'--headless','--json',*params],cwd=work,env=env,capture_output=True,timeout=180)
    data=json.loads(p.stdout)
    assert p.returncode==0 or p.returncode==1 and data.get('policy',{}).get('reason')=='tick_budget',(params,p.returncode,data.get('error'))
    return data
log=dict(origin=peer['platform'],destination=own['platform'],replayed={},adopted={})
for case,proof in peer['runs'].items():
    trace=other/(case+'.jsonl')
    before=sha(trace)
    rb=run('--replay',trace)
    assert rb['replayed'] and proof['ticks']==rb['tick'] and proof['final_digest']==rb['digest']
    assert rb['observation']['rewards']==1 and rb['observation']['beacon'] and rb['observation']['returned']
    if case!='previous':
        selected='coast' if case=='dock' else case
        assert rb['content_world_id']==selected and rb['world_revision']==own['worlds'][selected]['world_revision']
    assert sha(trace)==before
    log['replayed'][case]=dict(trace_sha256=before,digest=rb['digest'],ticks=rb['tick'])
    print(case, rb['tick'], rb['digest'],flush=True)
for case in ['previous','coast','gate','lamp']:
    save=other/('old-pristine.json' if case=='previous' else case+'.save')
    preserved=sha(save)
    tick=read(save)['sections']['world']['tick']
    copy=work/(case+'.json')
    rb=run('--ticks','3','--load',save,'--save',copy)
    assert rb['loaded'] and rb['saved'] and rb['tick']==tick+3 and preserved==sha(save)
    if case!='previous':assert rb['content_world_id']==case and rb['world_revision']==own['worlds'][case]['world_revision']
    log['adopted'][case]=dict(initial=tick,continued=rb['tick'],preserved=True)
with (work/'cross.json').open('x', encoding='utf-8',newline='\n') as f:json.dump(log,f,sort_keys=True,indent=2);f.write('\n')
