"""Offline worksite inspection and publication regressions."""

from contextlib import ExitStack

import pytest

from megabuild import mcp_server
from megabuild.anvil import AIR, ChunkBuffer, canonical_state, worldfiles
from megabuild.geometry import VoxelPatch


def test_published_diff_probe_drop_and_restore(worksite):
    store = mcp_server._store(worksite)
    patch = VoxelPatch()
    patch.put(0, 5, 0, 'stone')
    first = store.replace_layer('base', patch, patch.palette)
    result = store.commit()
    assert result['diff'] == dict(
        bbox=[0, 5, 0, 0, 5, 0],
        added_voxels=1,
        removed_voxels=0,
        replaced_voxels=0,
        changed_chunks=1,
        top_chunks=[[0, 0, 1]],
    )
    api = mcp_server.MegaBuild()
    probe = lambda op, **kw: api.probe(worksite.name, op, **kw)
    assert probe('column', x=0, z=0)['top_y'] == 5
    assert probe('box', bounds=[0, 4, 0, 0, 5, 0])['non_air'] == 1
    assert probe('surface_map', bounds=[0, 0, 0, 0, 10, 0])['heights'] == [[5]]
    assert probe('raycast', eye=[0.5, 8, 0.5], target=[0.5, 4, 0.5])['hit_xyz'] == [0, 5, 0]
    patch.put(0, 5, 0, 'air')
    store.replace_layer('cut', patch, patch.palette)
    with pytest.raises(ValueError, match='publication'):
        probe('layer_of', xyz=[0, 5, 0])
    assert store.commit()['diff']['removed_voxels'] == 1
    records = probe('layer_of', xyz=[0, 5, 0])['writes']
    assert [(r['layer'], r['state']) for r in records] == [('base', 'minecraft:stone'), ('cut', AIR)]
    assert api.layer_commit(worksite.name, layer='cut', drop=True)['diff']['added_voxels'] == 1
    store.drop_layer('base')
    store.commit()
    store.rollback_layer('base', first)
    assert store.commit()['diff']['added_voxels'] == 1


def test_shared_readers_exclude_writer_on_same_instance(tmp_path):
    with ExitStack() as readers:
        for _ in range(2):
            readers.enter_context(worldfiles.instance_lock(tmp_path, shared=True))
        with worldfiles.instance_lock(tmp_path / 'other'):
            with pytest.raises(worldfiles.WorldBusyError):
                with worldfiles.instance_lock(tmp_path):
                    pass


@pytest.mark.parametrize(
    'states',
    [
        {'palette': []},
        {'palette': ['stone', 'air']},
        {'palette': ['stone', 'air'], 'data': [2] * 256},
        {'palette': ['stone', 'air'], 'data': [0]},
    ],
)
def test_invalid_palette_has_section_context(states):
    data = ChunkBuffer(2, -3).to_nbt()
    data['sections'][0]['block_states'] = states
    with pytest.raises(ValueError, match=r'2, -3, -4'):
        ChunkBuffer.from_nbt(data)


@pytest.mark.parametrize('state', ['stone_stairs[facing=up]', 'water[level=16]', 'oak_log[axis=w]'])
def test_invalid_block_properties(state):
    with pytest.raises(ValueError):
        canonical_state(state)


