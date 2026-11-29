"""Probe: verify every block id used by the city generator exists on this server."""
import sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('MC_SERVER_DIR', os.path.join(ROOT, 'mcserver', 'lab', 'server'))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))
import mc

PALETTE = [
    'quartz_block', 'smooth_quartz', 'chiseled_quartz_block', 'quartz_pillar',
    'quartz_stairs[facing=north]', 'quartz_slab', 'quartz_bricks',
    'white_concrete', 'white_wool', 'calcite', 'diorite', 'polished_diorite',
    'stone_bricks', 'chiseled_stone_bricks', 'cracked_stone_bricks', 'stone',
    'andesite', 'polished_andesite', 'polished_andesite_stairs[facing=north]',
    'tuff', 'polished_tuff', 'deepslate', 'deepslate_tiles', 'dripstone_block',
    'gravel', 'grass_block', 'moss_block', 'mossy_cobblestone',
    'gold_block', 'lapis_block', 'blue_concrete', 'blue_wool',
    'blue_stained_glass', 'light_blue_stained_glass', 'blue_glazed_terracotta',
    'blue_terracotta', 'blue_ice', 'dark_oak_leaves', 'oak_leaves',
    'azalea_leaves', 'flowering_azalea_leaves', 'cornflower', 'blue_orchid',
    'water', 'lantern[hanging=true]', 'lantern', 'end_rod', 'glowstone',
    'oak_fence', 'stone_brick_stairs[facing=north]', 'stone_brick_slab',
    'iron_bars', 'brick', 'terracotta', 'stripped_dark_oak_log[axis=y]',
    'dark_oak_log[axis=y]', 'sea_lantern', 'chiseled_sandstone',
]

BASE = (400, 2045, 400)
cmds = []
for i, b in enumerate(PALETTE):
    cmds.append(f'setblock {BASE[0] + i} {BASE[1]} {BASE[2]} {b}')
with mc.loaded_area((BASE[0], BASE[2], BASE[0] + len(PALETTE), BASE[2])):
    res = mc.cmds(cmds)

bad = [(c.split()[-1], o) for c, o in res if o and not o.lower().startswith('changed the block')]
print('probed', len(PALETTE), 'ids; failures:', len(bad))
for b, o in bad:
    print('  FAIL', b, '->', o)