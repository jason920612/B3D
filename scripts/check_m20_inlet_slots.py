"""以三代未修改的玩家封裝檢查更新後的存檔保護與原生 F5/F9。"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive

PLATFORM = 'windows-x64' if os.name == 'nt' else 'linux-x64'
SUFFIX = '.exe' if os.name == 'nt' else ''
CAUSEWAY = '551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727'
ESTUARY = 'f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674'
WORLDS = ('gate', 'lamp', 'coast')


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def unpack(folder, pin, destination):
    check(digest(folder / 'index.json') == pin, 'index pin')
    index = read(folder / 'index.json')
    row, = [r for r in index['packages'] if r['product'] == 'player' and r['platform'] == PLATFORM]
    check(row['filename'] == 'b3d-player-' + PLATFORM + ('.zip' if SUFFIX else '.tar.gz'), 'filename')
    archive = folder / row['filename']
    manifest = m20_archive.verify(archive, row)
    worlds = index['worlds']
    check(set(worlds) == set(WORLDS) and worlds == manifest['worlds'], 'world identity')
    expected = {item['path']: item['sha256'] for item in manifest['files']}
    expected['manifest.json'] = row['manifest_digest']
    destination.mkdir()
    for name, mode, stream, _ in m20_archive._members(archive, PLATFORM):
        path = destination / name
        check(name in expected and path.resolve().is_relative_to(destination), 'unexpected member')
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open('xb') as file:
            shutil.copyfileobj(stream, file)
        if not SUFFIX:
            path.chmod(mode)

    def verify_files():
        check(digest(archive) == row['artifact_id'] and digest(folder / 'index.json') == pin,
              'source package changed')
        check({str(p.relative_to(destination).as_posix()): digest(p)
               for p in destination.rglob('*') if p.is_file()} == expected, 'unpacked player changed')

    verify_files()
    exe = destination / ('b3d-player' + SUFFIX)
    info = dict(index_sha256=pin, artifact_id=row['artifact_id'], release_id=index['release_id'],
                manifest_sha256=row['manifest_digest'], binary_sha256=digest(exe))
    return exe, worlds, info, verify_files


def binding(slot, world, spec):
    data = read(slot)
    sections = data['sections']
    check(data['format'] == 'island.save.2' and sections['world']['world_id'] == 'island',
          'unexpected simulation or format')
    check(sections['simulation']['package_world'] == dict(spec, world_id=world), 'saved world')
    check(sections['world']['manifest_digest'] == spec.get('content_sha256', 'builtin'), 'scene digest')
    return sections['world']['tick']


def wait(process, test):
    until = time.monotonic() + 20
    while process.poll() is None and time.monotonic() < until:
        result = test()
        if result:
            return result
        time.sleep(.05)
    raise RuntimeError('No expected native player response')


def windows_input(process, env):
    from ctypes import wintypes
    user = ctypes.WinDLL('user32')
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    handles = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid:
            name = ctypes.create_unicode_buffer(64)
            user.GetClassNameW(hwnd, name, len(name))
            if name.value == 'B3DIsland':
                handles.append(hwnd)
        return True

    hwnd = wait(process, lambda: user.EnumWindows(visit, 0) and handles)[0]

    def title():
        value = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, value, len(value))
        return value.value

    def press(key, expected):
        check(user.PostMessageW(hwnd, 0x100, 0x74 if key == 'F5' else 0x78, 0), 'Win32 input')
        wait(process, lambda: expected in title())

    def close():
        check(user.PostMessageW(hwnd, 0x10, 0, 0), 'Win32 close')

    return press, close


def linux_input(process, env):
    def x(*args):
        out = subprocess.run(['xdotool', *args], env=env, capture_output=True, timeout=5)
        if args[0] != 'search':
            out.check_returncode()
        return out.stdout.decode().strip()

    win, = wait(process, lambda: x('search', '--all', '--onlyvisible', '--pid', str(process.pid),
                                  '--name', '^B3D Island').splitlines())
    check(x('getwindowpid', win) == str(process.pid), 'foreign X11 window')
    x('windowfocus', '--sync', win)

    def press(key, expected):
        title = x('getwindowname', win)
        x('key', '--window', win, key)
        if key == 'F9' and expected == '已讀取存檔':
            wait(process, lambda: x('getwindowname', win) != title)
        elif key == 'F9':
            # A subsequent F5 is the barrier. Loading the foreign save would
            # change the instance title and direct F5 to another revision.
            time.sleep(.25)
            check(x('getwindowname', win) == title, 'foreign revision was loaded')

    def close():
        process.terminate()  # SDL converts SIGTERM to a quit event.

    return press, close


def quick_save(exe, cwd, env, world, spec, foreign, same):
    root = (cwd / ('B3D/Island' if SUFFIX else 'b3d/island')) / 'island.save.2'
    previous = root / 'quicksave.json' if world == 'coast' else (
        root / 'worlds' / (hashlib.sha256(world.encode()).hexdigest() + '.json'))
    previous.parent.mkdir(exist_ok=True, parents=True)
    key = ['island', spec.get('content_sha256', 'builtin'), spec['source'], world, spec['world_revision']]
    encoded = json.dumps(key, separators=(',', ':')).encode()
    slot = root / 'worlds/revisions' / (hashlib.sha256(encoded).hexdigest() + '.json')
    options = {}
    if SUFFIX:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = subprocess.SW_HIDE
        options['startupinfo'] = info
    for old, allowed in ((foreign, False), (same, True)):
        shutil.copyfile(old, previous)
        before = digest(old)
        check(not slot.exists(), 'fresh revision slot required')
        process = subprocess.Popen([exe, '--world', world, '--backend', 'software'], cwd=cwd, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
        try:
            press, close = (windows_input if SUFFIX else linux_input)(process, env)
            press('F9', '已讀取存檔' if allowed else '無法存取存檔')
            press('F5', '已儲存')
            wait(process, slot.is_file)
            tick = binding(slot, world, spec)
            check((tick >= 1400) == allowed, 'incorrect F9 fallback')
            press('F9', '已讀取存檔')
            close()
            out, err = process.communicate(timeout=30)
            check(process.returncode == 0, ('unexpected UI exit', err[:160]))
            check(json.loads(out)['renderer']['backend'] == 'software', 'unexpected renderer')
            check(digest(previous) == before, 'F5 changed legacy save')
            slot.unlink()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    return dict(backend='software', legacy_conflict_rejected=True, legacy_compatible_loaded=True,
                originals_preserved=True, revision_slot_saved_and_loaded=True)


def exercise(args, tmp):
    entries = {}
    checks = []
    players = {}
    worlds = {}
    for name, pin in [('causeway', CAUSEWAY), ('estuary', ESTUARY), ('inlet', args.inlet_sha256)]:
        players[name], worlds[name], entries[name], verify = unpack(
            getattr(args, name), pin, tmp / name)
        checks.append(verify)
    env = dict(os.environ, HOME=str(tmp), LOCALAPPDATA=str(tmp), XDG_DATA_HOME=str(tmp))
    if not SUFFIX and not args.cli_only:
        check(env.get('DISPLAY') and args.isolated_x11, 'use a dedicated X11 display or --cli-only')
        env.update(SDL_VIDEODRIVER='x11', SDL_AUDIODRIVER='dummy', SDL_RENDER_DRIVER='software')
        env.pop('WAYLAND_DISPLAY', None)

    def run(release, *options, expected=1):
        cmd = [players[release], '--headless', '--json', *options]
        result = subprocess.run(cmd, capture_output=True, env=env, cwd=tmp, timeout=60)
        response = json.loads(result.stdout)
        check(result.returncode == expected, (release, expected, result.returncode, response.get('error')))
        if expected == 1:
            check(response['policy']['reason'] == 'tick_budget', 'unexpected stop')
        return response

    def reject(slot, *source):
        keep = digest(slot)
        error = run('inlet', *source, '--save', slot, '--ticks', '3', expected=2)['error']
        check(error['code'] == 'REVISION_CONFLICT' and 'new --save filename' in error['message']
              and digest(slot) == keep, 'overwrite protection')
        return error['code']

    results = {}
    for world in WORLDS:
        current = worlds['inlet'][world]
        result = results[world] = dict(inlet=current)
        for name in players:
            spec = worlds[name][world]
            path = tmp / (world + '-' + name + '.json')
            run(name, '--world', world, '--save', path, '--ticks', '1400')
            check(binding(path, world, spec) == 1400, 'starting tick')
            reject(path, '--world', 'lamp' if world == 'gate' else 'gate')
            if name == 'inlet':
                continue
            compatible = spec == current
            check(compatible == (name == 'estuary' and world != 'coast'), 'unexpected fixture revision')
            backup = digest(path)
            copy = tmp / (world + '-' + name + '-copy.json')
            shutil.copyfile(path, copy)
            if compatible:
                run('inlet', '--world', world, '--save', copy, '--ticks', '3')
                check(binding(copy, world, current) == 3, 'same revision cannot be reused')
                action = 'same_revision_written'
                shutil.copyfile(path, copy)
            else:
                action = reject(copy, '--world', world)
                if world == 'coast':
                    reject(copy)  # The default entry must follow the same rule.
            run('inlet', '--load', copy, '--save', copy, expected=0)
            check(binding(copy, world, spec) == 5207 and digest(path) == backup, 'pinned continuation')
            result[name] = dict(world_revision=spec['world_revision'], new_game=action,
                                old_bound_in_place_tick=5207, original_preserved=True)
        oldest = tmp / (world + '-causeway.json')
        latest = tmp / (world + '-inlet.json')
        reject(latest, '--load', oldest)
        continued = tmp / (world + '-continued.json')
        before = digest(oldest)
        run('inlet', '--load', oldest, '--save', continued, expected=0)
        check(binding(continued, world, worlds['causeway'][world]) == 5207 and digest(oldest) == before,
              'save-as changed the pinned source')
        result['old_load'] = dict(current_destination_rejected=True, new_destination_tick=5207)
        if not args.cli_only:
            same = 'estuary' if world != 'coast' else 'inlet'
            result['quicksave'] = quick_save(players['inlet'], tmp, env, world, current,
                tmp / (world + '-causeway.json'), tmp / (world + '-' + same + '.json'))
            result['quicksave']['compatible_source'] = same
        result['cross_world_rejected'] = True
    for verify in checks:
        verify()
    return dict(schema='b3d.inlet_slots.1', platform=PLATFORM, packages=entries,
                events=None if args.cli_only else ('win32_hidden' if SUFFIX else 'x11_isolated'),
                packages_unchanged=True, worlds=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('causeway', 'estuary', 'inlet'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--inlet-sha256', required=True)
    parser.add_argument('--isolated-x11', action='store_true', help='已指定獨立虛擬 DISPLAY')
    parser.add_argument('--cli-only', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='inlet-slots-') as tmp:
        print(json.dumps(exercise(args, Path(tmp).resolve()), indent=2))


if __name__ == '__main__':
    main()
