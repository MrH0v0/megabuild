"""Approximate map colours for block names (used by preview renders)."""

COL = [
    ('cherry_leaves', (240, 170, 210)), ('flowering_azalea', (150, 160, 70)), ('azalea_leaves', (95, 140, 50)),
    ('spruce_leaves', (50, 90, 60)), ('birch_leaves', (120, 160, 80)), ('jungle_leaves', (60, 150, 40)),
    ('oak_leaves', (70, 135, 45)), ('leaves', (70, 135, 45)), ('pink_petals', (240, 160, 200)),
    ('grass_block', (100, 170, 70)), ('moss', (90, 140, 50)), ('short_grass', (110, 175, 75)),
    ('tall_grass', (110, 175, 75)), ('water', (60, 110, 230)), ('lava', (255, 120, 20)), ('magma', (200, 80, 20)),
    ('snow', (245, 250, 255)), ('blue_ice', (120, 170, 255)), ('packed_ice', (160, 190, 245)), ('ice', (170, 200, 250)),
    ('red_sand', (190, 100, 40)), ('sandstone', (220, 205, 150)), ('sand', (230, 215, 160)),
    ('orange_terracotta', (160, 85, 40)), ('yellow_terracotta', (185, 135, 40)), ('white_terracotta', (210, 180, 160)),
    ('red_terracotta', (145, 60, 45)), ('brown_terracotta', (80, 55, 35)), ('light_gray_terracotta', (135, 105, 95)),
    ('terracotta', (150, 95, 65)), ('blackstone', (45, 40, 45)), ('basalt', (75, 75, 80)),
    ('deepslate_tile', (55, 55, 60)), ('deepslate', (70, 70, 75)), ('obsidian', (25, 15, 40)), ('tuff', (110, 110, 100)),
    ('calcite', (225, 225, 220)), ('andesite', (135, 135, 135)), ('stone_brick', (125, 125, 125)),
    ('cobble', (115, 115, 115)), ('stone', (125, 125, 125)), ('gravel', (130, 120, 115)),
    ('dirt_path', (150, 120, 70)), ('coarse_dirt', (120, 85, 60)), ('rooted', (130, 95, 70)), ('dirt', (125, 90, 60)),
    ('clay', (160, 165, 180)), ('mud', (60, 55, 60)), ('dark_oak', (65, 45, 25)), ('cherry_wood', (55, 30, 40)),
    ('cherry', (225, 170, 165)), ('spruce', (110, 80, 50)), ('birch', (215, 205, 160)), ('jungle', (150, 110, 70)),
    ('oak', (160, 130, 80)), ('wool', (240, 240, 245)), ('concrete', (200, 200, 200)), ('glass', (200, 225, 235)),
    ('amethyst', (160, 110, 210)), ('lantern', (255, 200, 90)), ('torch', (255, 210, 100)),
    ('chain', (60, 60, 70)), ('vine', (60, 110, 40)), ('roots', (140, 100, 70)), ('cave_vines', (90, 130, 40)),
    ('lily', (40, 120, 30)), ('cane', (130, 180, 80)), ('cactus', (60, 130, 40)), ('wildflowers', (240, 220, 90)),
    ('firefly', (60, 90, 40)), ('rose', (200, 30, 40)), ('peony', (230, 170, 220)), ('lilac', (200, 150, 220)),
    ('orchid', (60, 170, 230)), ('leaf_litter', (170, 120, 60)), ('flower', (230, 100, 100)),
    ('tulip', (240, 150, 190)), ('poppy', (220, 40, 40)), ('dandelion', (250, 220, 40)), ('cornflower', (80, 110, 230)),
    ('daisy', (240, 240, 230)), ('allium', (190, 120, 230)), ('bluet', (220, 230, 240)),
    ('dry_grass', (190, 170, 100)), ('dead_bush', (130, 95, 50)), ('bush', (80, 130, 50)), ('copper', (190, 110, 80)),
    ('gold', (240, 200, 60)), ('iron', (210, 210, 210)), ('diamond', (100, 230, 225)), ('emerald', (40, 200, 90)),
    ('redstone', (180, 20, 20)), ('quartz', (235, 230, 225)), ('prismarine', (90, 170, 150)),
    ('bricks', (150, 75, 60)), ('netherrack', (110, 40, 40)), ('end_stone', (220, 220, 160)), ('purpur', (170, 120, 170)),
    ('bedrock', (60, 60, 60)), ('planks', (160, 130, 80)), ('log', (110, 85, 55)),
]


def color(name):
    s = name.replace('minecraft:', '')
    # A solid redstone block is red; the generic stone match still fits redstone ore.
    if s == 'redstone_block':
        return (180, 20, 20)
    for k, c in COL:
        if k in s:
            return c
    return (200, 0, 200)
