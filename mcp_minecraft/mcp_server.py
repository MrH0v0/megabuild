"""Minecraft MCP server over stdio.

Controls a local Minecraft 26.3 dedicated server through RCON and reads the world files directly.
Run by an MCP client (Claude Code): python mcp_server.py
"""
import base64, json, re, sys, time, traceback, os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mc  # noqa: E402
from jobs import Jobs  # noqa: E402

PROTOCOL = '2025-11-25'
LEGACY_PROTOCOLS = (PROTOCOL, '2025-06-18', '2025-03-26', '2024-11-05')
BATCH_PROTOCOLS = ('2024-11-05', '2025-03-26')
MODERN_PROTOCOL = '2026-07-28'
PROTOCOL_KEY = 'io.modelcontextprotocol/protocolVersion'
CLIENT_CAPABILITIES_KEY = 'io.modelcontextprotocol/clientCapabilities'
SERVER_INFO_KEY = 'io.modelcontextprotocol/serverInfo'
SERVER_INFO = {'name': 'minecraft', 'version': '1.0.0'}
INSTRUCTIONS = ('Controls a local Minecraft Java server. Start it with server_start, then join localhost in '
                'Minecraft multiplayer. Use player_info to find the player, fill or place_blocks to build, '
                'and render to inspect. Stop the server before using world_export to hand over a save.')
TOOLS = {}


class ToolError(Exception):
    """A tool ran but Minecraft rejected part or all of the operation."""


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def tool(name, description, props=None, required=()):
    def deco(fn):
        TOOLS[name] = dict(fn=fn, spec={
            'name': name, 'description': description,
            'inputSchema': {'type': 'object', 'properties': props or {}, 'required': list(required),
                            'additionalProperties': False}})
        return fn
    return deco


INT = {'type': 'integer'}
DIMENSION = {'type': 'string', 'default': 'minecraft:overworld',
             'description': 'Minecraft dimension, e.g. minecraft:the_nether'}
BOX = {k: INT for k in ('x1', 'y1', 'z1', 'x2', 'y2', 'z2')}
BOXREQ = ('x1', 'y1', 'z1', 'x2', 'y2', 'z2')
VECTOR3 = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
CAMERA = {'type': 'object', 'required': ['position', 'target'], 'additionalProperties': False,
          'properties': {'position': VECTOR3, 'target': VECTOR3,
                         'fov': {'type': 'number', 'minimum': 20, 'maximum': 110},
                         'max_distance': {'type': 'number', 'minimum': 1, 'maximum': 512}}}


def text(s):
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False, indent=1)
    return [{'type': 'text', 'text': s}]


# ---------------------------------------------------------------- server
@tool('server_start', 'Start the local Minecraft server (same version as the installed game, see server_status). '
      'The player joins it from the game: Multiplayer -> Direct Connection -> localhost. If "world" is given '
      '(a folder in .minecraft/saves or a bundled map from world_list), it is copied in first and the current '
      'server world is backed up. On the very first start the first bundled map is loaded, else an empty void world.',
      {'world': {'type': 'string', 'description': 'World to load (optional)'}})
def t_start(world=None):
    r = mc.start(world)
    return text(f'{r}. Join in Minecraft {mc.VERSION}: Multiplayer -> Direct Connection -> localhost')


@tool('server_stop', 'Save and stop the local Minecraft server.')
def t_stop():
    return text(mc.stop())


@tool('server_status', 'Is the server running, who is online, which game version / Java are used, setup problems.')
def t_status():
    info = {'running': mc.is_running(), 'version': mc.VERSION, 'minecraft_dir': mc.MC, 'server_dir': mc.SERVER_DIR}
    if info['running']:
        info.update(players=mc.players(), world_dir=mc.world_dir(), address='localhost')
    else:
        try:
            info['java'] = mc.find_java()
            mc.classpath()
            info['setup'] = 'ok'
        except mc.SetupError as e:
            info['setup'] = f'problem: {e}'
    return text(info)


@tool('server_log', 'Last lines of the server log (logs/latest.log). Use "contains" to filter (e.g. "<" for chat).',
      {'lines': {'type': 'integer', 'minimum': 0, 'maximum': 10000}, 'contains': {'type': 'string'}})
