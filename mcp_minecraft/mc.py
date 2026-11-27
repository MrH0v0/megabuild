"""Core: local Minecraft dedicated server, RCON client, world-file reader, preview renders.

Everything is auto-detected; override with environment variables:
  MC_DIR         .minecraft folder              (default: OS standard location)
  MC_VERSION     game version to run, e.g. 26.3 (default: newest installed release)
  JAVA           path to java / java.exe        (default: launcher's bundled runtime)
  MC_SERVER_DIR  where the server lives         (default: <repo>/mcserver)
"""
import glob, io, json, math, os, platform, re, secrets, shutil, socket, struct, subprocess, sys, tempfile, time, uuid, zipfile
from collections import Counter
from contextlib import closing, ExitStack
from hashlib import sha256
from itertools import chain
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import nbt  # noqa: E402
import worldfiles  # noqa: E402
from blockcolors import color  # noqa: E402
from worldview import ORTHO_VIEWS  # noqa: E402

OS = {'Windows': 'windows', 'Darwin': 'osx'}.get(platform.system(), 'linux')


def _default_mc_dir():
    if OS == 'windows':
        return os.path.join(os.environ.get('APPDATA', ''), '.minecraft')
    if OS == 'osx':
        return os.path.expanduser('~/Library/Application Support/minecraft')
    return os.path.expanduser('~/.minecraft')


MC = os.environ.get('MC_DIR') or _default_mc_dir()
SAVES = os.path.join(MC, 'saves')
SERVER_DIR = os.environ.get('MC_SERVER_DIR') or os.path.join(ROOT, 'mcserver')
MAPS_DIR = os.path.join(ROOT, 'maps')          # bundled maps (.zip) that ship with the repo
GAME_PORT = 25565
RCON_PORT = 25575
EXPORT_MARKER = '.mcp_export'
MAX_FILL_BLOCKS = 32_768


class SetupError(Exception):
    pass


def installed_versions():
    """Vanilla versions with jar+json present, newest first: [(id, type, releaseTime)]."""
    out = []
    vdir = os.path.join(MC, 'versions')
    if not os.path.isdir(vdir):
        return out
    for v in os.listdir(vdir):
        j = os.path.join(vdir, v, v + '.json')
        if not (os.path.exists(j) and os.path.exists(os.path.join(vdir, v, v + '.jar'))):
            continue
        try:
            d = json.load(open(j, encoding='utf-8'))
        except Exception:
            continue
        if d.get('inheritsFrom') or d.get('mainClass', '') != 'net.minecraft.client.main.Main':
            continue  # modded / OptiFine / Fabric profiles
        out.append((v, d.get('type', ''), d.get('releaseTime', '')))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def pick_version():
    v = os.environ.get('MC_VERSION')
    if v:
        return v
    vs = installed_versions()
    rel = [x for x in vs if x[1] == 'release']
    if rel:
        return rel[0][0]
    if vs:
        return vs[0][0]
    return None


VERSION = pick_version()


def version_json():
    if not VERSION:
        raise SetupError(f'No Minecraft version found in {MC}\\versions. Launch the game version you want once '
                         f'from the Minecraft Launcher, or set MC_DIR / MC_VERSION.')
    p = os.path.join(MC, 'versions', VERSION, VERSION + '.json')
    if not os.path.exists(p):
        raise SetupError(f'Version {VERSION} is not installed in {MC}. Launch it once from the Minecraft Launcher.')
    return json.load(open(p, encoding='utf-8'))


def _java_major(java):
    try:
        out = subprocess.run([java, '-version'], capture_output=True, text=True, timeout=20).stderr
        m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
        if m:
            major = int(m.group(1))
            return int(m.group(2)) if major == 1 else major
    except Exception:
        pass
    return 0


def find_java():
    if os.environ.get('JAVA'):
        return os.environ['JAVA']
    d = version_json()
    comp = d.get('javaVersion', {}).get('component', 'java-runtime-delta')
    need = d.get('javaVersion', {}).get('majorVersion', 21)
    exe = 'java.exe' if OS == 'windows' else 'java'
    roots = [os.path.join(MC, 'runtime')]
    if OS == 'windows':
        la = os.environ.get('LOCALAPPDATA', '')
        roots += [os.path.join(la, 'Packages', 'Microsoft.4297127D64EC6_8wekyb3d8bbwe', 'LocalCache', 'Local', 'runtime'),
                  r'C:\Program Files (x86)\Minecraft Launcher\runtime',
                  r'C:\Program Files\Minecraft Launcher\runtime',
                  os.path.join(la, 'Programs', 'Minecraft Launcher', 'runtime')]
    for r in roots:
        hits = glob.glob(os.path.join(r, comp, '**', 'bin', exe), recursive=True)
        if hits:
            return sorted(hits, key=len)[0]
    sys_java = shutil.which('java')
    if sys_java and _java_major(sys_java) >= need:
        return sys_java
    raise SetupError(f'Java {need} not found. Launch Minecraft {VERSION} once from the official launcher '
                     f'(it downloads the right Java), or install Java {need} and/or set JAVA=path\\to\\java.')


# ====================================================================== RCON
class RconError(Exception):
    pass


