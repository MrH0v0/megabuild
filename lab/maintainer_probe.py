"""Verify upstream MCB world I/O against a disposable local Minecraft JVM."""
import argparse
from contextlib import closing
import gzip
from hashlib import file_digest
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / 'mcserver/lab'
EVIDENCE = ROOT / 'mcserver/maintainer-audit'
VERSION = '26.3'


def available_ports():
    with socket.socket() as game, socket.socket() as rcon:
        game.bind(('127.0.0.1', 0))
        rcon.bind(('127.0.0.1', 0))
        return game.getsockname()[1], rcon.getsockname()[1]


def hashes(directory, ignore=()):
    result = {}
    for path in directory.rglob('*'):
        if path.is_file() and path.name not in ignore:
            with path.open('rb') as handle:
                result[path.relative_to(directory).as_posix()] = file_digest(handle, 'sha256').hexdigest()
    return result


def verify(mc):
    import numpy as np

    with mc.loaded_area((0, 0, 0, 0)):
        result = mc.cmd('setblock 0 70 0 minecraft:emerald_block')
        assert result.startswith('Changed the block'), result
    template = np.array([[[1, 2]], [[1, 0]]], np.uint8)
    placement = mc.place_array(0, 71, 2, template, ['air', 'diamond_block', 'gold_block'])
    assert placement['commands'] == 2 and placement['error_count'] == 0, placement
    try:
        mc.export_world('fixture')
    except ValueError as exc:
        assert 'Stop the server' in str(exc), exc
    else:
        raise AssertionError('Online world export was accepted')
    try:
        with mc.worldfiles.offline_world(Path(mc.world_dir())):
            pass
    except OSError:
        pass
    else:
        raise AssertionError('World file lock did not detect the live JVM')