def t_log(lines=60, contains=None):
    if type(lines) is not int or not 0 <= lines <= 10_000:
        raise ToolError('lines must be an integer between 0 and 10000')
    if contains is not None and not isinstance(contains, str):
        raise ToolError('contains must be a string')
    return text('\n'.join(mc.log_tail(lines, contains)) or '(empty)')


# ---------------------------------------------------------------- commands
@tool('run_command', 'Run one server command via RCON (without the leading slash is fine) and return its output. '
      'Max ~1440 bytes per command. Examples: "time set day", "tp Steve 0 104 12", "give @a diamond 3".',
      {'command': {'type': 'string'}}, ('command',))
def t_cmd(command):
    out = mc.cmd(command)
    return text(out if out else '(no output)')


@tool('run_commands', 'Run many commands in order over one RCON connection. Returns each output.',
      {'commands': {'type': 'array', 'items': {'type': 'string'}}}, ('commands',))
def t_cmds(commands):
    res = mc.cmds(commands)
    lines = [f'> {c}\n{o}' if o else f'> {c}' for c, o in res]
    return text('\n'.join(lines))


def _split(x1, y1, z1, x2, y2, z2, limit=mc.MAX_FILL_BLOCKS):
    x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
    vol = (x2 - x1 + 1) * (y2 - y1 + 1) * (z2 - z1 + 1)
    if vol <= limit:
        return [(x1, y1, z1, x2, y2, z2)]
    dims = [(x2 - x1, 0), (y2 - y1, 1), (z2 - z1, 2)]
    _, ax = max(dims)
    lo, hi = [x1, y1, z1], [x2, y2, z2]
    mid = (lo[ax] + hi[ax]) // 2
    a_hi = hi[:]; a_hi[ax] = mid
    b_lo = lo[:]; b_lo[ax] = mid + 1
    return _split(*lo, *a_hi, limit) + _split(*b_lo, *hi, limit)


@tool('fill', 'Fill a box with a block (any size: big boxes are split automatically). '
      'mode: replace (default) | keep (only air) | destroy | hollow (walls + air inside) | outline (walls only). '
      '"replace_only" limits replace to one block type, e.g. "minecraft:stone". '
      'Block can have states, e.g. "oak_stairs[facing=north]". '
      'Pass expected_revision from a render of exactly this box to reject stale writes.',
      dict(BOX, block={'type': 'string'}, mode={'type': 'string'}, replace_only={'type': 'string'},
           expected_revision={'type': 'string', 'pattern': '^[a-f0-9]{64}$'}),
      BOXREQ + ('block',))
def t_fill(x1, y1, z1, x2, y2, z2, block, mode='replace', replace_only=None, expected_revision=None):
    x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
    block = mc.normalize_block(block)
    commands = []

    def add(box, m='replace', flt=None):
        for b in _split(*box):
            c = f'fill {b[0]} {b[1]} {b[2]} {b[3]} {b[4]} {b[5]} {block if m != "air" else "air"}'
            if m == 'air':
                pass
            elif flt and m == 'replace':
                c += f' replace {flt}'
            elif m != 'replace':
                c += f' {m}'
            commands.append(c)

    if mode in ('hollow', 'outline'):
        if mode == 'hollow' and x2 - x1 > 1 and y2 - y1 > 1 and z2 - z1 > 1:
            add((x1 + 1, y1 + 1, z1 + 1, x2 - 1, y2 - 1, z2 - 1), 'air')
        faces = [(x1, y1, z1, x1, y2, z2), (x2, y1, z1, x2, y2, z2), (x1, y1, z1, x2, y1, z2),
                 (x1, y2, z1, x2, y2, z2), (x1, y1, z1, x2, y2, z1), (x1, y1, z2, x2, y2, z2)]
        for f in faces:
            add(f)
    else:
        add((x1, y1, z1, x2, y2, z2), mode, replace_only)
    fixed = 0
    area = mc.loaded_area((x1, z1, x2, z2))
    if expected_revision is not None:
        area.expect_revision((x1, y1, z1, x2, y2, z2), expected_revision)
    with area:
        res = mc.cmds(commands)
        vol = (x2 - x1 + 1) * (y2 - y1 + 1) * (z2 - z1 + 1)
        if mc.family(block) and vol <= 8192:
            shell = mode in ('hollow', 'outline')
            pos = [(x, y, z) for x in range(x1, x2 + 1) for y in range(y1, y2 + 1) for z in range(z1, z2 + 1)
                   if not shell or x in (x1, x2) or y in (y1, y2) or z in (z1, z2)]
            fixed = mc.fix_connections(pos)
    total = 0
    errors = []
    for c, o in res:
        m = re.match(r'Successfully filled (\d+)\s+block', o)
        if m:
            total += int(m.group(1))
        elif not o.startswith('No blocks'):
            errors.append(f'{c}: {o or "no RCON result"}')
    msg = f'{len(commands)} fill command(s), ~{total} blocks changed'
    if fixed:
        msg += f', {fixed} fence/wall/pane connections fixed'
    if errors:
        raise ToolError(msg + '\nproblems:\n' + '\n'.join(errors[:10]))
    return text(msg)