class Rcon:
    """Minecraft RCON (Source RCON protocol). Incoming command max ~1446 bytes."""

    def __init__(self, host, port, password, timeout=10):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.next_id = 1
        try:
            self.s.settimeout(timeout)
            rid = self._send(3, password)
            pid, _, _ = self._recv()
            if pid != rid:
                raise RconError('RCON auth failed')
        except BaseException:
            self.close()
            raise

    def _send(self, typ, body):
        rid = self.next_id
        self.next_id += 1
        data = struct.pack('<ii', rid, typ) + body.encode('utf-8') + b'\x00\x00'
        self.s.sendall(struct.pack('<i', len(data)) + data)
        return rid

    def _read(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise RconError('connection closed')
            buf.extend(chunk)
        return buf

    def _recv(self):
        (ln,) = struct.unpack('<i', self._read(4))
        if not 10 <= ln <= 65_536:
            raise RconError(f'Invalid RCON packet length: {ln}')
        data = self._read(ln)
        if data[-2:] != b'\x00\x00':
            raise RconError('Invalid RCON packet terminator')
        rid, typ = struct.unpack('<ii', data[:8])
        return rid, typ, data[8:-2].decode('utf-8', 'replace')

    def command(self, cmd):
        if len(cmd.encode('utf-8')) > 1440:
            raise RconError('command too long for RCON (max ~1440 bytes); split it or use a datapack function')
        # Minecraft reads one packet per socket read, so never pipeline packets.
        # Vanilla splits replies at 4096 Java String units, not at 4096 UTF-8 bytes.
        timeout = self.s.gettimeout()
        rid = self._send(2, cmd)
        out = []
        try:
            while True:
                pid, _, body = self._recv()
                if pid != rid:
                    continue
                out.append(body)
                if len(body.encode('utf-16-le')) < 8192:
                    break
                self.s.settimeout(0.5 if timeout is None else min(timeout, 0.5))
        except socket.timeout:
            if not out:
                raise
        finally:
            self.s.settimeout(timeout)
        return ''.join(out)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


# ====================================================================== server management
def _props_path():
    return os.path.join(SERVER_DIR, 'server.properties')


def read_props():
    p = {}
    if os.path.exists(_props_path()):
        for line in open(_props_path(), encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                p[k] = v
    return p


def write_props(p):
    with open(_props_path(), 'w', encoding='utf-8') as f:
        f.write('#Minecraft server properties (managed by mcp_minecraft)\n')
        for k, v in p.items():
            f.write(f'{k}={v}\n')


def ensure_server_dir():
    os.makedirs(SERVER_DIR, exist_ok=True)
    eula = os.path.join(SERVER_DIR, 'eula.txt')
    if not os.path.exists(eula):
        # Same Minecraft EULA the user accepted for the game (https://aka.ms/MinecraftEULA)
        open(eula, 'w').write('eula=true\n')
    p = read_props()
    defaults = {
        'level-name': 'world',
        'server-ip': '127.0.0.1',          # only this computer can connect
        'server-port': str(GAME_PORT),
        'online-mode': 'false',
        'white-list': 'false',             # 26.x enables it by default; the server is localhost-only anyway
        'enable-rcon': 'true',
        'rcon.port': str(RCON_PORT),
        'gamemode': 'creative',
        'difficulty': 'peaceful',
        'spawn-protection': '0',
        'view-distance': '12',
        'simulation-distance': '6',
        'motd': 'MCP build server',
        'level-type': 'minecraft\\:flat',
        'generator-settings': '{"layers"\\:[{"block"\\:"minecraft\\:air","height"\\:1}],"biome"\\:"minecraft\\:the_void","features"\\:false,"lakes"\\:false,"structure_overrides"\\:[]}',
        'generate-structures': 'false',
        'op-permission-level': '4',
    }
    for k, v in defaults.items():
        p.setdefault(k, v)
    p['enable-rcon'] = 'true'
    if not p.get('rcon.password'):
        p['rcon.password'] = secrets.token_hex(12)
    write_props(p)
    return p


def world_dir():
    return os.path.join(SERVER_DIR, read_props().get('level-name', 'world'))


def classpath():
    """The client jar contains the dedicated server; reuse the launcher's downloaded libraries."""
    d = version_json()
    cp = []
    missing = 0
    for lib in d['libraries']:
        rules = lib.get('rules')
        if rules:
            ok = False
            for r in rules:
                osn = r.get('os', {}).get('name')
                if osn is None or osn == OS:
                    ok = r['action'] == 'allow'
            if not ok:
                continue
        art = lib.get('downloads', {}).get('artifact')
        if art:
            path = os.path.join(MC, 'libraries', art['path'])
            if os.path.exists(path):
                cp.append(path)
            else:
                missing += 1
    if missing > 5:
        raise SetupError(f'{missing} libraries of {VERSION} are missing. Launch {VERSION} once from the launcher.')
    cp.append(os.path.join(MC, 'versions', VERSION, VERSION + '.jar'))
    return os.pathsep.join(cp)


def rcon():
    p = read_props()
    password = p.get('rcon.password')
    if not password:
        raise RconError('RCON is not configured for this server directory')
    return Rcon('127.0.0.1', int(p.get('rcon.port', RCON_PORT)), password)


def is_running():
    try:
        r = rcon()
        r.close()
        return True
    except (OSError, RconError):
        return False


def cmd(command):
    r = rcon()
    try:
        return r.command(command.lstrip('/'))
    finally:
        r.close()


def _command_results(commands):
    r = rcon()
    try:
        for c in commands:
            c = c.strip()
            if not c or c.startswith('#'):
                continue
            yield c, r.command(c.lstrip('/'))
    finally:
        r.close()


def cmds(commands):
    return list(_command_results(commands))


def forced_chunks(connection):
    result = connection.command('forceload query')
    chunks = {(int(x), int(z)) for x, z in re.findall(r'\[(-?\d+), (-?\d+)\]', result)}
    count = re.match(r'(\d+) force loaded chunk', result)
    if result.startswith('No force loaded chunks') and not chunks:
        return chunks
    if count and int(count[1]) == len(chunks):
        return chunks
    raise RconError('Incomplete force-load query; cannot preserve existing chunk tickets')


def flush_world(connection):
    result = connection.command('save-all flush')
    if 'Saved the game' not in result:
        raise RconError(f'Could not flush block writes: {result}')


class loaded_area:
    """Temporarily force-load the chunks of one or more XZ boxes (needed when no player is nearby)."""

    def __init__(self, *boxes):
        self.areas = []
        self.expected_snapshot = None
        for (x1, z1, x2, z2) in boxes:
            x1, x2 = sorted((x1, x2)); z1, z2 = sorted((z1, z2))
            cx1, cx2, cz1, cz2 = x1 >> 4, x2 >> 4, z1 >> 4, z2 >> 4
            for a in range(cx1, cx2 + 1, 16):          # <=256 chunks per forceload command
                for b in range(cz1, cz2 + 1, 16):
                    self.areas.append((a, b, min(a + 15, cx2), min(b + 15, cz2)))

    @staticmethod
    def _force(r, action, a, b, c, d):
        return r.command(f'forceload {action} {a * 16} {b * 16} {c * 16 + 15} {d * 16 + 15}')

    def _remove(self, r):
        for area in self.added:
            self._force(r, 'remove', *area)

    def expect_revision(self, bounds, revision):
        if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{64}', revision):
            raise ValueError('expected_revision must be the world_revision from a render of the write bounds')
        self.expected_snapshot = bounds, revision

    def __enter__(self):
        with ExitStack() as operations:
            operations.enter_context(worldfiles.instance_lock(SERVER_DIR))
            if self.expected_snapshot is not None:
                bounds, expected = self.expected_snapshot
                with closing(rcon()) as connection:
                    flush_world(connection)
                if WorldSnapshot(bounds, 'minecraft:overworld').capture_revision() != expected:
                    raise ValueError('World revision conflict. Render the write bounds again before replacing blocks.')
            self._load_chunks()
            self.operations = operations.pop_all()
        return self

    def _load_chunks(self, *, remember=None, cancelled=None):
        """Load with the instance lock held. Record ticket intent before sending an add."""
        self.added = []
        r = rcon()
        try:
            reserved = forced_chunks(r)
            pending = set()
            batches = []
            for a, b, c, d in self.areas:
                area = {(x, z) for x in range(a, c + 1) for z in range(b, d + 1)}
                pending.update(area)
                fresh = area - reserved
                if fresh == area:
                    batches.append((a, b, c, d))
                else:
                    batches.extend((x, z, x, z) for x, z in sorted(fresh))
                reserved.update(fresh)
            if remember is not None:
                remember(batches)
            for batch in batches:
                if cancelled is not None and cancelled():
                    return
                self.added.append(batch)
                response = self._force(r, 'add', *batch)
                if not response.lower().startswith('marked'):
                    raise RconError(f'Cannot force-load chunk range {batch}: {response}')
            deadline = time.monotonic() + 30
            while pending:
                for cx, cz in sorted(pending):
                    if cancelled is not None and cancelled():
                        return
                    pos = f'{cx * 16} 0 {cz * 16}'
                    # /execute if loaded tests a stronger ticking status than /fill needs in 26.3.
                    # A self-comparison succeeds once the chunk can serve block reads.
                    out = r.command(f'execute if blocks {pos} {pos} {pos} all')
                    if out.lower().startswith('test passed'):
                        pending.remove((cx, cz))
                    elif 'not loaded' not in out.lower():
                        raise RconError(f'Chunk readiness probe failed at {cx}, {cz}: {out}')
                if pending:
                    if time.monotonic() >= deadline:
                        raise RconError(f'{len(pending)} chunk(s) not ready after 30 seconds')
                    time.sleep(0.2)
        except BaseException:
            try:
                self._remove(r)
            except (OSError, RconError) as cleanup:
                raise RconError(f'Chunk load failed and force-load cleanup also failed: {cleanup}')
            raise
        finally:
            r.close()
    def __exit__(self, *exc):
        with self.operations:
            self._unload_chunks()

    def _unload_chunks(self):
        if self.added:
            r = rcon()
            try:
                try:
                    # Once tickets are removed, 26.3 can unload a changed chunk before
                    # a subsequent render's save-all flush sees it.
                    if os.environ.get('MC_FLUSH_BEFORE_UNLOAD') == '1':
                        flush_world(r)
                finally:
                    self._remove(r)
            finally:
                r.close()


def log_tail(n=60, contains=None):
    path = os.path.join(SERVER_DIR, 'logs', 'latest.log')
    if n <= 0:
        return []
    try:
        file = open(path, 'rb')
    except FileNotFoundError:
        return []
    pattern = contains.lower() if contains else None
    matches, partial = [], []
    first = True
    with file:
        end = file.seek(0, os.SEEK_END)
        while end:
            start = max(0, end - 65_536)
            file.seek(start)
            lines = file.read(end - start).split(b'\n')
            end = start
            if len(lines) == 1 and start:
                partial.append(lines[0])
                continue
            if partial:
                lines[-1] += b''.join(reversed(partial))
            partial = [lines[0]] if start else []
            for raw in reversed(lines[1:] if start else lines):
                if first:
                    first = False
                    if not raw:
                        continue  # A final newline terminates the last line.
                line = raw.removesuffix(b'\r').decode('utf-8', errors='replace')
                if pattern is None or pattern in line.lower():
                    matches.append(line)
                    if len(matches) == n:
                        return matches[::-1]
    return matches[::-1]


def bundled_maps():
    if not os.path.isdir(MAPS_DIR):
        return []
    return sorted(f[:-4] for f in os.listdir(MAPS_DIR) if f.lower().endswith('.zip'))


def import_world(name):
    """Copy a world into the server: a folder in .minecraft/saves, or a bundled map from maps/<name>.zip."""
    with worldfiles.instance_lock(SERVER_DIR):
        if is_running():
            raise ValueError('Stop the server before importing a world')
        return _import_world(name)


def _checked_level(world):
    file = world / 'level.dat'
    if not file.is_file():
        raise ValueError(f'World has no level.dat: {world}')
    name, level = nbt.load_file(file)
    if not isinstance(level.get('Data'), nbt.Compound):
        raise ValueError(f'Invalid world metadata: {file}')
    return name, level


def _import_world(name):
    name = worldfiles.leaf_name(name, 'World name')
    src, archive = Path(SAVES, name), Path(MAPS_DIR, name + '.zip')
    if not src.is_dir() and not archive.is_file():
        raise FileNotFoundError(f'No world named {name!r} in saves or bundled maps')
    dst = Path(world_dir())
    src_path, dst_path = src.resolve(), dst.resolve()
    if src_path == dst_path or src_path in dst_path.parents or dst_path in src_path.parents:
        raise ValueError('Source and destination must be separate world folders')
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.mcb-import-', dir=dst.parent) as staging:
        stage = Path(staging) / 'world'
        if src.is_dir():
            worldfiles.copy_world(src, stage)
        else:
            with zipfile.ZipFile(archive) as bundle:
                for item in bundle.namelist():
                    parts = item.replace('\\', '/').split('/')
                    if not parts[0] or '..' in parts or any(':' in part for part in parts):
                        raise ValueError(f'Invalid path in bundled map: {item}')
                bundle.extractall(stage)
            levels = sorted(stage.rglob('level.dat'), key=lambda p: (len(p.parts), p.as_posix()))
            if not levels:
                raise ValueError('Bundled map has no level.dat')
            stage = levels[0].parent
        _checked_level(stage)
        backup = None
        if dst.exists():
            bdir = Path(SERVER_DIR, 'backups')
            bdir.mkdir(exist_ok=True)
            backup = bdir / f'world-{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}'
        worldfiles.publish_world(stage, dst, backup)
    return str(dst)


def start(world=None, wait=180):
    with worldfiles.instance_lock(SERVER_DIR):
        return _start(world, wait)


def _start(world, wait):
    if is_running():
        return 'already running'
    java = find_java()
    cp = classpath()
    ensure_server_dir()
    if world:
        _import_world(world)
    elif not os.path.exists(world_dir()) and bundled_maps():
        _import_world(bundled_maps()[0])
    kw = {}
    if OS == 'windows':
        kw['creationflags'] = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    else:
        kw['start_new_session'] = True
    proc = subprocess.Popen([java, '-Xms1G', '-Xmx4G', '-cp', cp, 'net.minecraft.server.Main', '--nogui'],
                            cwd=SERVER_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, **kw)
    t0 = time.time()
    while time.time() - t0 < wait:
        if proc.poll() is not None:
            raise RuntimeError('server exited:\n' + '\n'.join(log_tail(30)))
        if is_running():
            return f'started in {time.time() - t0:.0f}s (pid {proc.pid})'
        time.sleep(1)
    raise TimeoutError('server did not come up:\n' + '\n'.join(log_tail(30)))


def stop(wait=60):
    with worldfiles.instance_lock(SERVER_DIR):
        return _stop(wait)


def _stop(wait):
    if not is_running():
        return 'not running'
    try:
        cmd('stop')
    except (OSError, RconError):
        pass
    t0 = time.time()
    while time.time() - t0 < wait:
        if not is_running():
            time.sleep(2)
            return 'stopped'
        time.sleep(1)
    return 'stop requested, still shutting down'


def export_world(save_name, overwrite=False):
    name = worldfiles.leaf_name(save_name, 'Export name')
    with worldfiles.instance_lock(SERVER_DIR):
        if is_running():
            raise ValueError('Stop the server before exporting a consistent world copy')
        src, dst = Path(world_dir()), Path(SAVES, name)
        if not src.is_dir():
            raise FileNotFoundError('Server has no world yet')
        src_path, dst_path = src.resolve(), dst.resolve()
        if src_path == dst_path or src_path in dst_path.parents or dst_path in src_path.parents:
            raise ValueError('Source and destination must be separate world folders')
        marker = dst / EXPORT_MARKER
        replace_export = overwrite and not worldfiles.is_link(dst) and not worldfiles.is_link(marker) and marker.is_file()
        if os.path.lexists(dst) and not replace_export:
            suffix = 2
            while os.path.lexists(dst.with_name(f'{name} ({suffix})')):
                suffix += 1
            dst = dst.with_name(f'{name} ({suffix})')
        dst.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.mcb-export-', dir=dst.parent) as staging:
            stage = Path(staging) / 'world'
            worldfiles.copy_world(src, stage)
            root_name, level = _checked_level(stage)
            level['Data']['LevelName'] = nbt.String(dst.name)
            nbt.save_file(stage / 'level.dat', level, root_name)
            (stage / EXPORT_MARKER).write_text('exported by mcp_minecraft\n', encoding='utf-8')
            backup = None
            if replace_export:
                backups = dst.parent / '.mcb-export-backups'
                if worldfiles.is_link(backups):
                    raise ValueError('Export backup directory is a link')
                backups.mkdir(exist_ok=True)
                backup = backups / uuid.uuid4().hex
            worldfiles.publish_world(stage, dst, backup)
            if backup is not None:
                shutil.rmtree(backup, ignore_errors=True)
        return str(dst)


# ====================================================================== players
NUM = r'(-?\d+(?:\.\d+)?(?:[eE]-?\d+)?)[dfDF]?'


def players():
    out = cmd('list')
    m = re.search(r'online:\s*(.*)$', out)
    if not m or not m.group(1).strip():
        return []
    return [p.strip() for p in m.group(1).split(',') if p.strip()]


def entity_floats(name, path):
    out = cmd(f'data get entity {name} {path}')
    return [float(x) for x in re.findall(NUM, out.split(':', 1)[-1])]


def player_info(name=None, look=True):
    names = players()
    if not names:
        return {'online': []}
    if name is None:
        name = names[0]
    else:
        if not isinstance(name, str):
            raise ValueError('Player name must be a string')
        player = next((online for online in names if online.casefold() == name.casefold()), None)
        if player is None:
            raise ValueError(f'Player {name!r} is not online')
        name = player
    pos = entity_floats(name, 'Pos')
    rot = entity_floats(name, 'Rotation')
    dim = cmd(f'data get entity {name} Dimension')
    gm = cmd(f'data get entity {name} playerGameType')
    info = {'online': names, 'player': name,
            'pos': [round(v, 2) for v in pos], 'block_pos': [math.floor(v) for v in pos],
            'yaw': round(rot[0], 1) if rot else None, 'pitch': round(rot[1], 1) if len(rot) > 1 else None,
            'facing': facing(rot[0]) if rot else None,
            'dimension': dim.split(':', 1)[-1].strip().strip('"'), 'gamemode_raw': gm.split(':', 1)[-1].strip()}
    if look and len(pos) == 3 and len(rot) == 2:
        cmd('save-all flush')
        time.sleep(0.4)
        hit = raycast(WorldReader(dimension=info['dimension']), pos[0], pos[1] + 1.62, pos[2], rot[0], rot[1])
        info['looking_at'] = hit
    return info


def facing(yaw):
    yaw = (yaw % 360 + 360) % 360
    return ['south (+Z)', 'west (-X)', 'north (-Z)', 'east (+X)'][int((yaw + 45) // 90) % 4]


def raycast(wr, x, y, z, yaw, pitch, maxd=96):
    ry, rp = math.radians(yaw), math.radians(pitch)
    dx, dy, dz = -math.sin(ry) * math.cos(rp), -math.sin(rp), math.cos(ry) * math.cos(rp)
    last = None
    t = 0.0
    while t < maxd:
        bx, by, bz = math.floor(x + dx * t), math.floor(y + dy * t), math.floor(z + dz * t)
        if (bx, by, bz) != last:
            n = wr.block(bx, by, bz)
            if n and not n.startswith('minecraft:air') and not n.startswith('minecraft:cave_air'):
                return {'block': n, 'pos': [bx, by, bz], 'distance': round(t, 1),
                        'place_pos': list(last) if last else None}
            last = (bx, by, bz)
        t += 0.05
    return None


# ====================================================================== world reader
def _entry_name(e):
    if isinstance(e, str):
        return e
    if '' in e and len(e) == 1:
        return _entry_name(e[''])
    name = e.get('Name') or e.get('id') or 'minecraft:air'
    props = e.get('Properties') or e.get('properties')
    if props:
        name += '[' + ','.join(f'{k}={v}' for k, v in sorted(props.items())) + ']'
    return name


_UNIFORM_SECTION = np.broadcast_to(np.int32(0), (16, 16, 16))


def dimension_region(world, dimension):
    if not isinstance(dimension, str):
        raise ValueError('Dimension must be a resource location such as minecraft:overworld')
    if ':' in dimension:
        namespace, location = dimension.split(':', 1)
    elif '/' in dimension:
        namespace, location = dimension.split('/', 1)  # older Python API form
    else:
        namespace, location = 'minecraft', dimension
    segments = location.split('/')
    if any(s in ('.', '..') or not re.fullmatch(r'[a-z0-9_.-]+', s) for s in (namespace, *segments)):
        raise ValueError('Invalid dimension resource location')
    key = f'{namespace}:{location}'
    region = os.path.join(world, 'dimensions', namespace, *segments, 'region')
    legacy = {'minecraft:overworld': '', 'minecraft:the_nether': 'DIM-1', 'minecraft:the_end': 'DIM1'}
    if key in legacy and not os.path.isdir(region):
        old_region = os.path.join(world, legacy[key], 'region')
        if os.path.isdir(old_region):
            region = old_region
    return key, region


class WorldReader:
    """Reads blocks straight from the server's region files (call save-all flush first)."""

    def __init__(self, wdir=None, dimension='minecraft:overworld', *, strict=True):
        self.wdir = wdir or world_dir()
        self.dimension, self.rdir = dimension_region(self.wdir, dimension)
        self.chunks = {}
        self.strict = strict

    def _read_chunk(self, path, cx, cz):
        return nbt.read_chunk(path, cx & 31, cz & 31)

    def chunk(self, cx, cz):
        key = (cx, cz)
        if key in self.chunks:
            return self.chunks[key]
        path = os.path.join(self.rdir, f'r.{cx >> 5}.{cz >> 5}.mca')
        res = None
        if os.path.exists(path):
            try:
                c = self._read_chunk(path, cx, cz)
            except FileNotFoundError:
                c = None
            except Exception as exc:
                if self.strict:
                    raise OSError(f'Cannot read chunk ({cx}, {cz}) in {path}: {exc}') from exc
                c = None
            if c is not None:
                ymin = c.get('yPos', -4) * 16
                secs = {}
                for s in c.get('sections', []):
                    bs = s.get('block_states')
                    if not bs:
                        continue
                    pal = [_entry_name(e) for e in bs['palette']]
                    if 'data' not in bs:
                        arr = _UNIFORM_SECTION
                    else:
                        bits = max(4, math.ceil(math.log2(len(pal))))
                        vpl = 64 // bits
                        longs = np.array(bs['data'], np.int64).view(np.uint64)
                        arr = ((longs[:, None] >> (np.arange(vpl, dtype=np.uint64) * np.uint64(bits)))
                               & np.uint64((1 << bits) - 1)).reshape(-1)[:4096].astype(np.int32)
                    secs[int(s['Y'])] = (arr.reshape(16, 16, 16), pal)  # [y, z, x]
                res = (ymin, secs)
        self.chunks[key] = res
        return res

    def block(self, x, y, z):
        c = self.chunk(x >> 4, z >> 4)
        if c is None:
            return None
        sec = c[1].get(y >> 4)
        if sec is None:
            return 'minecraft:air'
        arr, pal = sec
        return pal[arr[y & 15, z & 15, x & 15]]

    def box(self, x1, y1, z1, x2, y2, z2):
        """-> (ids[x,y,z] int32, palette list)."""
        x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
        out = np.zeros((x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1), np.int32)
        gidx = {'minecraft:air': 0}
        for (ax, ay, az), indices, palette in self._box_sections(x1, y1, z1, x2, y2, z2):
            remap = np.array([gidx.setdefault(p, len(gidx)) for p in palette], np.int32)
            w, h, d = indices.shape
            dx, dy, dz = ax - x1, ay - y1, az - z1
            out[dx:dx + w, dy:dy + h, dz:dz + d] = remap[indices]
        return out, list(gidx)

    def _allocated_chunks(self, x1, z1, x2, z2):
        min_x, max_x, min_z, max_z = x1 >> 4, x2 >> 4, z1 >> 4, z2 >> 4
        rx1, rx2, rz1, rz2 = x1 >> 9, x2 >> 9, z1 >> 9, z2 >> 9
        if (rx2 - rx1 + 1) * (rz2 - rz1 + 1) <= 32:
            regions = ((rx, rz) for rx in range(rx1, rx2 + 1) for rz in range(rz1, rz2 + 1))
        else:
            regions = []
            try:
                with os.scandir(self.rdir) as listing:
                    for entry in listing:
                        match = re.fullmatch(r'r\.(-?\d+)\.(-?\d+)\.mca', entry.name)
                        if match:
                            rx, rz = map(int, match.groups())
                            if rx1 <= rx <= rx2 and rz1 <= rz <= rz2:
                                regions.append((rx, rz))
            except FileNotFoundError:
                return

        for rx, rz in regions:
            path = os.path.join(self.rdir, f'r.{rx}.{rz}.mca')
            try:
                slots = nbt.region_slots(path)
            except FileNotFoundError:
                continue
            except (ValueError, OSError) as exc:
                if self.strict:
                    raise OSError(f'Cannot read region location table in {path}: {exc}') from exc
                continue
            for x, z in slots:
                cx, cz = rx * 32 + x, rz * 32 + z
                if min_x <= cx <= max_x and min_z <= cz <= max_z:
                    yield cx, cz

    def sections(self, x1, y1, z1, x2, y2, z2, *, depth_axis=None, high_first=True):
        """Stream sparse sections, optionally ordered along chunk axis X or Z."""
        chunks = list(self._allocated_chunks(x1, z1, x2, z2))
        if depth_axis is not None:
            chunks.sort(key=lambda pair: pair[depth_axis], reverse=high_first)
        yield from self._box_sections(x1, y1, z1, x2, y2, z2, retain_chunks=False, chunks=chunks)

    def _box_sections(self, x1, y1, z1, x2, y2, z2, *, retain_chunks=True, chunks=None):
        if chunks is None:
            chunks = ((cx, cz) for cx in range(x1 >> 4, (x2 >> 4) + 1)
                      for cz in range(z1 >> 4, (z2 >> 4) + 1))
        for cx, cz in chunks:
            chunk = self.chunk(cx, cz)
            if not retain_chunks:
                self.chunks.pop((cx, cz), None)
            if chunk is None:
                continue
            ax0, ax1 = max(x1, cx * 16), min(x2, cx * 16 + 15)
            az0, az1 = max(z1, cz * 16), min(z2, cz * 16 + 15)
            for sy, (arr, pal) in chunk[1].items():
                ys0, ys1 = sy * 16, sy * 16 + 15
                if ys1 < y1 or ys0 > y2:
                    continue
                ay0, ay1 = max(y1, ys0), min(y2, ys1)
                blk = arr[ay0 - ys0:ay1 - ys0 + 1, az0 - cz * 16:az1 - cz * 16 + 1, ax0 - cx * 16:ax1 - cx * 16 + 1]
                yield (ax0, ay0, az0), blk.transpose(2, 0, 1), pal

    def summary(self, x1, y1, z1, x2, y2, z2):
        size = [x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1]
        remaining = math.prod(size)
        counts = Counter()
        lo, hi = [x2, y2, z2], [x1, y1, z1]
        has_blocks = False
        air = {'minecraft:air', 'minecraft:cave_air', 'minecraft:void_air'}
        for origin, indices, palette in self._box_sections(x1, y1, z1, x2, y2, z2, retain_chunks=False):
            remaining -= indices.size
            if len(palette) == 1:
                counts[palette[0]] += indices.size
                if palette[0] in air:
                    continue
                limits = [(start, start + span - 1) for start, span in zip(origin, indices.shape)]
            else:
                values, frequency = np.unique(indices, return_counts=True)
                for value, count in zip(values, frequency):
                    counts[palette[value]] += int(count)
                occupied = np.array([name not in air for name in palette])[indices]
                if not occupied.any():
                    continue
                limits = []
                for dim, start in enumerate(origin):
                    cells = np.flatnonzero(occupied.any(axis=tuple(i for i in range(3) if i != dim)))
                    limits.append((start + int(cells[0]), start + int(cells[-1])))
            has_blocks = True
            for dim, (first, last) in enumerate(limits):
                lo[dim] = min(lo[dim], first)
                hi[dim] = max(hi[dim], last)
        if remaining:
            counts['minecraft:air'] += remaining
        return {'size': size, 'counts': dict(counts.most_common()), 'non_air_bounds': lo + hi if has_blocks else None}

    def column_tops(self, x1, y1, z1, x2, y2, z2):
        """Highest visible block in each column, with heights relative to y1."""
        size = (x2 - x1 + 1, z2 - z1 + 1)
        heights = np.full(size, -1, np.int32)
        blocks = np.zeros(size, np.int32)
        palette_index = {'minecraft:air': 0}
        for (x, y, z), indices, palette in self.sections(x1, y1, z1, x2, y2, z2):
            visible = np.array([p.split('[', 1)[0].removeprefix('minecraft:') not in INVISIBLE for p in palette])
            occupied = visible[indices]
            any_visible = occupied.any(axis=1)
            if not any_visible.any():
                continue
            width, height, depth = indices.shape
            section_top = height - 1 - np.argmax(occupied[:, ::-1, :], axis=1)
            column_y = y - y1 + section_top
            area = np.s_[x - x1:x - x1 + width, z - z1:z - z1 + depth]
            current = heights[area]
            higher = any_visible & (column_y > current)
            if not higher.any():
                continue
            local = np.take_along_axis(indices, section_top[:, None, :], axis=1)[:, 0, :]
            remap = np.array([palette_index.setdefault(p, len(palette_index)) for p in palette], np.int32)
            current[higher] = column_y[higher]
            blocks[area][higher] = remap[local[higher]]
        return heights, blocks, list(palette_index)


class WorldSnapshot(WorldReader):
    """A bounded capture validated against the exact Anvil payload bytes it read."""

    def __init__(self, bounds, dimension):
        super().__init__(dimension=dimension)
        self.bounds = bounds
        x1, _, z1, x2, _, z2 = bounds
        self.footprint = (x1, z1, x2, z2)
        self.identity = self._identity()
        self.keys = tuple(super()._allocated_chunks(*self.footprint))
        self.signatures = {}

    def _identity(self):
        path = Path(self.wdir).resolve()
        try:
            stat = path.stat()
            return str(path), stat.st_dev, stat.st_ino
        except FileNotFoundError:
            return str(path), None, None

    def _allocated_chunks(self, x1, z1, x2, z2):
        return ((x, z) for x, z in self.keys if x1 >> 4 <= x <= x2 >> 4 and z1 >> 4 <= z <= z2 >> 4)

    def _read_chunk(self, path, cx, cz):
        payload = nbt.chunk_payload(path, cx, cz)
        if payload is not None:
            self.signatures[cx, cz] = sha256(payload).digest()
        return nbt.decode_chunk(payload)

    def _box_sections(self, x1, y1, z1, x2, y2, z2, *, retain_chunks=True, chunks=None):
        if chunks is None:
            chunks = self._allocated_chunks(x1, z1, x2, z2)
        yield from super()._box_sections(x1, y1, z1, x2, y2, z2, retain_chunks=retain_chunks, chunks=chunks)

    def _signature(self, cx, cz):
        path = os.path.join(self.rdir, f'r.{cx >> 5}.{cz >> 5}.mca')
        payload = nbt.chunk_payload(path, cx, cz)
        return sha256(payload).digest() if payload is not None else None

    def capture_revision(self):
        """Verify and return a revision without expanding NBT into voxel arrays."""
        self._capture_unread()
        return self.revision()

    def _capture_unread(self):
        for cx, cz in self.keys:
            if (cx, cz) not in self.signatures:
                self.signatures[cx, cz] = self._signature(cx, cz)

    def revision(self):
        message = 'World changed during capture. Refresh the snapshot and retry.'
        current = set(super()._allocated_chunks(*self.footprint))
        if self._identity() != self.identity or current != set(self.keys) or current != self.signatures.keys():
            raise ValueError(message)
        revision = sha256(json.dumps([self.identity, self.dimension, self.bounds]).encode())
        for cx, cz in sorted(current):
            try:
                signature = self._signature(cx, cz)
            except (OSError, ValueError) as exc:
                raise ValueError(message) from exc
            if signature is None or signature != self.signatures[cx, cz]:
                raise ValueError(message)
            revision.update(f'{cx},{cz}:'.encode())
            revision.update(self.signatures[cx, cz])
        return revision.hexdigest()


def describe_box(x1, y1, z1, x2, y2, z2, mode='summary', limit=400, *, dimension='minecraft:overworld'):
    if mode not in ('summary', 'list', 'layers'):
        raise ValueError('mode must be summary | list | layers')
    if mode == 'list' and not 0 <= limit <= 10_000:
        raise ValueError('list limit must be between 0 and 10000')
    reader = WorldReader(dimension=dimension)
    if is_running():
        cmd('save-all flush')
        time.sleep(0.4)
    x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
    if mode == 'summary':
        return reader.summary(x1, y1, z1, x2, y2, z2)
    a, pal = reader.box(x1, y1, z1, x2, y2, z2)
    if mode == 'list':
        flat = a.ravel()
        non_air = np.array([p not in ('minecraft:air', 'minecraft:cave_air', 'minecraft:void_air') for p in pal])
        total = 0
        items = []
        for begin in range(0, flat.size, 65_536):
            part = flat[begin:begin + 65_536]
            mask = non_air[part]
            total += int(np.count_nonzero(mask))
            if len(items) < limit:
                ids = np.flatnonzero(mask)[:limit - len(items)] + begin
                for i, (x, y, z) in zip(ids, zip(*np.unravel_index(ids, a.shape))):
                    items.append([int(x + x1), int(y + y1), int(z + z1), pal[flat[i]]])
        return {'total_non_air': total, 'shown': len(items), 'blocks': items}
    if mode == 'layers':
        syms = '#@%&*+=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
        used = [i for i in np.unique(a) if i != 0]
        if len(used) > len(syms):
            raise ValueError('too many block states for a single-character layer map; split the box or use list')
        legend = {int(i): syms[k] for k, i in enumerate(used)}
        layers = {}
        for yy in range(a.shape[1]):
            sl = a[:, yy, :]
            if not sl.any():
                continue
            rows = []
            for zz in range(sl.shape[1]):
                rows.append(''.join(legend.get(int(v), '.') if v else '.' for v in sl[:, zz]))
            layers[str(yy + y1)] = rows
        return {'note': f'rows = z from {z1} to {z2}, columns = x from {x1} to {x2}; "." = air',
                'legend': {legend[i]: pal[i] for i in legend}, 'layers': layers}


# ====================================================================== rendering
RENDER_VIEWS = ('iso', 'top', *ORTHO_VIEWS, 'perspective')
INVISIBLE = frozenset(('air', 'cave_air', 'void_air', 'barrier', 'light', 'structure_void'))


def render(x1, y1, z1, x2, y2, z2, view='iso', rotation=0, max_px=1400, style='textured', *,
           camera=None, dimension='minecraft:overworld'):
    """Render a box and save its PNG, preserving the historical two-item return."""
    png, path, _ = render_view(x1, y1, z1, x2, y2, z2, view, rotation, max_px, style, camera=camera, dimension=dimension)
    return png, path


def render_view(x1, y1, z1, x2, y2, z2, view='iso', rotation=0, max_px=1400, style='textured', *,
                camera=None, dimension='minecraft:overworld'):
    if view not in RENDER_VIEWS:
        raise ValueError(f'view must be one of {", ".join(RENDER_VIEWS)}')
    if style not in ('textured', 'flat'):
        raise ValueError('style must be textured or flat')
    if not 1 <= max_px <= 2048:
        raise ValueError('max_px must be between 1 and 2048')
    if view == 'perspective':
        from worldview import camera_parameters
        camera = camera_parameters(camera)
    elif camera is not None:
        raise ValueError('camera is only used with view=perspective')
    x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
    width, height, depth = x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1
    if view == 'iso' and width * height * depth > 40_000_000:
        raise ValueError('box too large to render (max 40M blocks); split the bounds')
    extent = max(width + depth, height + (width + depth) / 2)
    scale = max(2, min(16, int(max_px / extent)))
    # The final PNG limit does not bound the intermediate canvas on very thin boxes.
    if view == 'iso' and ((width + depth + 2) * scale
                          * ((width + depth) * scale // 2 + (height + 2) * scale) > 12_000_000):
        raise ValueError('projected canvas too large; split the bounds or use a cardinal view')
    if view in ORTHO_VIEWS:
        horizontal = width if view in ('south', 'north') else depth
        if horizontal * height * 4 > 12_000_000:
            raise ValueError('elevation canvas too large; split the visible face')
    if view == 'top' and width * depth > 12_000_000:
        raise ValueError('top canvas too large; split the bounds')

    bounds = (x1, y1, z1, x2, y2, z2)
    with worldfiles.instance_lock(SERVER_DIR), ExitStack() as resources:
        if is_running():
            with closing(rcon()) as connection:
                flush_world(connection)
        else:
            resources.enter_context(worldfiles.offline_world(Path(world_dir())))
        reader = WorldSnapshot(bounds, dimension)
        return _render_snapshot(reader, bounds, view, rotation, max_px, style, camera, scale)


def _render_snapshot(reader, bounds, view, rotation, max_px, style, camera, scale):
    x1, y1, z1, x2, y2, z2 = bounds
    from PIL import Image
    if view == 'top':
        ys, ids, pal = reader.column_tops(x1, y1, z1, x2, y2, z2)
    elif view == 'iso':
        a, pal = reader.box(x1, y1, z1, x2, y2, z2)
    if view in ('iso', 'top'):
        cols = np.array([color(p) if i else (0, 0, 0) for i, p in enumerate(pal)], np.float32)
        passthru = np.array([p.split('[', 1)[0].removeprefix('minecraft:') in INVISIBLE for p in pal])
    requested_style = style
    if view == 'iso' and style == 'textured':
        try:
            import isorender  # noqa: F401  (needs the game jar for textures)
            isorender.Textures()
        except Exception:
            style = 'flat'
    axes = None
    if view in ORTHO_VIEWS:
        from worldview import elevation

        textures = None
        if style == 'textured':
            from isorender import Textures

            try:
                textures = Textures()
            except (OSError, zipfile.BadZipFile):
                pass
        with ExitStack() as resources:
            if textures is not None:
                resources.callback(textures.z.close)
            im = elevation(reader, (x1, y1, z1, x2, y2, z2), view, max_px, INVISIBLE, textures)
        axes = {'right': ORTHO_VIEWS[view][1], 'up': '+Y'}
        style = 'textured' if textures is not None else 'palette'
    elif view == 'perspective':
        from worldview import perspective
        im = perspective(reader, bounds, INVISIBLE, camera, max_px)
        reader._capture_unread()  # version remains usable for writes over the full requested bounds
        style = 'palette'
    elif view == 'top':
        img = cols[ids]
        gx = np.zeros(ys.shape, np.float32); gx[1:, :] = ys[1:, :] - ys[:-1, :]
        gz = np.zeros(ys.shape, np.float32); gz[:, 1:] = ys[:, 1:] - ys[:, :-1]
        shade = np.clip(1 + 0.08 * (gx + gz), 0.6, 1.3)
        img = img * shade[..., None]
        img[ys < 0] = (25, 35, 60)
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8).transpose(1, 0, 2))
        axes = {'right': '+X', 'up': '-Z'}
        style = 'palette'
    elif style == 'textured':
        import isorender
        im = isorender.render(a, pal, a=scale, rotation=rotation % 4).convert('RGB')
    else:
        sub = np.rot90(a, rotation % 4, axes=(0, 2)) if rotation % 4 else a
        w, h, d = sub.shape
        nz = ~passthru[sub]
        exp = nz.copy()
        if min(w, h, d) > 2:
            inner = nz[1:-1, 1:-1, 1:-1] & nz[2:, 1:-1, 1:-1] & nz[1:-1, 2:, 1:-1] & nz[1:-1, 1:-1, 2:]
            exp[1:-1, 1:-1, 1:-1] &= ~inner
        X, Y, Z = np.nonzero(exp)
        ids = sub[X, Y, Z]
        above = np.ones(len(X), bool)
        m = Y < h - 1
        above[m] = passthru[sub[X[m], Y[m] + 1, Z[m]]]
        c = cols[ids] * np.where(above, 1.0, 0.72)[:, None]
        sx = (X - Z) * 2 + 2 * d
        sy = (X + Z) - 2 * Y + 2 * h
        order = np.argsort(X + Z + Y * 1.0001)
        Wi, Hi = 2 * (w + d) + 4, (w + d) + 2 * h + 4
        grad = np.linspace(0, 1, Hi)[:, None, None]
        img = np.ones((Hi, Wi, 3), np.float32) * np.array([150, 190, 235]) * (1 - grad) + np.array([225, 235, 245]) * grad
        for oy in (0, 1):
            for ox in (0, 1):
                img[sy[order] + oy, sx[order] + ox] = c[order]
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
        bb = Image.fromarray((np.abs(img - img[0:1, 0:1]).sum(2) > 30).astype(np.uint8) * 255).getbbox()
        if bb:
            im = im.crop((max(bb[0] - 10, 0), max(bb[1] - 10, 0), min(bb[2] + 10, im.width), min(bb[3] + 10, im.height)))
    k = 1 if view == 'perspective' else max(1, min(4, int(max_px / max(im.size))))
    if k > 1:
        im = im.resize((im.width * k, im.height * k), Image.NEAREST)
    if max(im.size) > max_px:
        s = max_px / max(im.size)
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    revision = reader.revision()
    bio = io.BytesIO()
    im.save(bio, 'PNG')
    path = os.path.join(SERVER_DIR, 'renders')
    os.makedirs(path, exist_ok=True)
    raw = bio.getvalue()
    with tempfile.NamedTemporaryFile(dir=path, prefix=time.strftime('render-%Y%m%d-%H%M%S-'),
                                     suffix='.png', delete=False) as saved:
        saved.write(raw)
    info = {'view': view, 'style': style, 'requested_style': requested_style,
            'bounds': list(bounds), 'pixels': list(im.size), 'dimension': reader.dimension, 'world_revision': revision}
    if camera:
        info['camera'] = camera
    elif axes:
        info['axes'] = axes
    else:
        info['rotation'] = rotation % 4
    return raw, saved.name, info


# ====================================================================== datapacks
PACK_VERSIONS = None


def pack_formats():
    global PACK_VERSIONS
    if PACK_VERSIONS is None:
        jar = os.path.join(MC, 'versions', VERSION, VERSION + '.jar')
        with zipfile.ZipFile(jar) as archive:
            version = json.loads(archive.read('version.json'))['pack_version']
        if 'data_major' in version:
            pin = [version['data_major'], version.get('data_minor', 0)]
            PACK_VERSIONS = {'min_format': pin, 'max_format': pin}
        else:
            PACK_VERSIONS = {'pack_format': version['data']}
    return PACK_VERSIONS


def datapack_write(pack, rel_path, content):
    """Write data/<...> file into world/datapacks/<pack>/ ; creates pack.mcmeta."""
    pack = worldfiles.leaf_name(pack, 'Pack name')
    if not isinstance(rel_path, str) or not isinstance(content, str):
        raise ValueError('The datapack path and content must both be strings')
    pieces = rel_path.replace('\\', '/').removeprefix('data/').split('/')
    for piece in pieces:
        worldfiles.leaf_name(piece, 'Datapack path component')
    encoded = content.encode('utf-8')
    world = Path(world_dir())
    target = world.joinpath('datapacks', pack, 'data', *pieces)
    meta = world / 'datapacks' / pack / 'pack.mcmeta'
    for path in (target, *target.parents):
        if worldfiles.is_link(path):
            raise ValueError(f'Linked datapack path is unavailable: {path}')
        if path == world:
            break
    if worldfiles.is_link(meta):
        raise ValueError(f'Linked datapack metadata is unavailable: {meta}')
    metadata = None
    if not meta.exists():
        metadata = json.dumps({'pack': {'description': f'{pack} (mcp_minecraft)', **pack_formats()}}, indent=2)
    target.parent.mkdir(parents=True, exist_ok=True)
    if metadata is not None:
        worldfiles.atomic_write(meta, metadata.encode('utf-8'))
    worldfiles.atomic_write(target, encoded)
    return str(target)


# ====================================================================== building helpers
_NONFULL = ('air', 'slab', 'stairs', 'fence', 'wall', 'pane', 'iron_bars', 'lantern', 'chain', 'grass', 'flower',
            'petals', 'torch', 'carpet', 'snow', 'water', 'lava', 'vine', 'roots', 'button', 'door', 'sapling', 'bush',
            'tulip', 'poppy', 'dandelion', 'daisy', 'bluet', 'allium', 'orchid', 'lily', 'cane', 'cactus', 'dripstone',
            'amethyst_cluster', 'bud', 'cocoa', 'litter', 'lichen', 'fern', 'rose', 'peony', 'lilac', 'cornflower',
            'sign', 'banner', 'bed', 'rail', 'ladder', 'pressure_plate', 'lever', 'head', 'skull', 'pot', 'candle',
            'campfire', 'chest', 'anvil', 'bell', 'scaffolding', 'mushroom', 'kelp', 'seagrass', 'coral', 'pickle',
            'rod', 'web', 'repeater', 'comparator', 'redstone_wire', 'tripwire', 'frame')
_ALWAYS_FULL = ('grass_block', 'snow_block', 'mushroom_block', 'mushroom_stem', 'moss_block')


def split_state(state):
    s = state.replace('minecraft:', '')
    if '[' in s:
        base, p = s[:-1].split('[', 1)
        props = dict(kv.split('=', 1) for kv in p.split(',') if '=' in kv)
    else:
        base, props = s, {}
    return base, props


def join_state(base, props):
    return base + ('[' + ','.join(f'{k}={v}' for k, v in props.items()) + ']' if props else '')


def family(state):
    base = split_state(state)[0]
    if base.endswith('_fence'):
        return 'fence'
    if base.endswith('_wall') and not any(w in base for w in ('wall_torch', 'wall_sign', 'wall_banner', 'wall_head',
                                                                'wall_skull', 'wall_fan', 'wall_hanging')):
        return 'wall'
    if base.endswith('_pane') or base == 'iron_bars':
        return 'pane'
    return None


def is_sturdy(state):
    base = split_state(state)[0]
    if base in _ALWAYS_FULL or base.endswith('_block') and 'snow' not in base and 'mushroom' not in base:
        return True
    return bool(base) and not any(w in base for w in _NONFULL)


def connected_state(state, neighbours, above):
    """Correct state for a fence / wall / pane from its N, E, S, W neighbours (like the game on placement)."""
    base, props = split_state(state)
    fam = family(state)
    con = {}
    for d in ('north', 'east', 'south', 'west'):
        n = neighbours.get(d) or 'air'
        nf = family(n)
        nb = split_state(n)[0]
        con[d] = (nf == fam or (fam in ('pane', 'wall') and nf in ('pane', 'wall'))
                  or (fam in ('fence', 'wall') and nb.endswith('_fence_gate')) or is_sturdy(n))
    wl = props.get('waterlogged', 'false')
    if fam in ('fence', 'pane'):
        p = {d: 'true' if con[d] else 'false' for d in ('east', 'north', 'south', 'west')}
    else:
        ab = above or 'air'
        abase = split_state(ab)[0]
        tall = is_sturdy(ab) or family(ab) == 'wall'
        straight = ((con['north'] and con['south'] and not con['east'] and not con['west']) or
                    (con['east'] and con['west'] and not con['north'] and not con['south']))
        up = (not straight) or any(w in abase for w in ('lantern', 'torch', 'sign', 'banner', 'head', 'skull',
                                                         'candle', 'rod', 'chain', 'fence', 'pane', 'bars'))
        p = {d: ('tall' if tall else 'low') if con[d] else 'none' for d in ('east', 'north', 'south', 'west')}
        p['up'] = 'true' if up else 'false'
    p['waterlogged'] = wl
    return join_state(base, p)


def normalize_block(block):
    """Leaves never decay unless told otherwise (persistent=true)."""
    base, props = split_state(block)
    if base.endswith('_leaves') and 'persistent' not in props:
        props['persistent'] = 'true'
        return join_state(base, props)
    return block


def fix_connections(positions):
    """Recompute fence/wall/pane connections at these positions. /setblock and /fill don't do it for the
    placed block itself, which leaves half-gaps in fences. Call inside loaded_area()."""
    positions = list(dict.fromkeys(positions))
    if not positions:
        return 0
    cmd('save-all flush')
    time.sleep(0.4)
    wr = WorldReader()
    out = []
    for (x, y, z) in positions:
        cur = wr.block(x, y, z)
        if not cur or not family(cur):
            continue
        nb = {'north': wr.block(x, y, z - 1), 'south': wr.block(x, y, z + 1),
              'east': wr.block(x + 1, y, z), 'west': wr.block(x - 1, y, z)}
        new = connected_state(cur, nb, wr.block(x, y + 1, z))
        if split_state(new) != split_state(cur):
            out.append(f'setblock {x} {y} {z} {new}')
    if out:
        cmds(out)
    return len(out)


def block_write_ok(response):
    # Vanilla setblock also uses "Could not set the block" for an idempotent write.
    return response.startswith(('Successfully filled', 'Changed the block',
                                'No blocks were filled', 'Could not set the block'))


def _array_commands(x0, y0, z0, ids, palette, skipped, families, connections):
    sx, sy, sz = ids.shape
    for y in range(sy):
        world_y = y0 + y
        for z in range(sz):
            world_z = z0 + z
            row = ids[:, y, z]
            changes = np.flatnonzero(row[1:] != row[:-1]) + 1
            start = 0
            for stop in chain(changes.tolist(), (sx,)):
                index = int(row[start])
                if index not in skipped:
                    block = palette[index]
                    for offset in range(start, stop, MAX_FILL_BLOCKS):
                        x = x0 + offset
                        end = x0 + min(stop, offset + MAX_FILL_BLOCKS) - 1
                        if families[index]:
                            connections.extend((k, world_y, world_z) for k in range(x, end + 1))
                        if x == end:
                            yield f'setblock {x} {world_y} {world_z} {block}'
                        else:
                            yield f'fill {x} {world_y} {world_z} {end} {world_y} {world_z} {block}'
                start = stop


def _array_inputs(ids, palette, skip_air, skip_indices=()):
    ids = np.asarray(ids)
    if ids.ndim != 3 or not ids.size or ids.dtype.kind not in 'biu':
        raise ValueError('Expected a nonempty 3D array of integer palette indexes')
    pal = [normalize_block(p if ':' in p.split('[')[0] else 'minecraft:' + p) for p in palette]
    if int(ids.min()) < 0 or int(ids.max()) >= len(pal):
        raise ValueError('Block array indexes fall outside the palette')
    skipped = set(skip_indices)
    if skip_air:
        skipped.update(i for i, p in enumerate(pal) if split_state(p)[0] == 'air')
    return ids, pal, skipped


def place_array(x0, y0, z0, ids, palette, skip_air=True, fix=True, *, skip_indices=(), expected_revision=None):
    """Put a numpy block array ids[x, y, z] (indices into palette) on the LIVE server, lowest corner x0,y0,z0.

    For scripts / procedural generators (run from Claude Code or Codex):
        import sys; sys.path.insert(0, 'mcp_minecraft'); import mc
        mc.place_array(10, 100, -20, ids, ['air', 'stone', 'oak_leaves'])
    Runs of equal blocks along X become one /fill, chunks are loaded automatically, leaves are made
    persistent and fences/walls/panes get connected. Air is skipped when skip_air is set.
    skip_indices leaves selected palette entries untouched, even when writing air.
    expected_revision optionally requires the world_revision of a render of the same tile bounds.
    """
    t0 = time.monotonic()
    ids, pal, skipped = _array_inputs(ids, palette, skip_air, skip_indices)
    sx, sy, sz = ids.shape
    connections = []
    families = [fix and family(block) is not None for block in pal]
    planned = _array_commands(x0, y0, z0, ids, pal, skipped, families, connections)
    first = next(planned, None)
    count = failed = fixed = 0
    errors = []
    if first is not None:
        x1, y1, z1 = x0 + sx - 1, y0 + sy - 1, z0 + sz - 1
        area = loaded_area((x0, z0, x1, z1))
        if expected_revision is not None:
            area.expect_revision((x0, y0, z0, x1, y1, z1), expected_revision)
        with area:
            with closing(_command_results(chain((first,), planned))) as results:
                for command, response in results:
                    count += 1
                    if not block_write_ok(response):
                        failed += 1
                        if len(errors) < 10:
                            errors.append(f'{command}: {response or "no RCON result"}')
            if connections:
                fixed = fix_connections(connections)
    return {'commands': count, 'connections_fixed': fixed, 'seconds': round(time.monotonic() - t0, 1),
            'error_count': failed, 'errors': errors}


def layers_to_array(legend, layers):
    """ASCII layers (bottom to top; each layer is a list of rows along +Z, characters along +X) -> (ids, palette).
    '.' and ' ' are air (kept as is when placing)."""
    pal = ['air']
    idx = {' ': 0, '.': 0}
    for ch, block in legend.items():
        if len(ch) != 1:
            raise ValueError(f'legend keys must be single characters, got {ch!r}')
        idx[ch] = len(pal)
        pal.append(block)
    sy = len(layers)
    sz = max(len(l) for l in layers)
    sx = max(len(r) for l in layers for r in l)
    ids = np.zeros((sx, sy, sz), np.int32)
    for y, layer in enumerate(layers):
        for z, row in enumerate(layer):
            for x, ch in enumerate(row):
                if ch not in idx:
                    raise ValueError(f'character {ch!r} (layer {y}, row {z}) is not in the legend')
                ids[x, y, z] = idx[ch]
    return ids, pal
