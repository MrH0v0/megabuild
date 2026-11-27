"""Measure cold, unchanged and changed-column renders on an isolated copy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from time import perf_counter

from job_recovery_probe import tickets, vanilla, wait_for
from maintainer_probe import EVIDENCE, INSTALL, ROOT, VERSION, available_ports
from sparse_render_probe import BOUNDS


def run(fixture, java, jar, eula):
    if (fixture.parent != EVIDENCE.resolve() or not fixture.name.startswith('render-audit-')
            or not (fixture / 'fixture.ready').is_file()):
        raise ValueError('Use a fixture created by sparse_render_probe.py')
    root = Path(mkdtemp(prefix='incremental-audit-', dir=EVIDENCE))
    state = root / 'server'
    state.mkdir()
    (state / 'jvm-temp').mkdir()
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines()
    (state / 'eula.txt').write_bytes(eula.read_bytes())
    os.environ.update(MC_SERVER_DIR=str(state), MC_VERSION=VERSION, MC_DIR=str(INSTALL / 'minecraft'))
    options = os.environ.get('JDK_JAVA_OPTIONS', '')
    os.environ['JDK_JAVA_OPTIONS'] = f'{options} -Djava.io.tmpdir=jvm-temp -Djna.tmpdir=jvm-temp'
    sys.path.insert(0, str(ROOT / 'mcp_minecraft'))
    import mc
    from worldview import _ELEVATIONS

    source = fixture / 'server' / 'world'
    mc.worldfiles.copy_world(source, state / 'world')
    game, rcon = available_ports()
    props = mc.ensure_server_dir()
    props.update({'server-port': str(game), 'rcon.port': str(rcon),
                  'view-distance': '3', 'simulation-distance': '3'})
    mc.write_props(props)
    print(f'Evidence in {root}', flush=True)

    def render():
        started = perf_counter()
        png, path, info = mc.render_view(*BOUNDS['wide'], view='south', max_px=512)
        return {'seconds': perf_counter() - started, 'sha256': hashlib.sha256(png).hexdigest(),
                'info': info, 'path': path}

    with vanilla(mc, java, jar, root, 'vanilla'):
        before = tickets(mc)
        assert mc.cmd('forceload add 9 -15').startswith('Marked')
        wait_for(lambda: mc.cmd('execute if block 9 85 -15 minecraft:red_concrete').startswith('Test passed'),
                 30, 'foreground red concrete')
        cold = render()
        unchanged = render()
        assert unchanged['sha256'] == cold['sha256']
        assert unchanged['info']['incremental']['reused_columns'] == 128, unchanged

        assert mc.cmd('setblock 9 85 -15 minecraft:gold_block strict').startswith('Changed')
        changed = render()
        assert mc.WorldReader().block(9, 85, -15) == 'minecraft:gold_block'
        assert changed['sha256'] != unchanged['sha256']
        assert changed['info']['incremental']['reused_columns'] == 112, changed
        _ELEVATIONS.clear()
        fresh = render()
        assert fresh['sha256'] == changed['sha256'], (changed, fresh)
        assert fresh['info']['world_revision'] == changed['info']['world_revision']
        assert mc.cmd('forceload remove 9 -15').startswith('Unmarked')
        assert tickets(mc) == before
    report = {'cold': cold, 'unchanged': unchanged, 'changed': changed, 'fresh': fresh}
    (root / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    args = parser.parse_args()
    run(*(path.resolve() for path in (args.fixture, args.java, args.jar, args.eula)))
