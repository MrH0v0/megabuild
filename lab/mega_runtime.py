"""Isolated Minecraft 26.3 runtime and measurements for megabuild probes."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'mcserver' / 'megabuild-audit'


def lab_config():
    if __package__:
        from . import lab
    else:
        import lab
    return lab


def audit_storage():
    config = AUDIT.parent / 'megabuild-audit-root.txt'
    try:
        storage = Path(config.read_text(encoding='utf-8').strip())
    except FileNotFoundError:
        return AUDIT
    if os.name != 'nt' or not storage.is_absolute():
        raise ValueError('The local audit root must be an absolute Windows directory')
    return storage


def is_audit_path(path, *, root=None, direct=False):
    legacy = AUDIT if root is None else root
    roots = (legacy, audit_storage()) if legacy == AUDIT else (legacy,)
    path = Path(path).resolve()
    for candidate in roots:
        base = candidate.resolve()
        if direct and path.parent == base:
            return True
        if not direct and path != base and path.is_relative_to(base):
            return True
    return False


def new_run(prefix):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', prefix):
        raise ValueError('Invalid megabuild run prefix')
    run = AUDIT / f'{prefix}-{time.strftime("%Y%m%d-%H%M%S")}-{uuid4().hex[:8]}'
    storage = audit_storage()
    if storage == AUDIT:
        run.mkdir(parents=True)
        return run
    target = storage.resolve(strict=True) / run.name
    run.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(run):
        raise FileExistsError(run)
    target.mkdir()
    try:
        import _winapi

        _winapi.CreateJunction(str(target), str(run))
        if run.resolve(strict=True) != target:
            raise RuntimeError(f'Megabuild run alias does not point to {target}')
    except OSError:
        if os.path.lexists(run):
            attributes = run.lstat().st_file_attributes
            if not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                run.rmdir()
        if not os.path.lexists(run):
            target.rmdir()
        raise
    return run


def peak_mib():
    if sys.platform != 'win32':
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak / (2**20 if sys.platform == 'darwin' else 2**10)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('faults', wintypes.DWORD), ('peak', ctypes.c_size_t),
                    ('remaining', ctypes.c_size_t * 7)]

    counters = Counters()
    counters.size = ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.size):
        raise ctypes.WinError()
    return counters.peak / 2**20


def _ports():
    with socket.socket() as game, socket.socket() as rcon:
        for server in (game, rcon):
            server.bind(('127.0.0.1', 0))
        return game.getsockname()[1], rcon.getsockname()[1]


class IsolatedServer:
    """A disposable server under a run directory, using the installed Mojang JAR."""

    def __init__(self, run, *, existing=False):
        self.run = Path(run).resolve()
        if not is_audit_path(self.run):
            raise ValueError('Probe server requires an isolated megabuild audit run directory')
        self.server = self.run / 'server'
        self.world = self.server / 'world'
        self.console = self.server / 'console.log'
        self.temp = self.run / 'java-tmp'
        self.start_offset = 0
        if existing:
            props = dict(line.split('=', 1) for line in (self.server / 'server.properties').read_text(
                encoding='utf-8').splitlines() if '=' in line and not line.startswith('#'))
            self.game_port, self.rcon_port = int(props['server-port']), int(props['rcon.port'])
            self._secret = props['rcon.password']
        else:
            self.game_port, self.rcon_port = _ports()
            self._secret = secrets.token_hex(16)

    def set_spawn(self, point, *, yaw=180):
        from megabuild.anvil import nbt, worldfiles

        with worldfiles.offline_world(self.world):
            path = self.world / 'level.dat'
            name, root = nbt.load_file(path)
            spawn = nbt.Compound(pos=nbt.IntArray(point), dimension=nbt.String('minecraft:overworld'),
                                 yaw=nbt.Float(yaw), pitch=nbt.Float(0))
            root['Data']['spawn'] = spawn
            import gzip

            worldfiles.atomic_write(path, gzip.compress(nbt.dumps(root, name)))

    def prepare(self):
        lab = lab_config()
        accepted = lab.INSTALL / 'server' / 'eula.txt'
        if not accepted.is_file() or 'eula=true' not in accepted.read_text(encoding='utf-8').splitlines():
            raise RuntimeError('The local lab must already have an accepted Minecraft EULA')
        self.server.mkdir()
        self.temp.mkdir()
        (self.server / 'eula.txt').write_text('eula=true\n', encoding='ascii')
        settings = {
            'level-name': 'world',
            'server-ip': '127.0.0.1',
            'server-port': self.game_port,
            'online-mode': 'false',
            'enable-rcon': 'true',
            'rcon.port': self.rcon_port,
            'rcon.password': self._secret,
            'gamemode': 'creative',
            'difficulty': 'peaceful',
            'view-distance': 3,
            'simulation-distance': 3,
            'initial-enabled-packs': 'vanilla,file/lab-height',
            'generate-structures': 'false',
            'level-type': 'minecraft:flat',
            'generator-settings': '{"layers":[{"block":"minecraft:air","height":1}],'
                                  '"biome":"minecraft:the_void","features":false,"lakes":false,'
                                  '"structure_overrides":[]}',
            'pause-when-empty-seconds': -1,
            'sync-chunk-writes': 'false',
            'max-tick-time': -1,
            'enable-query': 'false',
            'enable-management-server': 'false',
        }
        (self.server / 'server.properties').write_text(
            ''.join(f'{key}={value}\n' for key, value in settings.items()), encoding='ascii')
        lab.install_height_pack(self.world)

    def check_ports(self):
        try:
            with socket.socket() as game, socket.socket() as rcon:
                game.bind(('127.0.0.1', self.game_port))
                rcon.bind(('127.0.0.1', self.rcon_port))
        except OSError:
            self._rebind_ports()

    def _rebind_ports(self):
        from megabuild.anvil import worldfiles

        ports = _ports()
        path = self.server / 'server.properties'
        data = path.read_text(encoding='utf-8')
        for key, port in zip(('server-port', 'rcon.port'), ports):
            data = re.sub(rf'(?m)^{re.escape(key)}=.*$', f'{key}={port}', data)
        worldfiles.atomic_write(path, data.encode('utf-8'))
        self.game_port, self.rcon_port = ports

    @contextmanager
    def running(self, wait=150):
        from contextlib import ExitStack

        self.check_ports()
        self.start_offset = None
        with ExitStack() as stack:
            try:
                connection = stack.enter_context(self._boot(wait))
            except (RuntimeError, TimeoutError):
                if self.start_offset is None:
                    raise
                with self.console.open('rb') as log:
                    log.seek(self.start_offset)
                    if not re.search(
                        rb'failed to bind|address already in use|failed to start.*listener', log.read(), re.I
                    ):
                        raise
                self._rebind_ports()
                connection = stack.enter_context(self._boot(wait))
            yield connection

    @contextmanager
    def _boot(self, wait):
        lab = lab_config()
        command = [lab.java(), f'-Djava.io.tmpdir={self.temp}', f'-Djna.tmpdir={self.temp}',
                   '-Doshi.os.windows.hkeyperfdata=false',
                   '-Xms512M', lab.mc.server_heap('6G'), '-XX:ActiveProcessorCount=6',
                   '-XX:+ExitOnOutOfMemoryError', '-jar', str(lab.SERVER_JAR), '--nogui']
        options = {}
        if os.name == 'nt':
            options['creationflags'] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        with self.console.open('ab') as log:
            self.start_offset = log.tell()
            process = subprocess.Popen(command, cwd=self.server, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT, **options)
        connection = None
        try:
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'Minecraft exited with code {process.returncode}. See {self.console}')
                try:
                    connection = lab.mc.Rcon('127.0.0.1', self.rcon_port, self._secret, timeout=15)
                except (OSError, lab.mc.RconError):
                    time.sleep(0.3)
                else:
                    break
            if connection is None:
                raise TimeoutError(f'Isolated Minecraft did not start. See {self.console}')
            yield connection
        finally:
            try:
                if connection is not None:
                    try:
                        connection.command('stop')
                    except lab.mc.RconError:
                        pass
                    finally:
                        connection.close()
                if process.poll() is None:
                    if connection is None:
                        process.terminate()
                    process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise RuntimeError(f'Minecraft did not shut down normally. See {self.console}') from None
            if connection is not None and process.returncode:
                raise RuntimeError(f'Minecraft shutdown returned {process.returncode}. See {self.console}')

    def log_errors(self, since_offset=None):
        count, first = 0, []
        with self.console.open(encoding='utf-8', errors='replace') as log:
            log.seek(self.start_offset if since_offset is None else since_offset)
            for number, line in enumerate(log, 1):
                if re.search(r'(?i)/(?:error|fatal)\]|(?:chunk|region).*(?:reset|regenerat|invalid|corrupt)', line):
                    count += 1
                    if len(first) < 20:
                        first.append(number)
        return count, first

    def write_report(self, name, data):
        path = self.run / name
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return path