@tool('place_blocks', 'Place a list of single blocks: [[x,y,z,"block"], ...]. Uses setblock. '
      'Good for details (lanterns, stairs with facing, flowers). Fences/walls/panes are connected automatically, '
      'leaves get persistent=true unless given. Pass expected_revision from a render of the bounding box.',
      {'blocks': {'type': 'array', 'items': {'type': 'array', 'minItems': 4, 'maxItems': 4,
                                           'prefixItems': [INT, INT, INT, {'type': 'string', 'minLength': 1}]}},
       'mode': {'type': 'string', 'enum': ['replace', 'keep', 'destroy']},
       'expected_revision': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}}, ('blocks',))
def t_place(blocks, mode='replace', expected_revision=None):
    if not isinstance(blocks, (list, tuple)) or mode not in ('replace', 'keep', 'destroy'):
        raise ToolError('Expected a block array and a mode of replace, keep or destroy')
    normalized = []
    for index, block in enumerate(blocks):
        if (not isinstance(block, (list, tuple)) or len(block) != 4
                or any(type(axis) is not int for axis in block[:3])
                or not isinstance(block[3], str) or not block[3].strip()):
            raise ToolError(f'blocks[{index}] must contain three integer coordinates and a block name')
        normalized.append((*block[:3], mc.normalize_block(block[3])))
    blocks = normalized
    if not blocks:
        return text('0/0 placed')
    commands = [f'setblock {b[0]} {b[1]} {b[2]} {b[3]}' + ('' if mode == 'replace' else f' {mode}') for b in blocks]
    chunks = {(b[0] >> 4, b[2] >> 4) for b in blocks}
    area = mc.loaded_area(*[(cx * 16, cz * 16, cx * 16 + 15, cz * 16 + 15) for cx, cz in chunks])
    if expected_revision is not None:
        bounds = tuple(bound(block[axis] for block in blocks) for bound in (min, max) for axis in range(3))
        area.expect_revision(bounds, expected_revision)
    with area:
        res = mc.cmds(commands)
        fixed = mc.fix_connections([(b[0], b[1], b[2]) for b in blocks if mc.family(b[3])])
    bad = [f'{c}: {o or "no RCON result"}' for c, o in res if not mc.block_write_ok(o)]
    changed = sum(o.startswith('Changed the block') for _, o in res)
    unchanged = len(res) - changed - len(bad)
    msg = f'{changed}/{len(commands)} placed'
    if unchanged:
        msg += f', {unchanged} unchanged'
    if fixed:
        msg += f', {fixed} fence/wall/pane connections fixed'
    if bad:
        raise ToolError(msg + f'\n{len(bad)} problems:\n' + '\n'.join(bad[:15]))
    return text(msg)


@tool('build_layers', 'Build a whole structure in one call, drawn as ASCII layers. '
      'layers: list of layers from BOTTOM to TOP; each layer is a list of strings (rows along +Z, characters along +X). '
      'legend maps each character to a block (states allowed). "." and " " are air = leave what is there '
      '(map a character to "air" to carve). x,y,z = position of the first character of the bottom layer '
      '(lowest, north-west corner). Fences/walls/panes connect automatically; leaves become persistent. '
      'Example: legend {"#":"stone_bricks","D":"oak_door[half=lower,facing=south]","G":"glass_pane"}, '
      'layers [["###","###"],["#D#","#.#"]]. For huge procedural builds write a script with mc.place_array instead.',
      {'x': INT, 'y': INT, 'z': INT, 'legend': {'type': 'object', 'additionalProperties': {'type': 'string'}},
       'layers': {'type': 'array', 'items': {'type': 'array', 'items': {'type': 'string'}}}},
      ('x', 'y', 'z', 'legend', 'layers'))
