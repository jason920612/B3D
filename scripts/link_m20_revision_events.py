"""由已建置的 Linux Ninja 玩家物件另行連結 SDL 事件測試版，不修改原程式。"""
import argparse
from pathlib import Path
import shlex
import subprocess

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_dir', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--include', type=Path, action='append', default=[])
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error('choose an unused output filename')
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'b3d-island'],
                                       cwd=args.build_dir, text=True)
    segments = commands.splitlines()[-1].split(' && ')
    command, = [shlex.split(s) for s in segments if ' -o b3d-island ' in s + ' ']
    command[command.index('-o') + 1] = str(output)
    command.append(str(Path(__file__).resolve().with_name('m20_revision_events.cpp')))
    command.extend('-I' + str(d.resolve()) for d in args.include)
    command.append('-Wl,--wrap=SDL_RenderPresent,--wrap=SDL_SetWindowTitle')
    subprocess.run(command, cwd=args.build_dir, check=True)

if __name__ == '__main__':
    main()