def test_export_copy_can_retry_after_interrupted_copy(tmp_path, monkeypatch):
    from megabuild.anvil import nbt

    world = tmp_path / 'world'
    world.mkdir()
    nbt.save_file(world / 'level.dat', nbt.Compound(Data=nbt.Compound()))
    output = tmp_path / 'release'

    def interrupt(src, dest):
        dest.mkdir()
        raise OSError('interrupted')

    with monkeypatch.context() as m:
        m.setattr(worldfiles, 'copy_world', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            mcp_server.export_copy(world, output)
    assert not output.exists()
    mcp_server.export_copy(world, output)
    assert (output / 'level.dat').read_bytes() == (world / 'level.dat').read_bytes()
    with pytest.raises(FileExistsError):
        mcp_server.export_copy(world, output)


def test_external_revision_invalidates_saved_image(worksite):
    client = mcp_server.MegaBuild()

    def preview():
        return client.render(worksite.name, name='fixed', view='top', width=64, height=64)[1].read_bytes()

    before = preview()
    store = mcp_server._store(worksite)
    patch = VoxelPatch()
    patch.paint((1, 4, 1, 8, 4, 8), 'gold_block')
    store.replace_layer('gold', patch, patch.palette)
    with pytest.raises(ValueError, match='publication'):
        preview()
    store.commit()
    assert preview() != before


def test_top_stair_audited_and_invalid_cut_leaves_no_holes():
    from megabuild.audit import audit
    from megabuild.terrain import cut_stair_clearance
    from types import SimpleNamespace

    patch = VoxelPatch()
    cells = [(0, 2027, 0), (1, 2028, 0)]
    stairs = dict(kind='stairs', cells=cells, treads=[(p, p) for p in cells])
    with pytest.raises(ValueError):
        cut_stair_clearance(patch, SimpleNamespace(ground_at=lambda *_: 2028), stairs)
    assert patch.bounds() is None
    report = audit(patch, (0, 2026, 0, 1, 2031, 0), features=[stairs], facade_span=None)
    assert {e['kind'] for e in report['errors']} >= {'insufficient_world_headroom', 'broken_stairway'}


def test_runtime_rebind_and_current_boot_log(tmp_path, monkeypatch):
    import socket
    from lab import mega_runtime

    monkeypatch.setattr(mega_runtime, 'AUDIT', tmp_path)
    runtime = mega_runtime.IsolatedServer(tmp_path / 'demo')
    runtime.server.mkdir(parents=True)
    with socket.socket() as occupied:
        occupied.bind(('127.0.0.1', 0))
        runtime.game_port = occupied.getsockname()[1]
        props = runtime.server / 'server.properties'
        props.write_text(f'server-port={runtime.game_port}\nrcon.port={runtime.rcon_port}\n')
        runtime.check_ports()
        assert runtime.game_port != occupied.getsockname()[1]
        assert f'server-port={runtime.game_port}' in props.read_text()
    runtime.console.write_bytes(b'[server/ERROR] old\n')
    offset = runtime.console.stat().st_size
    with runtime.console.open('ab') as stream:
        stream.write(b'clean startup\n')
    assert runtime.log_errors(since_offset=offset) == (0, [])


def test_nearly_horizontal_camera_crosses_negative_integer_boundary():
    import subprocess
    import sys

    program = """from megabuild.geometry import VoxelPatch
from megabuild.renderer import Renderer
p=VoxelPatch()
p.paint((0,63,0,15,63,0),'stone')
r=Renderer(p,(0,63,0,15,65,0))
im=r.perspective({'eye':[0.5,64.000000001,0.5],'target':[10.5,63.999999999,0.5]},width=1,height=1)
assert im.size == (1,1)
"""
    subprocess.run([sys.executable, '-c', program], check=True, timeout=15)


def test_native_checks_distinguish_type_and_requested_state():
    from megabuild.verify import verify

    class Server:
        def command(self, text):
            if text.startswith('forceload add'):
                return 'Marked chunk'
            if text.startswith('forceload'):
                return ''
            x = int(text.split()[3])
            wanted = text.split()[-1]
            # The native predicate expands the omitted north/bottom defaults.
            actual = [{}, {'facing': 'east'}, {'half': 'top'}][x]
            properties = dict(facing='north', half='bottom') | actual
            if '[' in wanted:
                key, value = wanted.partition('[')[2][:-1].split('=')
                if properties[key] != value:
                    return 'Test failed'
            return 'Test passed'

    samples = {
        (0, 0): {
            (0, 1, 0): 'stone_stairs[facing=north]',
            (1, 1, 0): 'stone_stairs[facing=north]',
            (2, 1, 0): 'stone_stairs[half=bottom]',
            (0, 2, 0): 'stone_stairs',
        }
    }
    rows = verify(Server(), samples)
    assert all(r['type_match'] for r in rows)
    assert [r['state_match'] for r in rows] == [True, False, False, None]


def test_port_stolen_after_preflight_is_retried_once(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from lab import mega_runtime

    monkeypatch.setattr(mega_runtime, 'AUDIT', tmp_path)
    runtime = mega_runtime.IsolatedServer(tmp_path / 'demo')
    runtime.server.mkdir(parents=True)
    props = runtime.server / 'server.properties'
    props.write_text(f'server-port={runtime.game_port}\nrcon.port={runtime.rcon_port}\n')
    attempts = []

    @contextmanager
    def boot(wait):
        attempts.append(runtime.game_port)
        runtime.start_offset = runtime.console.stat().st_size if runtime.console.exists() else 0
        if len(attempts) == 1:
            runtime.console.write_bytes(b'Failed to bind to port\n')
            raise RuntimeError('port collision')
        yield 'connected'

    monkeypatch.setattr(runtime, '_boot', boot)
    with runtime.running() as result:
        assert result == 'connected' and attempts[0] != attempts[1]


def test_both_disk_readers_reject_invalid_section_in_strict_mode(tmp_path):
    from megabuild.anvil import AnvilWorld, GeometryReader, mc, nbt
    import zlib

    world = AnvilWorld(tmp_path)
    doc = ChunkBuffer(-1, 2).to_nbt()
    doc['sections'][3]['block_states'] = nbt.Compound(palette=nbt.List(nbt.TAG_STRING, ['stone', 'air']))
    packed = bytes([2]) + zlib.compress(nbt.dumps(doc))
    with world.edit() as edit:
        edit.write_region(-1, 0, {(-1, 2): packed})
    for reader in (GeometryReader, mc.WorldReader):
        with pytest.raises(OSError, match=r'-1, 2, -1'):
            reader(str(tmp_path)).chunk(-1, 2)
        assert reader(str(tmp_path), strict=False).chunk(-1, 2) is None