def t_layers(x, y, z, legend, layers):
    ids, pal = mc.layers_to_array(legend, layers)
    r = mc.place_array(x, y, z, ids, pal, skip_air=False, skip_indices=(0,))
    sx, sy, sz = ids.shape
    msg = (f'built {sx}x{sy}x{sz} (x*y*z) at {x},{y},{z} with {r["commands"]} commands in {r["seconds"]}s'
           + (f', {r["connections_fixed"]} connections fixed' if r['connections_fixed'] else ''))
    if r['error_count']:
        raise ToolError(msg + f'\n{r["error_count"]} problems:\n' + '\n'.join(r['errors']))
    return text(msg)


@tool('clone', 'Copy a box to another place (destination = its lowest corner). '
      'Big boxes split automatically and must have disjoint source and destination.',
      dict(BOX, dx=INT, dy=INT, dz=INT, mode={'type': 'string', 'description': 'replace | masked (skip air) | move'}),
      BOXREQ + ('dx', 'dy', 'dz'))
def t_clone(x1, y1, z1, x2, y2, z2, dx, dy, dz, mode='replace'):
    x1, x2 = sorted((x1, x2)); y1, y2 = sorted((y1, y2)); z1, z2 = sorted((z1, z2))
    boxes = _split(x1, y1, z1, x2, y2, z2)
    target_x2, target_y2, target_z2 = dx + x2 - x1, dy + y2 - y1, dz + z2 - z1
    if len(boxes) > 1 and (dx <= x2 and x1 <= target_x2 and dy <= y2 and y1 <= target_y2
                           and dz <= z2 and z1 <= target_z2):
        raise ToolError('Overlapping clone would overwrite a source slice. Use a disjoint staging box.')
    commands = []
    for b in boxes:
        tx, ty, tz = dx + b[0] - x1, dy + b[1] - y1, dz + b[2] - z1
        if mode == 'masked':
            suffix = ' masked'
        elif mode == 'move':
            suffix = ' replace move'
        else:
            suffix = ''
        commands.append(f'clone {b[0]} {b[1]} {b[2]} {b[3]} {b[4]} {b[5]} {tx} {ty} {tz}{suffix}')
    with mc.loaded_area((x1, z1, x2, z2), (dx, dz, target_x2, target_z2)):
        res = mc.cmds(commands)
    failures = [f'{c}: {o or "no RCON result"}' for c, o in res
                if not o.startswith(('Successfully cloned ', 'No blocks were cloned'))]
    if failures:
        raise ToolError(f'{len(res) - len(failures)}/{len(commands)} clone commands succeeded or were no-ops.\n'
                        + '\n'.join(failures[:10]))
    return text('\n'.join(o for _, o in res))


# ---------------------------------------------------------------- reading
@tool('get_blocks', 'Read blocks in a box from the world files (server is saved first). '
      'mode: summary (block counts + bounds, default) | layers (ASCII map per Y level) | '
      'list (coords of non-air blocks; choose limit up to 10000).',
      dict(BOX, mode={'type': 'string'}, limit=INT, dimension=DIMENSION), BOXREQ)
def t_get(x1, y1, z1, x2, y2, z2, mode='summary', limit=400, dimension='minecraft:overworld'):
    vol = (abs(x2 - x1) + 1) * (abs(y2 - y1) + 1) * (abs(z2 - z1) + 1)
    if mode == 'layers' and vol > 40000:
        raise ToolError('layers mode is limited to ~40k blocks; use a smaller box or summary mode')
    if vol > 8_000_000:
        raise ToolError('box too large (max 8M blocks); split the bounds')
    return text(mc.describe_box(x1, y1, z1, x2, y2, z2, mode, limit, dimension=dimension))


@tool('get_block', 'Block (with states) at one position.',
      {'x': INT, 'y': INT, 'z': INT, 'dimension': DIMENSION}, ('x', 'y', 'z'))
def t_get1(x, y, z, dimension='minecraft:overworld'):
    reader = mc.WorldReader(dimension=dimension)
    if mc.is_running():
        mc.cmd('save-all flush')
        time.sleep(0.3)
    return text(reader.block(x, y, z) or 'not generated')


