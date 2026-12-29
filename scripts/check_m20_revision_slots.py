"""跨修訂存讀檔回歸，只在暫存副本替換開發版玩家與對應檔案摘要。"""
import argparse, hashlib, json, os, shutil, subprocess, tempfile
from pathlib import Path

win = os.name == 'nt'
platform = 'windows-x64' if win else 'linux-x64'
name = 'b3d-player' + ('.exe' if win else '')
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def check(old_root, new_root, candidate, tmp, quick=None):
    report = {'platform':platform, 'candidate_sha256':digest(candidate), 'checks':{}}
    original = [old_root/name, new_root/name, old_root/'manifest.json', new_root/'manifest.json']
    before = list(map(digest,original))
    report['previous']={'binary_sha256':before[0], 'manifest_sha256':before[2]}
    report['current']={'binary_sha256':before[1], 'manifest_sha256':before[3]}
    old, new = tmp/'old'/name, tmp/'new'/name
    for source, dest in ((old_root,old),(new_root,new)):
        shutil.copytree(source, dest.parent)
        dest.chmod(0o700)
    shutil.copy2(candidate,new)
    new.chmod(0o700)
    manifest = new.parent/'manifest.json'
    meta = json.loads(manifest.read_bytes())
    rec, = [r for r in meta['files'] if r['path']==name]
    rec.update(size=new.stat().st_size,sha256=digest(new))
    manifest.write_text(json.dumps(meta),encoding='utf8')
    env=dict(os.environ,LOCALAPPDATA=str(tmp),XDG_DATA_HOME=str(tmp),HOME=str(tmp))
    def run(binary,*args,code=1):
        p=subprocess.run([binary,'--headless','--json',*args],env=env,cwd=tmp,capture_output=True,timeout=60)
        assert p.returncode==code, (args,p.returncode,p.stdout[:350],p.stderr[:350])
        return json.loads(p.stdout or p.stderr)
    def conflict(world, path):
        keep=digest(path)
        r=run(new,'--world',world,'--save',path,'--ticks','3',code=2)
        assert 'REVISION_CONFLICT' in str(r) and 'new --save filename' in str(r) and digest(path)==keep,r
    def binding(file):
        return json.loads(file.read_bytes())['sections']['simulation']['package_world']
    for world in ['gate','lamp','coast']:
        path = tmp/(world+'.json')
        newer = tmp/(world+'-new.json')
        run(old,'--world',world,'--save',path,'--ticks','1400')
        run(new,'--world',world,'--save',newer,'--ticks','3')
        other = 'gate' if world!='gate' else 'lamp'
        conflict(other,newer)
        differs=binding(path)['world_revision']!=binding(newer)['world_revision']
        if differs:
            conflict(world,path)
        duplicate = tmp/(world+'-copy.json')
        shutil.copy2(path,duplicate)
        if not differs:
            run(new,'--world',world,'--save',duplicate,'--ticks','3')
            shutil.copy2(path,duplicate)
        keep=digest(path)
        run(new,'--world',world,'--save',newer,'--ticks','6')
        assert json.loads(newer.read_bytes())['sections']['world']['tick']==6
        for dst in [duplicate,tmp/(world+'-continued.json')]:
            run(new,'--load',path,'--save',dst,code=0)
            assert digest(path)==keep and binding(dst)==binding(path)
            assert json.loads(dst.read_bytes())['sections']['world']['tick']==5207
        report['checks'][world]={'cross_world_rejected':True, 'cross_revision_rejected':differs,
           'same_revision_write':True, 'continued_tick':5207, 'old_sha256':keep,
           'old_revision':binding(path)['world_revision'],'new_revision':binding(newer)['world_revision']}
    if not all(x['cross_revision_rejected'] for x in report['checks'].values()):
        raise RuntimeError('Use fixtures with new revisions for all three worlds')
    if quick:
        report['events']='win32_hidden' if win else 'sdl_dummy_wrapped'
        report['quicksave']=quick(new,tmp,env)
    assert list(map(digest,original))==before
    return report

