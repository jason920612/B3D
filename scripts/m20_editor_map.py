"""以原始場景及兩次封裝的實測，核對 M20-A04 試玩地圖與逐像素差異。"""
import argparse
import json
from pathlib import Path
import re
import struct

if __package__:
    from . import m20_editor_lamp as lamp
else:
    import m20_editor_lamp as lamp

require = lamp.require
digest = lamp.digest
pinned = lamp.kit.pinned
HEADER = 'game/play/island_cooked.hpp'
MODEL = 'game/editor/street_lamp.gltf'
EXAMPLES = (
    'city/lock.json', 'city/world.json', 'start/island.json', 'start/lighthouse.json',
    'tools/road/manifest.json', 'tools/road/workflow.json',
)


def map_metadata(build, snapshot_pin):
    """從快照讀取資料，不匯入或執行其中的程式。"""
    snapshot = json.loads(pinned(build/'snapshot.json', snapshot_pin))
    source = build/'source'
    header = pinned(source/HEADER, snapshot[HEADER]).decode('utf-8')
    chunks = re.findall(r'^R"B3D\((.*)\)B3D",\r?$', header, flags=re.M)
    encoded = ''.join(chunks).encode('ascii')
    signature = digest(encoded)
    require(chunks and f'inline constexpr char digest[] = "{signature}";' in header, 'cooked_digest')
    metadata = json.loads(encoded)['metadata']
    require(metadata['format'] == 'island.relight.v1' and metadata['tick_hz'] == 60
            and metadata['source_sha256'].keys() == set(EXAMPLES), 'island_recipe')
    for example in EXAMPLES:
        name = 'examples/' + example
        raw = pinned(source/name, snapshot[name])
        # The snapshot pins disk bytes. build_m10_island.build hashes LF-normalized input.
        require(metadata['source_sha256'][example] == digest(raw.replace(b"\r\n", b"\n")),
                'embedded_source_mismatch')
    pinned(source/MODEL, snapshot[MODEL])
    return dict(metadata, content_sha256=signature), snapshot[MODEL]


def compare_bmp(before, after):
    """兩版相同取樣條件的圖像差異。忽略 BMP 標頭及 alpha。"""
    for frame in (before, after):
        lamp.pixels(frame, 'before')
    def rgb(frame):
        return (value & 0xFFFFFF for value, in struct.iter_unpack('<I', memoryview(frame)[54:]))
    return sum(a != b for a, b in zip(rgb(before), rgb(after)))


def collect(build, snapshot_pin, current_dir, current_pin, previous_dir, previous_pin):
    metadata, sample = map_metadata(build, snapshot_pin)
    current = lamp.verify(current_dir, current_dir.parent/'packages/index.json', current_pin)
    previous = lamp.verify(previous_dir, previous_dir.parent/'packages/index.json', previous_pin)
    require(previous['release_id'] != current['release_id'], 'same_candidate')
    result = dict(release_id=current['release_id'], previous=previous['release_id'],
                  index_sha256=current['index_sha256'], snapshot_sha256=snapshot_pin,
                  lamp_report_sha256=current_pin, previous_report_sha256=previous_pin,
                  map=metadata, model_sha256=sample, platforms={}, compared=0,
                  software_previews=0, external_distribution=False, clean_host_verified=False)
    for platform, editor in current['editors'].items():
        original = previous['editors'][platform]
        prefix = 'lamp-win' if platform == 'windows-x64' else 'lamp-linux'
        out = dict(routes={}, software={}, player_changed=editor['player_sha256'] != original['player_sha256'])
        result['platforms'][platform] = out
        folder = current_dir.parent / prefix
        source = lamp.load(folder/'report.json')
        require(source['source'] == lamp.load(previous_dir.parent/prefix/'report.json')['source']
                == sample and source['backend'] == 'software', 'sample_mismatch')
        for i, label in enumerate(lamp.LABELS):
            run = lamp.load(folder/(label+'.player.json'))
            display = run['renderer']
            require(run['island'] == metadata and display['backend'] == 'software' and not display['fallbacks'],
                    'software_island_mismatch')
            bmp = pinned(folder/(label+'.bmp'), source['versions'][i]['capture_sha256'])
            require(display['capture']['sha256'] == digest(bmp)
                    and display['capture']['tick'] == run['tick'], 'software_capture')
            lamp.pixels(bmp, label)
            out['software'][label] = dict(tick=run['tick'], capture_sha256=digest(bmp))
            result['software_previews'] += 1

        for backend, route in editor['routes'].items():
            previous_route = original['routes'][backend]
            require(all(route[k] == previous_route[k] for k in ('device', 'api', 'driver')),
                    'different_device_or_driver')
            changes = {}
            for key, record in route['shots'].items():
                old = previous_route['shots'][key]
                require(old['content_sha256'] == record['content_sha256'], 'lamp_input_changed')
                root = current_dir/platform/backend
                current_run = json.loads(pinned(root/(key+'.json'), record['report_sha256']))
                require(current_run['island'] == metadata, 'render_island_mismatch')
                pixels = pinned(root/(key+'.bmp'), record['capture_sha256'])
                previous_pixels = pinned(previous_dir/platform/backend/(key+'.bmp'), old['capture_sha256'])
                changes[key] = compare_bmp(previous_pixels, pixels)
                result['compared'] += 1
            out['routes'][backend] = dict(changed_rgb_pixels=changes, pixels_per_frame=960*540,
                                          same_light_response=route['mean_rgb_delta']==previous_route['mean_rgb_delta'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('build', 'current', 'previous'):
        parser.add_argument('--'+key, type=Path, required=True)
        parser.add_argument('--'+key+'-sha256', required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = collect(args.build, args.build_sha256, args.current, args.current_sha256,
                     args.previous, args.previous_sha256)
    if args.output:
        lamp.save(args.output, result)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