@tool('render', 'Render a picture of a box from the world files so you can SEE the build. '
      'Use iso (default) for textured overview, top for a map, or north/east/south/west for axis-aligned elevations. '
      'The cardinal direction names the side you look from. Set equal start/end along the viewing axis for a section. '
      'For perspective, set camera.position and camera.target as world [x,y,z] coordinates. '
      'Camera position is the eye, not the feet. Only geometry within the input bounds is visible. '
      'Iso and cardinal views can use installed game textures. Top and perspective use palette colors. '
      'Rotation applies to iso. '
      'Returns a PNG, its saved path, and metadata including the captured world revision.',
      dict(BOX, view={'type': 'string', 'enum': list(mc.RENDER_VIEWS)}, rotation=INT,
           style={'type': 'string', 'enum': ['textured', 'flat']},
           max_px={'type': 'integer', 'minimum': 1, 'maximum': 2048}, camera=CAMERA, dimension=DIMENSION), BOXREQ)
def t_render(x1, y1, z1, x2, y2, z2, view='iso', rotation=0, style='textured', max_px=1400, camera=None,
             dimension='minecraft:overworld'):
    try:
        png, path, info = mc.render_view(x1, y1, z1, x2, y2, z2, view, rotation, max_px, style,
                                         camera=camera, dimension=dimension)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return [{'type': 'image', 'data': base64.b64encode(png).decode(), 'mimeType': 'image/png'},
            {'type': 'text', 'text': f'saved: {path}'}, *text(info)]


# ---------------------------------------------------------------- players & chat
@tool('player_info', 'Where a player is: position, facing, dimension, and the block they are looking at '
      '(plus the free spot in front of it, "place_pos"). Use it for "build here" / "this thing" requests.',
      {'name': {'type': 'string'}})
def t_player(name=None):
    return text(mc.player_info(name))


@tool('read_chat', 'Recent chat messages from players (from the server log).', {'lines': INT})
def t_chat(lines=20):
    msgs = [l for l in mc.log_tail(2000) if '<' in l and '>' in l and 'Server thread' in l]
    return text('\n'.join(msgs[-lines:]) or '(no chat yet)')


@tool('say', 'Send a chat message to everyone in the game (shown as [Claude]).',
      {'message': {'type': 'string'}}, ('message',))
def t_say(message):
    comp = json.dumps([{'text': '[Claude] ', 'color': 'light_purple'}, {'text': message, 'color': 'white'}],
                      ensure_ascii=True)
    mc.cmd(f'tellraw @a {comp}')
    return text('sent')


# ---------------------------------------------------------------- worlds & datapacks
@tool('world_list', 'List singleplayer worlds in .minecraft/saves and maps bundled with this repo (maps/*.zip).')
def t_worlds():
    out = [f'[bundled map] {m}' for m in mc.bundled_maps()]
    try:
        names = os.listdir(mc.SAVES)
    except FileNotFoundError:
        names = []
    for n in sorted(names):
        p = os.path.join(mc.SAVES, n, 'level.dat')
        if os.path.exists(p):
            try:
                _, d = mc.nbt.load_file(p)
                v = d['Data'].get('Version', {}).get('Name', '?')
            except Exception:
                v = '?'
            out.append(f'{n}  (version {v})')
    return text('\n'.join(out))


@tool('world_import', 'Copy a world into the server: a singleplayer save from .minecraft/saves or a bundled map '
      '(server must be stopped; the current server world is backed up to mcserver/backups).',
      {'save_name': {'type': 'string'}}, ('save_name',))
def t_import(save_name):
    return text('imported to ' + mc.import_world(save_name))


@tool('world_export', 'Copy the stopped server world into .minecraft/saves so it can be opened in singleplayer and '
      'uploaded to Realms (Realms -> Configure -> Replace world). Never overwrites the user\'s own worlds: '
      'overwrite=true only replaces a folder previously exported by this tool; otherwise a "(2)" copy is made.',
      {'save_name': {'type': 'string'}, 'overwrite': {'type': 'boolean'}}, ('save_name',))
def t_export(save_name, overwrite=False):
    return text('exported to ' + mc.export_world(save_name, overwrite))


