"""Run the isolated Windows Minecraft experiment and its MCB stdio endpoint."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / 'mcserver' / 'lab'
INSTANCE = os.environ.get('MC_LAB_INSTANCE', 'main')
if INSTANCE not in ('main', 'audit'):
    raise SystemExit('MC_LAB_INSTANCE must be main or audit')
STATE = INSTALL if INSTANCE == 'main' else INSTALL / 'toolchain-audit' / 'instance'
GAME_PORT, RCON_PORT = (25565, 25575) if INSTANCE == 'main' else (25566, 25576)
SERVER = STATE / 'server'
GAME = INSTALL / 'minecraft'
VERSION = '26.3'
CLIENT_JAR = GAME / 'versions' / VERSION / f'{VERSION}.jar'
SERVER_JAR = INSTALL / f'server-{VERSION}.jar'
WORLD = SERVER / 'world'
PACK = 'lab-height'
PACK_ID = f'file/{PACK}'
MIN_Y, MAX_Y = -64, 2031

MCB_SOURCE = Path(os.environ.get('LAB_MCB_SOURCE', ROOT)).resolve()
sys.path.insert(0, str(MCB_SOURCE / 'mcp_minecraft'))

def configure():
    if 'mc' in globals():
        return globals()['mc']
    import mc

    os.environ.update(
        MC_DIR=str(GAME), MC_SERVER_DIR=str(SERVER), MC_VERSION=VERSION, MC_FLUSH_BEFORE_UNLOAD='1'
    )
    mc.MC, mc.SAVES, mc.SERVER_DIR, mc.VERSION = str(GAME), str(GAME / 'saves'), str(SERVER), VERSION
    mc.GAME_PORT, mc.RCON_PORT = GAME_PORT, RCON_PORT
    if INSTANCE == 'audit':
        props = mc.read_props()
        if (props.get('server-port', str(GAME_PORT)), props.get('rcon.port', str(RCON_PORT))) != (
            str(GAME_PORT),
            str(RCON_PORT),
        ):
            raise SystemExit('Audit instance must use game port 25566 and RCON port 25576')
    globals()['mc'] = mc
    return mc


def __getattr__(name):
    if name == 'mc':
        return configure()
    raise AttributeError(name)


def java():
    mc = configure()
    exe = next(iter(sorted((INSTALL / 'java25').glob('*/bin/java.exe'))), None)
    if exe is None:
        exe = mc.find_java()
    if mc._java_major(str(exe)) < 25:
        raise RuntimeError('Minecraft 26.3 requires Java 25 or newer')
    return str(exe)


def json_file(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def install_height_pack(world):
    with ZipFile(CLIENT_JAR) as jar:
        version = json.loads(jar.read('version.json'))['pack_version']
        overworld = json.loads(jar.read('data/minecraft/dimension_type/overworld.json'))
    data_version = [version['data_major'], version['data_minor']]
    pack = world / 'datapacks' / PACK
    json_file(pack / 'pack.mcmeta', {'pack': {'description': 'Lab build height',
                                             'min_format': data_version, 'max_format': data_version}})
    height = MAX_Y - MIN_Y + 1
    overworld.update(min_y=MIN_Y, height=height, logical_height=height)
    json_file(pack / 'data/minecraft/dimension_type/overworld.json', overworld)


def enable_height_pack(world):
    mc = configure()
    install_height_pack(world)
    path = world / 'level.dat'
    name, root = mc.nbt.load_file(path)
    packs = root['Data'].setdefault('DataPacks', mc.nbt.Compound())
    enabled = [p for p in packs.get('Enabled', ['vanilla']) if p != PACK_ID]
    disabled = [p for p in packs.get('Disabled', []) if p != PACK_ID]
    packs['Enabled'] = mc.nbt.List(mc.nbt.TAG_STRING, [*enabled, PACK_ID])
    packs['Disabled'] = mc.nbt.List(mc.nbt.TAG_STRING, disabled)
    mc.nbt.save_file(path, root, name)


@contextmanager
def lifecycle_lock():
    import msvcrt
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'lifecycle.lock').open('a+b') as handle:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('Another lab start/stop or save copy is in progress') from exc
        try:
            yield
        finally:
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def offline_world(world):
    """Hold a shared Windows byte lock overlapping Minecraft's exclusive session lock."""
    import msvcrt
    lock = world / 'session.lock'
    if not lock.exists():
        # Offline archives can omit this file. Do not create it in the source.
        yield
        return
    with lock.open('rb') as handle:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBRLCK, 1)
        except OSError as exc:
            raise RuntimeError(f'World is in use: {world}') from exc
        try:
            yield
        finally:
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def start():
    mc = configure()
    if mc.is_running():
        mc.cmd('list')  # RCON authentication can still work while the tick thread is unresponsive.
        return 'Dedicated server already running'
    eula = SERVER / 'eula.txt'
    if INSTANCE == 'audit' and not eula.exists():
        accepted = INSTALL / 'server' / 'eula.txt'
        if accepted.is_file() and 'eula=true' in accepted.read_text(encoding='utf-8').splitlines():
            SERVER.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(accepted, eula)
    if not eula.is_file() or 'eula=true' not in eula.read_text(encoding='utf-8').splitlines():
        raise RuntimeError('Read the Minecraft EULA and run setup.ps1 -AcceptEula first')
    if not SERVER_JAR.is_file():
        raise RuntimeError('Run setup.ps1 to install the dedicated server')
    runtime = java()
    heap = mc.server_heap('6G')
    fresh = not (WORLD / 'level.dat').exists()
    with offline_world(WORLD):
        props = mc.ensure_server_dir()
        props.update({'level-name': 'world', 'server-ip': '127.0.0.1', 'gamemode': 'creative',
                      'force-gamemode': 'true', 'view-distance': '4', 'simulation-distance': '3',
                      'initial-enabled-packs': f'vanilla,{PACK_ID}', 'player-idle-timeout': '0'})
        mc.write_props(props)
        install_height_pack(WORLD)
    with (SERVER / 'console.log').open('ab') as log:
        proc = subprocess.Popen(
            [runtime, '-Xms1G', heap, '-XX:ActiveProcessorCount=8', '-XX:+ExitOnOutOfMemoryError',
             '-jar', str(SERVER_JAR), '--nogui'],
            cwd=SERVER, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    started = time.monotonic()
    while time.monotonic() - started < 150:
        if proc.poll() is not None:
            raise RuntimeError('Dedicated server exited. See ' + str(SERVER / 'console.log')
                               + '\n' + '\n'.join(mc.log_tail(20)))
        if mc.is_running():
            json_file(STATE / 'server-pid.json', {'pid': proc.pid})
            if fresh:
                prepare_spawn()
            return f'Dedicated server PID {proc.pid}, ready after {time.monotonic() - started:.2f}s'
        time.sleep(0.5)
    raise TimeoutError(f'Dedicated server PID {proc.pid} has not opened RCON. See server/console.log.')


def prepare_spawn():
    mc = configure()
    with mc.loaded_area((-12, -12, 12, 12)):
        floor = mc.cmd('fill -12 96 -12 12 96 12 minecraft:smooth_stone')
        spawn = mc.cmd('setworldspawn 0 97 0')
        if not floor.startswith(('Successfully filled', 'No blocks')) or not spawn.startswith('Set the world spawn'):
            raise RuntimeError(f'Could not prepare the void-world spawn: {floor}; {spawn}')


def stop():
    mc = configure()
    result = mc.stop()
    if mc.is_running():
        raise RuntimeError(result)
    for _ in range(60):
        try:
            with offline_world(WORLD):
                return result
        except RuntimeError:
            time.sleep(1)
    raise TimeoutError('Minecraft still holds the world session lock')


def copy_world(src, dst, prepare=None):
    mc = configure()
    src, dst = src.resolve(), dst.resolve()
    if src == dst or src in dst.parents or dst in src.parents:
        raise ValueError('Source and destination must be separate world folders')
    if dst.exists():
        raise FileExistsError(dst)
    if not (src / 'level.dat').is_file():
        raise ValueError(f'Missing level.dat in {src}')
    stage = dst.with_name(f'.{dst.name}-{uuid.uuid4().hex}.partial')

    def ignore_links(directory, names):
        for name in names:
            if (Path(directory, name).lstat().st_file_attributes & 0x400):
                raise ValueError(f'Reparse point in world copy: {Path(directory, name)}')
        return {'session.lock', mc.worldfiles.JOB_WORLD_MARKER}.intersection(names)

    with offline_world(src):
        try:
            shutil.copytree(src, stage, ignore=ignore_links)
            if prepare:
                prepare(stage)
            stage.rename(dst)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return dst


def export_world(name):
    mc = configure()
    if not name or name in ('.', '..') or Path(name).name != name or ':' in name:
        raise ValueError('Export name must be a single folder name')
    if mc.is_running():
        raise RuntimeError('Stop the lab server before exporting a consistent snapshot')
    dst = STATE / 'exports' / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    return copy_world(WORLD, dst)


def import_world(source):
    mc = configure()
    if mc.is_running():
        raise RuntimeError('Stop the lab server before importing')
    stage = SERVER / f'world-import-{uuid.uuid4().hex}'
    SERVER.mkdir(parents=True, exist_ok=True)
    if source.resolve().is_relative_to(SERVER.resolve()):
        raise ValueError('Import a save from outside the live server folder')
    copy_world(source, stage, prepare=enable_height_pack)
    backup = None
    try:
        with offline_world(WORLD):
            # Windows cannot rename the world while its lock file handle is open.
            pass
        if WORLD.exists():
            archives = STATE / 'backups'
            archives.mkdir(exist_ok=True)
            backup = archives / f'world-{uuid.uuid4().hex}'
            WORLD.rename(backup)
        try:
            stage.rename(WORLD)
        except OSError:
            if backup:
                backup.rename(WORLD)
            raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return {'world': str(WORLD), 'previous_world': str(backup) if backup else None}


def status():
    mc = configure()
    running = mc.is_running()
    port = mc.read_props().get('server-port', GAME_PORT)
    return {'running': running, 'version': VERSION, 'world': str(WORLD), 'address': f'127.0.0.1:{port}',
            'players': mc.players() if running else [],
            'server_jar_installed': SERVER_JAR.is_file(), 'client_jar_installed': CLIENT_JAR.is_file()}


def serve():
    import mcp_server

    def start_tool(world=None):
        if world is not None:
            raise ValueError('Import an offline copy with lab.py import-world')
        return mcp_server.text(start())

    def stop_tool():
        return mcp_server.text(stop())

    def status_tool():
        return mcp_server.text(status())

    def export_tool(save_name):
        return mcp_server.text(str(export_world(save_name)))

    del mcp_server.TOOLS['world_import']
    del mcp_server.TOOLS['world_export']
    del mcp_server.TOOLS['world_list']
    mcp_server.TOOLS['server_start']['fn'] = start_tool
    mcp_server.TOOLS['server_start']['spec'].update(
        description=f'Start the isolated creative 26.3 lab. Join at localhost:{GAME_PORT}.',
        inputSchema={'type': 'object', 'properties': {}, 'additionalProperties': False})
    mcp_server.TOOLS['server_stop']['fn'] = stop_tool
    mcp_server.TOOLS['server_status']['fn'] = status_tool
    mcp_server.tool('world_export', 'Copy the stopped lab world into the workspace exports folder.',
                    {'save_name': {'type': 'string'}}, ('save_name',))(export_tool)

    def serialized(fn):
        def call(**kwargs):
            with lifecycle_lock():
                return fn(**kwargs)
        return call

    for name, tool in mcp_server.TOOLS.items():
        if name not in ('server_status', 'server_log'):
            tool['fn'] = serialized(tool['fn'])
    mcp_server.main()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('start', 'stop', 'mcp', 'mega-mcp', 'status'):
        actions.add_parser(action)
    actions.add_parser('export').add_argument('name')
    actions.add_parser('import-world').add_argument('source', type=Path)
    args = parser.parse_args()
    if args.action != 'mega-mcp':
        configure()
    if args.action == 'mcp':
        serve()
    elif args.action == 'mega-mcp':
        sys.path.insert(0, str(ROOT))
        from megabuild.mcp_server import main as mega_main

        mega_main()
    elif args.action == 'status':
        print(json.dumps(status(), ensure_ascii=False))
    elif args.action == 'import-world':
        with lifecycle_lock():
            print(json.dumps(import_world(args.source), ensure_ascii=False))
    else:
        with lifecycle_lock():
            print(start() if args.action == 'start' else stop() if args.action == 'stop'
                  else export_world(args.name))


if __name__ == '__main__':
    main()