def measure_rcon(mc):
    props = mc.read_props()
    report = {'requested_timeout': 1.25}
    with closing(mc.Rcon('127.0.0.1', int(props['rcon.port']), props['rcon.password'], timeout=1.25)) as conn:
        conn.command('list')
        report['retained_timeout'] = conn.s.gettimeout()
        for label, character, width, count in (('ascii', 'A', 900, 6), ('unicode', '地', 340, 5),
                                                ('unicode_multi', '地', 340, 13)):
            conn.command('data modify storage maintainer:wire rows set value []')
            for index in range(count):
                tag = f'{label}-{index:02d}'
                conn.command(f'data modify storage maintainer:wire rows append value "{tag}{character * width}"')
            receive = conn._recv
            packets = []

            def trace():
                packet = receive()
                body = packet[2]
                packets.append({'utf8': len(body.encode('utf-8')), 'utf16': len(body.encode('utf-16-le')) // 2})
                return packet

            conn._recv = trace
            try:
                start = time.perf_counter()
                value = conn.command('data get storage maintainer:wire rows')
                seconds = round(time.perf_counter() - start, 4)
            finally:
                conn._recv = receive
            markers = sum(f'{label}-{index:02d}' in value for index in range(count))
            assert count == markers, (label, packets, markers)
            report[label] = {'seconds': seconds, 'packets': packets, 'markers': markers}
    return report


def verify_datapack(mc):
    import mcp_server

    fixture_jar = Path(mc.MC, 'versions', VERSION, f'{VERSION}.jar')
    fixture_jar.parent.mkdir(parents=True)
    real_jar = INSTALL / 'minecraft' / 'versions' / VERSION / f'{VERSION}.jar'
    with ZipFile(real_jar) as source, ZipFile(fixture_jar, mode='w') as fixture:
        fixture.writestr('version.json', source.read('version.json'))
    reply = mcp_server.t_dp('maintainer-probe', 'probe/function/ping.mcfunction',
                            'data modify storage probe:audit value set value 17\n')[0]['text']
    assert 'Reload requested' in reply, reply
    for _ in range(40):
        mc.cmd('function probe:ping')
        result = mc.cmd('data get storage probe:audit value')
        if result.endswith('17'):
            return True
        time.sleep(.25)
    raise AssertionError('The generated datapack function did not execute')


def verify_nbt_unicode(mc):
    marker = 'MCB-🧱-地'
    response = mc.cmd(f'data modify storage maintainer:unicode value set value "{marker}"')
    assert 'Modified storage' in response, response
    mc.cmd('save-all flush')
    path = Path(mc.world_dir(), 'data/maintainer/command_storage.dat')
    data = gzip.decompress(path.read_bytes())
    name, root = mc.nbt.loads(data)
    assert root['data']['contents']['unicode']['value'] == marker
    assert mc.nbt.dumps(root, name) == data
    return True


def verify_concurrent_writers(mc):
    child = ("import sys; sys.path.insert(0, sys.argv[1]); import mc\n"
             "try:\n"
             "    with mc.loaded_area((512, 512, 512, 512)):\n"
             "        print('entered')\n"
             "except mc.worldfiles.WorldBusyError:\n"
             "    print('busy')\n")
    with mc.loaded_area((512, 512, 512, 512)):
        result = subprocess.run([sys.executable, '-c', child, str(Path(mc.__file__).parent)], capture_output=True,
                                text=True, check=True, timeout=20)
        assert result.stdout.strip() == 'busy', result.stdout
        assert ' is marked ' in mc.cmd('forceload query 512 512')
    assert ' is not marked ' in mc.cmd('forceload query 512 512')
    return True


def run(java, jar, eula, source=ROOT, rcon_benchmark=False, datapack=False, unicode_save=False, concurrency=False):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    assert 'eula=true' in eula.read_text(encoding='utf-8').splitlines(), 'Use an existing accepted EULA file'
    with TemporaryDirectory(prefix='vanilla-', dir=EVIDENCE) as directory:
        base = Path(directory)
        server = base / 'server'
        server.mkdir()
        (server / 'eula.txt').write_bytes(eula.read_bytes())
        os.environ.update(MC_DIR=str(base / 'game'), MC_SERVER_DIR=str(server), MC_VERSION=VERSION)
        sys.path.insert(0, str(source / 'mcp_minecraft'))
        import mc

        props = mc.ensure_server_dir()
        game_port, rcon_port = available_ports()
        props.update({'server-port': str(game_port), 'rcon.port': str(rcon_port),
                      'view-distance': '3', 'simulation-distance': '3'})
        mc.write_props(props)
        start = time.monotonic()
        flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
        with (base / 'console.log').open('wb') as log:
            process = subprocess.Popen(
                [str(java), '-Xms512M', '-Xmx1536M', '-XX:ActiveProcessorCount=2', '-jar', str(jar), '--nogui'],
                cwd=server, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **flags,
            )
            try:
                while not mc.is_running():
                    if process.poll() is not None or time.monotonic() - start >= 90:
                        raise RuntimeError('Disposable Minecraft server did not start')
                    time.sleep(0.3)
                startup = round(time.monotonic() - start, 3)
                verify(mc)
                if rcon_benchmark:
                    print(json.dumps({'rcon': measure_rcon(mc)}))
                datapack_ran = verify_datapack(mc) if datapack else None
                unicode_roundtrip = verify_nbt_unicode(mc) if unicode_save else None
                concurrent_writer_rejected = verify_concurrent_writers(mc) if concurrency else None
                assert mc.stop() == 'stopped'
                assert process.wait(timeout=25) == 0
            finally:
                if process.poll() is None:
                    if mc.is_running():
                        try:
                            mc.cmd('stop')
                        except (OSError, mc.RconError):
                            pass
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)

        world = Path(mc.world_dir())
        exported = Path(mc.export_world('fixture'))
        comparable = ('level.dat', 'session.lock', mc.EXPORT_MARKER)
        src_hashes = hashes(world, comparable)
        assert src_hashes and src_hashes == hashes(exported, comparable)
        export_hashes = hashes(exported)
        assert Path(mc.import_world('fixture')) == world
        assert hashes(exported) == export_hashes
        backup, = (server / 'backups').iterdir()
        assert hashes(backup, comparable) == src_hashes
        reader = mc.WorldReader()
        assert reader.block(0, 70, 0) == 'minecraft:emerald_block'
        assert [reader.block(*pos) for pos in ((0, 71, 2), (1, 71, 2), (0, 71, 3))] == [
            'minecraft:diamond_block', 'minecraft:diamond_block', 'minecraft:gold_block',
        ]
        report = {'minecraft': VERSION, 'startup_seconds': startup, 'offline_copy_hashes': len(src_hashes),
                  'online_export_refused': True, 'java_lock_verified': True, 'export_source_unchanged': True,
                  'previous_world_preserved': True, 'roundtrip_block': 'minecraft:emerald_block',
                  'array_fixture_blocks_verified': 3, 'datapack_function_executed': datapack_ran,
                  'vanilla_nbt_unicode_bytes_preserved': unicode_roundtrip,
                  'concurrent_writer_rejected': concurrent_writer_rejected}
        (EVIDENCE / 'vanilla-world.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java', type=Path, default=next(iter(INSTALL.glob('java25/*/bin/java.exe')), None))
    parser.add_argument('--jar', type=Path, default=INSTALL / f'server-{VERSION}.jar')
    parser.add_argument('--eula', type=Path, default=INSTALL / 'toolchain-audit/instance/server/eula.txt')
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--rcon', action='store_true', help='Measure actual single- and multi-packet RCON replies')
    parser.add_argument('--datapack', action='store_true', help='Load and execute a generated datapack function')
    parser.add_argument('--unicode-save', action='store_true', help='Compare Vanilla and MCB Unicode NBT bytes')
    parser.add_argument('--concurrency', action='store_true', help='Verify an overlapping writer cannot steal tickets')
    args = parser.parse_args()
    if not args.java:
        parser.error('Supply the Java executable with --java')
    run(args.java.resolve(), args.jar.resolve(), args.eula.resolve(), args.source.resolve(), args.rcon, args.datapack,
        args.unicode_save, args.concurrency)