@tool('datapack_write', 'Write a file into a datapack of the server world (for minigame logic). '
      'path is relative to data/, e.g. "game/function/start.mcfunction" or '
      '"minecraft/tags/function/tick.json". pack.mcmeta is created automatically. Requests /reload after writing '
      'unless reload=false. Use server_log to inspect asynchronous reload errors.',
      {'pack': {'type': 'string'}, 'path': {'type': 'string'}, 'content': {'type': 'string'},
       'reload': {'type': 'boolean'}}, ('pack', 'path', 'content'))
def t_dp(pack, path, content, reload=True):
    full = mc.datapack_write(pack, path, content)
    msg = f'wrote {full}'
    if reload and mc.is_running():
        reply = mc.cmd('reload')
        if not reply.startswith('Reloading'):
            raise ToolError(f'{msg}\nReload was not accepted: {reply or "no RCON result"}')
        msg += '\nReload requested. Use server_log to check the result.'
    return text(msg)


# ---------------------------------------------------------------- durable placement
JOB_ID = {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}
BLOCK_POS = {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': INT}
PLACEMENTS = {'type': 'array', 'minItems': 1, 'items': {
    'type': 'object', 'properties': {'from': BLOCK_POS, 'to': BLOCK_POS, 'block': {'type': 'string'}},
    'required': ['from', 'block'], 'additionalProperties': False,
}}


@tool('job_start', 'Start a durable background placement job in the Overworld. Each operation has from: [x,y,z], '
      'block: block ID with optional states, and optional inclusive to: [x,y,z] for a fill. Operations use Vanilla '
      'strict placement (Java 1.21.5+) and are replayed in order. '
      'Pass expected_revision from a render of the bounding box to reject stale first writes. '
      'Returns a job ID. Poll job_status.',
      {'operations': PLACEMENTS, 'expected_revision': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}}, ('operations',))
def t_job_start(operations, expected_revision=None):
    return text(Jobs().start(operations, expected_revision=expected_revision))


@tool('job_status', 'Get a durable job’s state, saved command count, unconfirmed batch and ticket cleanup status.',
      {'job_id': JOB_ID}, ('job_id',))
def t_job_status(job_id):
    return text(Jobs().status(job_id))


@tool('job_list', 'List the 20 most recent durable jobs and their checkpoints, including after an MCP restart.')
def t_job_list():
    return text(Jobs().list())


@tool('job_cancel', 'Stop a durable job at the next command boundary, save acknowledged work and release temporary '
      'tickets. Blocks already placed stay in the world. Poll job_status for the final state.',
      {'job_id': JOB_ID}, ('job_id',))
def t_job_cancel(job_id):
    return text(Jobs().cancel(job_id))


@tool('job_resume', 'Resume a cancelled, failed or interrupted job in its original world, first recovering any '
      'temporary tickets it acquired. Replays only commands after the durable checkpoint.',
      {'job_id': JOB_ID}, ('job_id',))
def t_job_resume(job_id):
    return text(Jobs().resume(job_id))


# ---------------------------------------------------------------- JSON-RPC loop
def send(msg):
    wire = json.dumps(msg, allow_nan=False).encode('utf-8')
    sys.stdout.buffer.write(wire + b'\n')
    sys.stdout.buffer.flush()


def handle(req):
    method = req.get('method')
    params = req.get('params') or {}
    if method == 'initialize':
        requested = params.get('protocolVersion', PROTOCOL)
        if not isinstance(requested, str):
            raise RpcError(-32602, 'protocolVersion must be a string')
        return {'protocolVersion': requested if requested in LEGACY_PROTOCOLS else PROTOCOL,
                'capabilities': {'tools': {}},
                'serverInfo': SERVER_INFO, 'instructions': INSTRUCTIONS}
    if method == 'tools/list':
        return {'tools': [t['spec'] for t in TOOLS.values()]}
    if method == 'tools/call':
        name = params.get('name')
        args = params.get('arguments', {})
        if not isinstance(name, str) or not isinstance(args, dict):
            raise RpcError(-32602, 'Expected a tool name and an arguments object')
        t = TOOLS.get(name)
        if not t:
            raise RpcError(-32602, f'Unknown tool: {name}')
        schema = t['spec']['inputSchema']
        missing = sorted(set(schema.get('required', ())) - args.keys())
        unknown = sorted(args.keys() - schema.get('properties', {}).keys())
        if missing or unknown:
            issues = []
            if missing:
                issues.append('Missing arguments: ' + ', '.join(missing))
            if unknown:
                issues.append('Unknown arguments: ' + ', '.join(unknown))
            return {'content': text('. '.join(issues)), 'isError': True}
        try:
            return {'content': t['fn'](**args), 'isError': False}
        except (ToolError, ValueError) as e:
            return {'content': text(str(e)), 'isError': True}
        except mc.SetupError as e:
            return {'content': text(f'Setup problem: {e}'), 'isError': True}
        except (mc.RconError, OSError) as e:
            return {'content': text(f'{type(e).__name__}: {e}'), 'isError': True}
    if method == 'ping':
        return {}
    raise RpcError(-32601, f'Method not found: {method}')


