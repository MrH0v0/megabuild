"""Render the native 26.3 scale fixture and V7, and try a high-world Chunky scene."""
from dataclasses import asdict
import argparse
import json
from pathlib import Path
import sys
import time

from mega_runtime import AUDIT, new_run, peak_mib
import lab

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from megabuild.anvil import worldfiles
from megabuild.chunky import final_render, render_chunky
from megabuild.renderer import Light, Renderer

SCALE_BOUNDS = (1024, 0, 1024, 2047, 2031, 2047)
SCALE_CAMERA = {'eye': [3470, 1050, 4040], 'target': [1536, 1000, 1536], 'fov': 70, 'max_distance': 5500}
V7_BOUNDS = (-1120, 59, -6930, 1240, 2031, -5000)
V7_CAMERA = {'eye': [1650, 1240, -2220], 'target': [-100, 1030, -6040], 'fov': 61, 'max_distance': 6100}
DETAIL_BOUNDS = (-365, 59, -5520, 130, 415, -5050)
DETAIL_CAMERA = {'eye': [-285, 194, -4820], 'target': [-134, 156, -5252], 'fov': 47}


def measured(world, bounds, camera, light, path):
    with worldfiles.offline_world(world):
        start = time.perf_counter()
        renderer = Renderer(world, bounds, client_jar=lab.CLIENT_JAR, light=light)
        ready = time.perf_counter()
        image = renderer.perspective(camera, width=1600, height=900)
        rendered = time.perf_counter()
    image.save(path)
    return {'scene_seconds': round(ready - start, 3), 'render_seconds': round(rendered - ready, 3),
            'total_seconds': round(rendered - start, 3), 'peak_mib': round(peak_mib(), 2),
            'eye_distance': round(sum((a - b)**2 for a, b in zip(camera['eye'], camera['target']))**.5, 1),
            'dimensions': image.size, 'image': str(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scale-run', type=Path, required=True)
    parser.add_argument('--chunky-jar', type=Path)
    parser.add_argument('--scale-only', action='store_true')
    args = parser.parse_args()
    prior = args.scale_run.resolve()
    if not prior.is_relative_to(AUDIT.resolve()):
        raise ValueError('The scale fixture must be under the megabuild audit root')
    scale = prior / 'server' / 'world'
    v7 = lab.INSTALL / 'server' / 'world'
    run = new_run('render')
    print(f'Run directory {run}', flush=True)
    light = Light(azimuth=224, elevation=43, fog_distance=5400)
    report = {'scale': measured(scale, SCALE_BOUNDS, SCALE_CAMERA, light, run / 'scale-far.png')}
    print(json.dumps(report, ensure_ascii=False), flush=True)
    if not args.scale_only:
        report['v7'] = measured(v7, V7_BOUNDS, V7_CAMERA, light, run / 'v7-far.png')
        print(json.dumps({'v7': report['v7']}, ensure_ascii=False), flush=True)
        chunky = render_chunky(
            scale, (1024, 1970, 1024, 1055, 2031, 1055),
            {'eye': [1072, 2041, 1078], 'target': [1032, 2025, 1032], 'fov': 37},
            run / 'chunky-high', java=lab.java(), client_jar=lab.CLIENT_JAR, width=640, height=400,
            spp=12, light=light, timeout=140, jar=args.chunky_jar)
        report['chunky'] = asdict(chunky)
        start = time.perf_counter()
        with worldfiles.offline_world(v7):
            detail = Renderer(v7, DETAIL_BOUNDS, client_jar=lab.CLIENT_JAR, light=light)
            image, info = final_render(detail, DETAIL_CAMERA, width=1200, height=720)
        path = run / 'v7-detail-final.png'
        image.save(path)
        report['final_detail'] = {**info, 'image': str(path), 'total_seconds': round(time.perf_counter() - start, 3),
                                  'peak_mib': round(peak_mib(), 2)}
    (run / 'render-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    for data in (report['scale'], report.get('v7', report['scale'])):
        if data['render_seconds'] >= 25 or data['peak_mib'] >= 2560 or data['eye_distance'] <= 1500:
            raise RuntimeError('A native 1600×900 distant render missed its quantitative gate')
    if report['scale']['total_seconds'] >= 25:
        raise RuntimeError('The 1024×1024 scale fixture missed the cold 1600×900 render gate')
    if peak_mib() >= 2560:
        raise RuntimeError('Phase 4 render process exceeded its peak memory budget')


if __name__ == '__main__':
    main()