def windows_quick(binary,tmp,env):
    import ctypes, time
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    result={}
    for world in ('gate','lamp','coast'):
        root=tmp/'B3D'/'Island'/'island.save.2'
        prev=root/'worlds'/(hashlib.sha256(world.encode()).hexdigest()+'.json') if world!='coast' else root/'quicksave.json'
        prev.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(tmp/(world+'.json'),prev)
        source=json.loads((tmp/(world+'-new.json')).read_bytes())['sections']
        w=source['simulation']['package_world']
        key=['island',source['world']['manifest_digest'],w['source'],w['world_id'],w['world_revision']]
        slot=root/'worlds'/'revisions'/(hashlib.sha256(json.dumps(key,separators=(',',':')).encode()).hexdigest()+'.json')
        command=[binary,'--world',world]
        process = subprocess.Popen(command, env=env,cwd=tmp, startupinfo=info, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        handles = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == process.pid:
                name = ctypes.create_unicode_buffer(64)
                user.GetClassNameW(hwnd, name, len(name))
                if name.value == "B3DIsland":
                    handles.append(hwnd)
            return True

        def wait_for(condition):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and process.poll() is None:
                if condition():
                    return
                time.sleep(.05)
            raise RuntimeError("遊戲未回應存讀檔測試")

        def send(message, code=0):
            if not user.PostMessageW(handles[0], message, code, 0):
                raise RuntimeError("無法送交測試訊息")

        def title():
            value = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(handles[0], value, len(value))
            return value.value

        def read_slot():
            envelope = json.loads(slot.read_bytes())
            if envelope["format"] == "island.save.2":
                return {key: value for part in envelope["sections"].values() for key, value in part.items()}
            return envelope["session"]

        try:
            wait_for(lambda: user.EnumWindows(visit, 0) and handles)
            old=digest(prev)
            send(0x100,0x78)
            wait_for(lambda: '無法存取存檔' in title())
            assert digest(prev)==old and not slot.exists()
            send(0x100,0x74)
            wait_for(lambda: slot.is_file() and '已儲存' in title())
            assert digest(prev)==old and read_slot()['package_world']==w
            send(0x100,0x78)
            wait_for(lambda: '已讀取存檔' in title())
            assert digest(prev)==old
            slot.replace(prev)
            same=digest(prev)
            send(0x100,0x74)
            wait_for(lambda: slot.is_file() and '已儲存' in title())
            slot.unlink()
            send(0x100,0x78)
            wait_for(lambda: '已讀取存檔' in title())
            assert digest(prev)==same
            send(0x10)
            out,err=process.communicate(timeout=30)
            assert process.returncode==0,(out,err)
            result[world]=['reject_foreign_F9','preserve_old_F5','reload_F9','same_revision_fallback_F9']
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


    return result


def sdl_quick(binary,tmp,env):
    result={}
    env.update(SDL_AUDIODRIVER='dummy',SDL_VIDEODRIVER='dummy')
    for world in ('gate','lamp','coast'):
        root=tmp/'b3d'/'island'/'island.save.2'
        prev=root/'worlds'/(hashlib.sha256(world.encode()).hexdigest()+'.json') if world!='coast' else root/'quicksave.json'
        prev.parent.mkdir(parents=True,exist_ok=True)
        source=json.loads((tmp/(world+'-new.json')).read_bytes())['sections']
        w=source['simulation']['package_world']
        key=['island',source['world']['manifest_digest'],w['source'],w['world_id'],w['world_revision']]
        slot=root/'worlds'/'revisions'/(hashlib.sha256(json.dumps(key,separators=(',',':')).encode()).hexdigest()+'.json')
        for file,expected in [(tmp/(world+'.json'),['frame=2','frame=4','frame=6','loaded']),(tmp/(world+'-new.json'),['frame=2','loaded','frame=4','frame=6','loaded'])]:
            shutil.copy2(file,prev)
            keep=digest(prev)
            p=subprocess.run([binary,'--world',world],env=env,cwd=tmp,capture_output=True,timeout=30)
            trace=p.stderr.decode().splitlines()
            assert p.returncode==0 and trace==expected,(p.returncode,p.stdout[:350],trace)
            assert digest(prev)==keep and json.loads(slot.read_bytes())['sections']['simulation']['package_world']==w
            slot.unlink()
        result[world]=['reject_foreign_F9','preserve_old_F5','reload_F9','same_revision_fallback_F9']
    return result


if __name__=='__main__':
    if not __debug__: raise SystemExit('Tests require Python assertions')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('previous',type=Path)
    p.add_argument('current',type=Path)
    p.add_argument('candidate',type=Path)
    p.add_argument('--quick',action='store_true',help='Windows 隱藏視窗或 Linux SDL 事件測試。Linux 須指定已連入測試事件的程式。')
    args=p.parse_args()
    quick=(windows_quick if win else sdl_quick) if args.quick else None
    with tempfile.TemporaryDirectory(prefix='m20-saves-') as tmp:
        print(json.dumps(check(args.previous,args.current,args.candidate,Path(tmp),quick),indent=2))
