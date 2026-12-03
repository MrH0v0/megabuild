"""Optional Chunky headless path tracing and explicit 2× software fallback."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import re
import subprocess
from zipfile import BadZipFile, ZipFile

import numpy as np
from PIL import Image

from .anvil import mc, worldfiles
from .geometry import box_bounds
from .renderer import _camera
import mc as lab_mc  # lab.configure imports the same source under this top-level name.

DEFAULT_EXPOSURE = 0.79
JAVA_DISCOVERY_ERRORS = (RuntimeError, OSError, mc.SetupError, lab_mc.SetupError)
_MAIN = 'se.llbit.chunky.main.Chunky'
_MAIN_CLASS = _MAIN.replace('.', '/') + '.class'


def validate_exposure(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < math.inf:
        raise ValueError('Chunky exposure must be a finite positive number')
    return value


@dataclass(frozen=True, slots=True)
class ChunkyStatus:
    enabled: bool
    reason: str
    image: str | None = None
    log: str | None = None
    scene: str | None = None


def _manifest(archive):
    try:
        data = archive.read('META-INF/MANIFEST.MF').decode('utf-8', errors='replace')
    except KeyError:
        return {}
    main = data.replace('\r\n', '\n').partition('\n\n')[0].replace('\n ', '')
    return {key.lower(): value.strip() for key, _, value in
            (line.partition(':') for line in main.splitlines())}


def _is_core(path):
    try:
        with ZipFile(path) as archive:
            return _MAIN_CLASS in archive.NameToInfo or _manifest(archive).get('main-class') == _MAIN
    except (OSError, BadZipFile):
        return False


def _version(value):
    match = re.match(r'(\d+)\.(\d+)(?:\.(\d+))?(?=$|[.+-])', value)
    return tuple(int(part or 0) for part in match.groups()) if match else None


def _jar_version(path):
    path = Path(path)
    values = []
    try:
        with ZipFile(path) as archive:
            manifest = _manifest(archive)
            values.extend(manifest[k] for k in ('implementation-version', 'specification-version', 'bundle-version')
                          if k in manifest)
            # Shaded dependencies can have their own, unrelated Maven versions.
            properties = ['se/llbit/chunky/main/Version.properties', 'Version.properties']
            properties.extend(name for name in archive.NameToInfo
                              if re.fullmatch(r'META-INF/maven/[^/]+/(?:chunky-core|chunky)/pom\.properties', name))
            for name in properties:
                if name in archive.NameToInfo:
                    data = archive.read(name).decode('utf-8', errors='replace')
                    values.extend(re.findall(r'(?m)^[ \t]*version[ \t]*[=:][ \t]*([^\s]+)', data))
    except (OSError, BadZipFile):
        pass
    if values:
        return next((v for value in values if (v := _version(value)) is not None), None)
    return _version(path.stem.removeprefix('chunky-core-')) if path.name.startswith('chunky-core-') else None


def discover(root=None):
    explicit = os.environ.get('CHUNKY_JAR')
    if explicit is not None:
        path = Path(explicit)
        return path.resolve() if path.is_file() else None
    base = Path(root or mc.ROOT)
    candidates = []
    tools_dir = base / 'tools' / 'chunky'
    if tools_dir.is_dir():
        candidates.extend(tools_dir.rglob('*.jar'))
    audit_dir = base / 'mcserver' / 'megabuild-audit'
    if audit_dir.is_dir():
        candidates.extend(audit_dir.glob('chunky-setup-*/settings/lib/*.jar'))
    candidates = [p for p in candidates if p.name.lower().startswith('chunky-core') or _is_core(p)]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (_jar_version(p) or (0, 0, 0), p.name), reverse=True)
    return candidates[0].resolve()


def write_scene(world, bounds, camera, path, *, width, height, spp=32, light=None, exposure=DEFAULT_EXPOSURE,
                sdf_version=9):
    exposure = validate_exposure(exposure)
    world = Path(world).resolve()
    bounds = box_bounds(bounds)
    eye, forward, _, _, spread, _ = _camera(camera)
    x, y, z = map(float, forward)
    reader = mc.WorldReader(str(world))
    chunks = sorted(reader._allocated_chunks(bounds[0], bounds[2], bounds[3], bounds[5]))
    scene = {
        'name': 'scene', 'sdfVersion': sdf_version, 'width': width, 'height': height,
        'yClipMin': bounds[1], 'yClipMax': bounds[4] + 1, 'yMin': bounds[1], 'yMax': bounds[4] + 1,
        'world': {'path': str(world), 'dimension': 'minecraft:overworld'}, 'chunkList': chunks,
        'camera': {
            'position': dict(zip('xyz', map(float, eye))), 'projectionMode': 'PINHOLE',
            'orientation': {'yaw': math.atan2(z, -x), 'pitch': -math.pi / 2 - math.asin(y), 'roll': 0},
            'fov': math.degrees(2 * math.atan(spread * height / width)), 'dof': 'Infinity',
        },
        'sppTarget': spp, 'rayDepth': 7, 'dumpFrequency': spp, 'pathTrace': True,
        'transparentSky': False, 'saveSnapshots': True, 'outputMode': 'PNG',
        'exposure': exposure,
        'octreeImplementation': 'BIGPACKED',
        'sky': {'mode': 'GRADIENT', 'skyMirrored': True, 'gradient': [
            {'pos': 0.0, 'color': {'red': .73, 'green': .82, 'blue': .93}},
            {'pos': 1.0, 'color': {'red': .27, 'green': .49, 'blue': .77}},
        ]},
    }
    if light is not None:
        altitude = math.radians(light.elevation)
        azimuth = math.atan2(light.sun[2], light.sun[0])
        scene['sun'] = {'altitude': altitude, 'azimuth': azimuth, 'intensity': 1.25}
    path.write_text(json.dumps(scene, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return chunks


def _launch_args(jar):
    if not _is_core(jar):
        raise ValueError('CHUNKY_JAR must point to the installed chunky-core JAR')
    libraries = [jar, *(p for p in sorted(jar.parent.glob('*.jar'))
                        if p != jar and not p.name.lower().startswith('chunky-core') and not _is_core(p))]
    return ['-cp', os.pathsep.join(str(p) for p in libraries), _MAIN]


def _image_problem(path, width, height):
    if not path.is_file():
        return 'Chunky did not write a PNG'
    try:
        with path.open('rb') as stream, Image.open(stream) as result:
            if result.format != 'PNG':
                return 'Chunky output was not a PNG'
            if result.size != (width, height):
                return 'Chunky output did not match the requested dimensions'
            result.verify()
            # Pillow stops at the IEND header without checking its trailing CRC.
            stream.seek(-12, os.SEEK_END)
            if stream.read() != b'\x00\x00\x00\x00IEND\xaeB\x60\x82':
                return 'Chunky PNG is missing its complete end chunk'
        with Image.open(path) as result:
            rgb = np.asarray(result.convert('RGB'), dtype=np.int16)
    except (OSError, SyntaxError, ValueError) as exc:
        return f'Invalid Chunky PNG: {exc}'
    dx = np.abs(np.diff(rgb, axis=1)).max(axis=2)
    dy = np.abs(np.diff(rgb, axis=0)).max(axis=2)
    if np.count_nonzero(dx > 24) + np.count_nonzero(dy > 24) < max(12, width * height // 4000):
        return 'Chunky PNG did not show foreground edges beyond the sky gradient'
    return None


def _snapshot_order(path, spp):
    sample_count = re.search(r'(\d+)$', path.stem)
    return (path.name == f'scene-{spp}.png', bool(sample_count and int(sample_count[1]) == spp),
            path.stat().st_mtime_ns, path.name)


def render_chunky(world, bounds, camera, output_dir, *, java, client_jar, width=1600, height=900,
                  spp=32, timeout=None, memory=None, light=None, jar=None, exposure=DEFAULT_EXPOSURE):
    exposure = validate_exposure(exposure)
    jar = discover() if jar is None else Path(jar).resolve()
    jar_version = _jar_version(jar) if jar is not None else None
    if (jar is not None and (jar_version is None or jar_version < (2, 5))
            and (Path(world) / 'dimensions/minecraft/overworld/region').is_dir()):
        version = '.'.join(map(str, jar_version)) if jar_version else 'unknown version'
        return ChunkyStatus(False, f'{jar.name} ({version}): Minecraft 26.3 worlds require Chunky 2.5+')
    try:
        java = java() if callable(java) else java
    except JAVA_DISCOVERY_ERRORS as exc:
        return ChunkyStatus(False, f'Java unavailable: {exc}')
    if not java or not str(java).strip():
        return ChunkyStatus(False, 'Java unavailable: no executable configured')
    if jar is None:
        return ChunkyStatus(False, 'chunky-core not found in CHUNKY_JAR or tools/chunky')
    sdf_version = 10 if jar_version is not None and jar_version >= (2, 5) else 9
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=False)
    settings = output_dir / 'settings'
    settings.mkdir()
    (settings / 'chunky.json').write_text('{}\n', encoding='ascii')
    scene = output_dir / 'scene.json'
    log = output_dir / 'chunky.log'
    image = output_dir / 'path-traced.png'

    def status(enabled, reason):
        return ChunkyStatus(enabled, reason, str(image) if enabled else None, str(log), str(scene))

    try:
        memory = os.environ.get('CHUNKY_MEMORY', '8G') if memory is None else memory
        timeout = float(os.environ.get('CHUNKY_TIMEOUT', '600') if timeout is None else timeout)
        if not re.fullmatch(r'[1-9][0-9]*[mMgG]', memory) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('CHUNKY_MEMORY needs an M/G suffix and CHUNKY_TIMEOUT must be positive seconds')
        cli = _launch_args(jar)
        opts = [str(java), f'-Xmx{memory}', '-XX:ActiveProcessorCount=6',
                f'-Dchunky.home={settings}', f'-Duser.home={settings}', f'-Djava.io.tmpdir={settings}', *cli]
        options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}

        def run(args, output):
            return subprocess.run([*opts, *args], stdout=output, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, timeout=timeout, cwd=output_dir, **options)

        with worldfiles.offline_world(Path(world)), log.open('wb') as output:
            chunks = write_scene(world, bounds, camera, scene, width=width, height=height, spp=spp, light=light,
                                 exposure=exposure, sdf_version=sdf_version)
            if not chunks:
                return status(False, 'No saved chunks in the Chunky scene')
            common = ['-scene-dir', str(output_dir), '-texture', str(Path(client_jar).resolve())]
            # A new scene has no octree. Chunky loads chunkList while opening it;
            # forcing a reload builds the same large octree a second time.
            rendered = run([*common, '-render', 'scene', '-f', '-target', str(spp), '-threads', '6'],
                           output)
            if rendered.returncode != 0:
                return status(False, f'Chunky render returned code {rendered.returncode}')
            snapshots = (output_dir / 'snapshots').glob('*.png')
            for snapshot in sorted(snapshots, key=lambda p: _snapshot_order(p, spp), reverse=True):
                if _image_problem(snapshot, width, height) is None:
                    worldfiles.atomic_write(image, snapshot.read_bytes())
                    return status(True, f'Path traced from snapshot {snapshot.name}')
            snapped = run([*common, '-snapshot', 'scene', str(image)], output)
            if snapped.returncode != 0:
                return status(False, f'Chunky snapshot returned code {snapped.returncode}')
        problem = _image_problem(image, width, height)
        if problem:
            return status(False, problem)
    except subprocess.TimeoutExpired:
        return status(False, f'Chunky CLI timed out after {timeout:g} seconds')
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        return status(False, f'Chunky unavailable: {exc}')
    return status(True, f'Path traced at {spp} samples per pixel')


def final_render(renderer, camera, *, width=1600, height=900, chunky=None):
    if chunky is not None and chunky.enabled:
        with Image.open(chunky.image) as image:
            return image.copy(), {'engine': 'chunky', 'chunky': asdict(chunky)}
    return renderer.perspective(camera, width=width, height=height, ssaa=2), {
        'engine': 'megabuild', 'ssaa': 2, 'chunky': asdict(chunky) if chunky is not None else None}
