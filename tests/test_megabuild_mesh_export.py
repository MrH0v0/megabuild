from pathlib import Path
from megabuild import mcp_server
from megabuild.geometry import VoxelPatch
from test_megabuild_scene import stage


def test_cuboid_crossing_chunk_seam_has_six_outward_quads(worksite):
    import numpy as np

    p = VoxelPatch()
    p.paint((-3, 0, 0, 15, 3, 5), 'stone')
    stage(worksite, 'mass', p, [dict(id='tower', kind='building', bbox=[-3, 0, 0, 15, 3, 5])])
    report = mcp_server.MegaBuild().export_mesh(worksite.name, name='tower', node='tower')
    obj = Path(report['obj'])
    mtl = Path(report['mtl'])
    assert obj.parent == mtl.parent and mtl.is_file()
    lines = obj.read_text().splitlines()
    vertices = [np.array([float(n) for n in l.split()[1:]]) for l in lines if l.startswith('v ')]
    faces = [[int(n) - 1 for n in l.split()[1:]] for l in lines if l.startswith('f ')]
    assert len(faces) == 6
    center = np.array([6.5, 2, 3])
    for f in faces:
        a, b, c, d = [vertices[i] for i in f]
        assert np.cross(b - a, c - a) @ (a - center) > 0
    assert 'mtllib ' + mtl.name in lines and 'newmtl' in mtl.read_text()


def test_offline_hillside_from_blockout_to_reviewed_asset_and_mesh(worksite):
    from PIL import Image

    api = mcp_server.MegaBuild()
    terrain = dict(
        bounds=[-8, 0, -8, 16, 12, 16],
        relief=8,
        terraces=[dict(x=2, z=2, y=5, radius_x=7, radius_z=6, taper=0.2)],
    )
    api.layer_commit(worksite.name, layer='00_land', terrain=terrain)
    xyz = [0, 6, 0]
    bbox = [0, 6, 0, 6, 10, 6]
    api.layer_commit(worksite.name, blockout=[dict(id='garden', kind='garden', bbox=bbox)])
    api.render(
        worksite.name, name='section', view='section_z', slice_at=3, mode='semantic', quality='preview'
    )
    api.layer_commit(worksite.name, layer='05_blockout', drop=True)
    api.save_prefab(
        worksite.name,
        'trellis',
        dict(primitive='garden_pergola', params=dict(width=7, depth=7, height=4)),
        ports={'path': [3, -1, 0]},
    )
    api.inspect_prefab(worksite.name, 'trellis', size=160)
    api.inspect_prefab(worksite.name, 'trellis', accept=True)
    api.layer_commit(
        worksite.name,
        layer='20_gardens',
        placements=[
            dict(name='trellis', at=xyz, node=dict(id='garden', kind='garden', bbox=bbox, land_use='garden'))
        ],
    )
    record = api.scene(worksite.name, 'list')['nodes'][0]
    assert list(record['ports']['path']['xyz']) == [3, 5, 0]
    audit = api.audit(worksite.name, facade_span=None)
    assert audit['passed'], audit['errors']
    _, image = api.render(worksite.name, name='hero', frame_target='garden', quality='preview')
    assert Image.open(image).getextrema()[0][0] < Image.open(image).getextrema()[0][1]
    report = api.export_mesh(worksite.name, name='reviewed', node='garden')
    assert report['quads'] > 6 and report['materials'] >= 2