def rpc_error(rid, code, message, *, data=None):
    error = {'code': code, 'message': message}
    if data is not None:
        error['data'] = data
    return {'jsonrpc': '2.0', 'id': rid, 'error': error}


class StdioSession:
    """One MCP client connection. Never dispatch notifications as tool calls."""

    def __init__(self):
        self.version = None

    def request(self, req):
        if not isinstance(req, dict) or req.get('jsonrpc') != '2.0' or not isinstance(req.get('method'), str):
            return rpc_error(None, -32600, 'Invalid request')
        if 'id' not in req:
            return None
        rid = req['id']
        if type(rid) not in (str, int):
            return rpc_error(None, -32600, 'Invalid request ID')
        params = req.get('params', {})
        if not isinstance(params, dict):
            return rpc_error(rid, -32602, 'params must be an object')
        meta = params.get('_meta', {})
        if not isinstance(meta, dict):
            return rpc_error(rid, -32602, '_meta must be an object')
        method = req['method']
        modern = method == 'server/discover' or PROTOCOL_KEY in meta
        if modern:
            requested = meta.get(PROTOCOL_KEY)
            if not isinstance(requested, str):
                return rpc_error(rid, -32602, f'Missing string metadata: {PROTOCOL_KEY}')
            if requested != MODERN_PROTOCOL:
                return rpc_error(rid, -32022, 'Unsupported protocol version', data={
                    'requested': requested, 'supported': [MODERN_PROTOCOL, *LEGACY_PROTOCOLS],
                })
            if not isinstance(meta.get(CLIENT_CAPABILITIES_KEY), dict):
                return rpc_error(rid, -32602, f'Missing object metadata: {CLIENT_CAPABILITIES_KEY}')
            if method == 'initialize':
                return rpc_error(rid, -32601, 'Use server/discover or send a self-contained request')
        else:
            if self.version is None and method not in ('initialize', 'ping'):
                return rpc_error(rid, -32002, 'Initialize the MCP session first')
            if self.version is not None and method == 'initialize':
                return rpc_error(rid, -32600, 'The MCP session is already initialized')
        try:
            if method == 'server/discover':
                result = {'supportedVersions': [MODERN_PROTOCOL, *LEGACY_PROTOCOLS],
                          'capabilities': {'tools': {}}, 'instructions': INSTRUCTIONS}
            else:
                result = handle(req)
        except RpcError as exc:
            return rpc_error(rid, exc.code, str(exc))
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return rpc_error(rid, -32603, 'Internal server error. See the MCP server log.')
        if modern:
            result.update(resultType='complete', _meta={SERVER_INFO_KEY: SERVER_INFO})
            if method in ('server/discover', 'tools/list'):
                result.update(ttlMs=0, cacheScope='private')
        elif method == 'initialize':
            self.version = result['protocolVersion']
        return {'jsonrpc': '2.0', 'id': rid, 'result': result}

    def receive(self, message):
        if isinstance(message, list) and message and self.version in BATCH_PROTOCOLS:
            return [reply for request in message if (reply := self.request(request)) is not None] or None
        return self.request(message)


def invalid_json_constant(value):
    raise ValueError(f'Invalid JSON constant: {value}')


def main():
    session = StdioSession()
    for raw in sys.stdin.buffer:
        if not raw.strip():
            continue
        try:
            message = json.loads(raw.decode('utf-8'), parse_constant=invalid_json_constant)
        except (ValueError, RecursionError):
            send(rpc_error(None, -32700, 'Parse error'))
        else:
            response = session.receive(message)
            if response is not None:
                send(response)


if __name__ == '__main__':
    main()
