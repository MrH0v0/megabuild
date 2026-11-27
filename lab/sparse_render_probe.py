"""Compare projections on a small real save and a large sparse crop."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

from job_recovery_probe import vanilla
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports


BOUNDS = {
    'near': (-16, 76, -24, 23, 101, -1),
    'wide': (-64, 64, -1800, 63, 207, -1),
    'over-limit': (-64, 64, -4000, 63, 207, -1),
}

RENDER = """
import hashlib, json, sys, time
from contextlib import nullcontext
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import mc

report = {}
mc.is_running = lambda: False  # the parent holds the fixture's offline world lock
mc.worldfiles.offline_world = lambda world: nullcontext()
start = time.perf_counter()
try:
    view = sys.argv[4]
    camera = {'position': [0, 88, 12], 'target': [0, 87, -15], 'max_distance': 180}
    raw, path, info = mc.render_view(*map(int, sys.argv[5:]), view=view, style=sys.argv[3],
                                     max_px=256 if view == 'perspective' else 512,
                                     camera=camera if view == 'perspective' else None)
    directory = Path(sys.argv[2])
    artifact = directory / (sys.argv[3] + '.png')
    artifact.write_bytes(raw)
    report.update(info=info, sha256=hashlib.sha256(raw).hexdigest(), artifact=str(artifact))
except ValueError as exc:
    report.update(error=str(exc))
report['seconds'] = time.perf_counter() - start
if sys.platform == 'win32':
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD),
                    ('peak', ctypes.c_size_t), ('rest', ctypes.c_size_t * 7)]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
        report['peak_mib'] = round(counters.peak / 2**20, 1)
print(json.dumps(report))
"""


def setup(world, java, jar, eula, mc):
    server = world / 'server'
    server.mkdir()
    (server / 'jvm-temp').mkdir()
    (server / 'eula.txt').write_bytes(eula.read_bytes())
    game, rcon = available_ports()
    props = mc.ensure_server_dir()
    props.update({'server-port': str(game), 'rcon.port': str(rcon), 'view-distance': '3',
                  'simulation-distance': '3', 'level-seed': '2031'})
    mc.write_props(props)
    groups = [
        ((-14, -21, 21, -4), [
            'fill -14 81 -21 21 81 -15 minecraft:stone_bricks strict',
            'fill -13 82 -18 -6 94 -17 minecraft:bricks strict',
            'fill -11 82 -13 -8 93 -13 minecraft:light_blue_stained_glass strict',
            'fill -4 82 -14 0 92 -14 minecraft:oak_log[axis=y] strict',
            'fill 1 82 -19 8 90 -18 minecraft:oak_planks strict',
            'fill 1 91 -17 8 91 -17 minecraft:quartz_slab[type=bottom] strict',
            'fill 9 82 -16 14 94 -15 minecraft:red_concrete strict',
            'fill 17 82 -10 20 94 -10 minecraft:oak_stairs[facing=east,half=bottom,shape=straight] strict',
        ]),
        ((-8, -1009, 8, -1008), [
            'fill -8 83 -1009 8 98 -1008 minecraft:gold_block strict',
        ]),
    ]
    with vanilla(mc, java, jar, world, 'vanilla'):
        for bounds, lines in groups:
            with mc.loaded_area(bounds):
                replies = mc.cmds(lines)
                assert all(reply.startswith('Successfully filled ') for _, reply in replies), replies
        reader = mc.WorldReader()
        assert reader.block(-9, 85, -13) == 'minecraft:light_blue_stained_glass'
        assert reader.block(2, 93, -1008) == 'minecraft:gold_block'
    (world / 'fixture.ready').touch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, help='reuse the probe-created world')
    parser.add_argument('--label', default='baseline')
    parser.add_argument('--view', choices=('south', 'iso', 'perspective'), default='south')
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    world = args.fixture.resolve() if args.fixture else Path(mkdtemp(prefix='render-audit-', dir=EVIDENCE))
    if (world.parent != EVIDENCE.resolve() or not world.name.startswith('render-audit-')
            or args.fixture and not (world / 'fixture.ready').exists()):
        parser.error('fixture must be a world created by this probe')
    if Path(args.label).name != args.label or args.label in ('.', '..'):
        parser.error('label must be a folder name')
    os.environ.update(MC_SERVER_DIR=str(world / 'server'), MC_VERSION=VERSION,
                      MC_DIR=str(INSTALL / 'minecraft'), MC_FLUSH_BEFORE_UNLOAD='1')
    options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
    import mc

    print(f'Evidence in {world}', flush=True)
    if not args.fixture:
        assert 'eula=true' in args.eula.read_text(encoding='utf-8').splitlines()
        setup(world, args.java.resolve(), args.jar.resolve(), args.eula.resolve(), mc)
    result = {}
    out = world / args.label
    out.mkdir()
    with mc.worldfiles.offline_world(Path(mc.world_dir())):
        for name, bounds in BOUNDS.items():
            destination = out / name
            destination.mkdir()
            result[name] = {}
            for style in (('flat',) if args.view == 'perspective' else ('flat', 'textured')):
                process = subprocess.run(
                    [sys.executable, '-X', 'utf8', '-c', RENDER, str(ROOT / 'mcp_minecraft'),
                     str(destination), style, args.view, *map(str, bounds)], capture_output=True,
                )
                if process.returncode:
                    raise RuntimeError(process.stderr.decode('utf-8', 'replace'))
                result[name][style] = json.loads(process.stdout)
    (out / 'report.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
