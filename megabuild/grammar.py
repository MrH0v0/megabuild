"""Architectural voxel primitives with clear apertures, real states and supports."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .anvil import UNSET, Palette
from .geometry import VoxelPatch
from .terrain import ground_skirt


@dataclass(frozen=True, slots=True)
class Masonry:
    body: str = 'smooth_quartz'
    rib: str = 'quartz_bricks'
    trim: str = 'calcite'
    stairs: str = 'smooth_quartz_stairs'
    slab: str = 'smooth_quartz_slab'
    wall: str = 'diorite_wall'
    glass: str = 'light_blue_stained_glass_pane'
    roof: str = 'polished_diorite'
    roof_stairs: str = 'polished_diorite_stairs'
    roof_slab: str = 'polished_diorite_slab'


WHITE = Masonry()
WARM = Masonry(body='smooth_sandstone', rib='sandstone', trim='bone_block',
               stairs='smooth_sandstone_stairs', slab='smooth_sandstone_slab', wall='sandstone_wall',
               glass='cyan_stained_glass_pane', roof='polished_andesite',
               roof_stairs='polished_andesite_stairs', roof_slab='polished_andesite_slab')
BLUE_GOLD = ('lapis_block', 'blue_concrete', 'light_blue_concrete', 'gold_block', 'waxed_cut_copper')
MASONRY_PRESETS = {'white': WHITE, 'warm_white': WARM}
_AIR = 'minecraft:air'


def _stair(block, facing, half='bottom', shape='straight'):
    return f'{block}[facing={facing},half={half},shape={shape},waterlogged=false]'


def _slab(block, side='top'):
    return f'{block}[type={side},waterlogged=false]'


def _arch(u, y, radius, spring, rise, pointed=False):
    r = np.abs(u) / radius
    center = 0.85 if pointed else 0
    profile = np.sqrt(np.maximum(0, 1 + 2 * center - r * r - 2 * r * center))
    return (r <= 1) & (y <= spring + rise * profile / math.sqrt(1 + 2 * center))


def _arch_height(u, radius, spring, rise, pointed=False):
    r = abs(u) / radius
    center = 0.85 if pointed else 0
    return math.floor(spring + rise * math.sqrt(max(0, 1 + 2 * center - r * r - 2 * r * center))
                      / math.sqrt(1 + 2 * center))


def arch_vault(span, rise, spring, depth, *, rings=3, ring_width=2, gothic=False, materials=WHITE, palette=None):
    """An arch facing south, with independently recessed concentric voussoirs."""
    if min(span, rise, spring, depth) < 3 or rings < 2 or ring_width < 1:
        raise ValueError('Arch dimensions need at least two distinct masonry bands')
    patch = VoxelPatch(palette)
    radius = (span - 1) / 2
    outer = rings * ring_width + 1
    width = math.ceil(radius + outer)
    apex = spring + rise + outer
    z0 = -(depth // 2)
    z1 = z0 + depth - 1
    y0 = 0

    def profile(x, y, offset):
        return _arch(x, y, radius + offset, spring, rise + offset, gothic)

    box = (-width, y0, z0, width, apex, z1)
    patch.paint((-width, y0, z0 - rings, width, apex, z1 + rings),
                _AIR, lambda x, y, z: profile(x, y, 0))
    patch.paint(box, materials.body, lambda x, y, z: profile(x, y, outer) & ~profile(x, y, 0))
    for band in range(rings):
        inner = band * ring_width
        outer_band = inner + ring_width
        trim = materials.trim if band % 2 == 0 else materials.rib
        projection = band + 1
        box = (-width, y0, z0 - projection, width, apex, z1 + projection)
        patch.paint(box, trim, lambda x, y, z: profile(x, y, outer_band) & ~profile(x, y, inner))

    # Cut away the blocky inner soffit edge with real upside-down stairs, keeping the aperture empty.
    for x in range(-math.floor(radius), math.floor(radius) + 1):
        y = _arch_height(x, radius, spring, rise, gothic) + 1
        nxt = _arch_height(x + (1 if x < 0 else -1), radius, spring, rise, gothic)
        state = (_stair(materials.stairs, 'west' if x < 0 else 'east', 'top')
                 if x != 0 and nxt > y - 1 else _slab(materials.slab))
        patch.paint((x, y, z0 - 1, x, y, z1 + 1), state)
    patch.paint((-1, apex - 1, z0 - rings, 1, apex + 2, z1 + rings), materials.rib)
    for side in (-1, 1):
        pilaster = side * (math.floor(radius) + outer)
        patch.paint((pilaster, 0, z0 - rings, pilaster, spring + 2, z1 + rings), materials.body)
        for y in (0, 1, spring, spring + 2):
            patch.paint((pilaster - 1, y, z0 - rings, pilaster + 1, y, z1 + rings), materials.trim)
    passage = [(x, y, z) for x in range(-math.floor(radius), math.floor(radius) + 1,
                                      max(1, int(span / 32)))
               for y in range(1, _arch_height(x, radius, spring, rise, gothic) + 1,
                              max(1, (spring + rise) // 24))
               for z in range(z0, z1 + 1)]
    clearance = [((x, 1, z), (x, _arch_height(x, radius, spring, rise, gothic), z))
                 for x in range(-math.floor(radius), math.floor(radius) + 1)
                 for z in range(z0 - rings, z1 + rings + 1)]
    patch.features.append({'kind': 'arch', 'cells': passage, 'clearance_spans': clearance})
    return patch


def recessed_window(width, height, depth, *, gothic=True, materials=WHITE, palette=None):
    """A deep masonry embrasure with a recessed glazing and tracery plane."""
    if width < 5 or height < 7 or depth < 4:
        raise ValueError('A recessed window needs room for a reveal and glazing')
    patch = VoxelPatch(palette)
    radius = (width - 1) / 2
    spring = max(2, height - math.ceil(width * 0.64))
    rise = height - spring - 1
    edge = math.ceil(radius) + 2
    bounds = (-edge, 0, 0, edge, height + 2, depth)
    patch.paint(bounds, materials.body)
    patch.paint(bounds, _AIR, lambda x, y, z: (y > 0) & _arch(x, y, radius, spring, rise, gothic))
    jamb = lambda x, y, z: _arch(x, y, radius + 1, spring, rise + 1, gothic) & ~_arch(
        x, y, radius, spring, rise, gothic)
    patch.paint((-edge, 1, depth - 1, edge, height + 1, depth + 1), materials.trim, jamb)
    patch.paint((-edge, 0, depth - 1, edge, 0, depth + 1), _slab(materials.slab))
    glazing = lambda x, y, z: _arch(x, y, radius - 1, spring, rise - 1, gothic)
    patch.paint((-edge, 1, 1, edge, height - 1, 1), materials.glass, glazing)
    patch.paint((0, 1, 2, 0, height - 2, 2), materials.wall)
    return patch


def arcade_colonnade(bays, span, story_height, depth, *, stories=1, radius=None, materials=WHITE, palette=None):
    """A colonnade in the X direction, or circular with the same bay spacing."""
    if min(bays, stories) < 1 or span < 7 or story_height < 8 or depth < 3:
        raise ValueError('Arcade needs bays, full-height columns and a masonry depth')
    total = bays * span
    if radius is not None and (radius <= depth or total / radius > 2 * math.pi):
        raise ValueError('Arcade arc must fit on one circle')
    patch = VoxelPatch(palette)
    if radius is None:
        horizontal = (-1, -(depth // 2), total + 1, depth // 2)

        def coordinates(x, z):
            return x, np.abs(z)
    else:
        reach = math.ceil(radius + depth)
        horizontal = (-reach, -reach, reach, reach)

        def coordinates(x, z):
            return np.mod(np.arctan2(x, z), 2 * math.pi) * radius, np.abs(np.hypot(x, z) - radius)

    x0, z0, x1, z1 = horizontal
    bounds = (x0, 0, z0, x1, stories * story_height + 1, z1)

    def mask(x, y, z, layer):
        u, axial = coordinates(x, z)
        local = np.mod(u, span) - span / 2
        rel = np.mod(y, story_height)
        spring = int(story_height * 0.55)
        rise = story_height - spring - 3
        aperture = _arch(local, rel, span * 0.35, spring, rise)
        ring = _arch(local, rel, span * 0.46, spring, rise + 1)
        domain = (u >= 0) & (u <= total) & (axial <= depth / 2)
        trim = (rel <= 1) | (rel == spring) | (rel >= story_height - 2)
        if layer == 'air':
            return domain & aperture & (y < stories * story_height) & (rel > 1)
        if layer == 'body':
            return domain & ~aperture & (y < stories * story_height)
        if layer == 'rib':
            return domain & ring & ~aperture & (y < stories * story_height) & (rel > 1)
        if layer == 'trim':
            return (u >= 0) & (u <= total) & (axial <= depth / 2 + 0.5) & trim & (
                (~aperture) | (rel >= story_height - 2) | (y == stories * story_height))
        return domain & (axial >= depth / 2 - 0.8) & (y == stories * story_height + 1)

    for state, layer in ((_AIR, 'air'), (materials.body, 'body'), (materials.rib, 'rib'),
                         (materials.trim, 'trim'), (materials.wall, 'rail')):
        patch.paint(bounds, state, lambda x, y, z: mask(x, y, z, layer))
    return patch


def _octagon(x, z):
    ax, az = np.abs(x), np.abs(z)
    return np.maximum(ax, az) + np.minimum(ax, az) * 0.43


def spire_tower(width, height, *, stages=3, materials=WHITE, palette=None):
    """Octagonal, tapered tower with a deep traceried shaft, buttresses and spire."""
    if width < 13 or height < 28 or not 2 <= stages <= 6:
        raise ValueError('A spire tower needs a wide footing and at least two taper stages')
    patch = VoxelPatch(palette)
    radius = (width - 1) / 2
    wall_top = int(height * 0.66)
    edges = np.rint(np.linspace(0, wall_top, stages + 1)).astype(int)
    for stage, (start, stop) in enumerate(zip(edges, edges[1:])):
        r = radius * (1 - 0.13 * stage)
        low, high = int(start), int(stop) - 1
        outer = math.ceil(r + 2)
        bounds = (-outer, low, -outer, outer, high, outer)
        patch.paint(bounds, materials.body, lambda x, y, z: (
            (_octagon(x, z) <= r) & ((_octagon(x, z) >= r - 3) | (y <= low + 1) | (y == high))))
        patch.paint(bounds, materials.rib, lambda x, y, z: (
            (_octagon(x, z) <= r + 1) & (_octagon(x, z) >= r - 1)
            & ((y == low + 2) | (y == high - 1))))
        # Full-depth lancets and a glass screen set behind the wall.
        for axis in (0, 2):
            for direction in (-1, 1):
                window_radius = max(1.5, r / 5)
                spring = max(2, (high - low) // 2 - 3)
                rise = max(1, (high - low) - spring - 6)

                def reveal(x, y, z, throat=False):
                    u, d = (x, z) if axis == 2 else (z, x)
                    plane = math.floor(r - 2)
                    d *= direction
                    return (d == plane if throat else d >= plane) & (y >= low + 3) & _arch(
                        u, y - low - 3, window_radius - int(throat) * 0.4, spring, rise, True)

                patch.paint(bounds, _AIR, reveal)
                patch.paint(bounds, materials.glass, lambda x, y, z: reveal(x, y, z, True))
        # Attached ribs flare toward the base; their thin upper steps stay tied into the shell.
        if stage == 0:
            extent = outer + 2
            patch.paint((-extent, low, -extent, extent, high, extent), materials.trim,
                        lambda x, y, z: (np.minimum(np.abs(x), np.abs(z)) >= r * 0.48)
                        & (np.abs(np.abs(x) - np.abs(z)) <= 1)
                        & (_octagon(x, z) <= r + 4 - (y - low) / max(2, high - low) * 3)
                        & (_octagon(x, z) >= r - 1.4))
            if high - low >= 14:
                gap = max(4, round(r * 0.42))
                flight = math.floor(r) + gap
                height_at_wall = round(high * 0.86)
                height_at_pier = round(high * 0.44)
                thickness = 3 + math.ceil((height_at_wall - height_at_pier) / gap)
                for axis in (0, 2):
                    for side in (-1, 1):
                        def buttress(x, y, z):
                            lateral, outward = (x, z) if axis == 2 else (z, x)
                            outward = side * outward
                            trans = (flight - outward) / gap
                            top = height_at_pier + (height_at_wall - height_at_pier) * np.clip(trans, 0, 1)
                            soffit = top - thickness - np.sin(np.pi * np.clip(trans, 0, 1)) * 2
                            pier = (outward >= flight - 1) & (outward <= flight + 1)
                            beam = (outward >= r - 1) & (outward <= flight) & (y >= soffit)
                            attach = ((outward >= r - 5) & (outward < r) & (y >= height_at_wall - thickness))
                            return (np.abs(lateral - side * round(r / 3)) <= 1) & (y <= top) & (pier | beam | attach)

                        reach = flight + 1
                        patch.paint((-reach, low, -reach, reach, high, reach), materials.rib, buttress)
    r = radius * (1 - 0.13 * (stages - 1))
    collar = math.ceil(r + 2)
    patch.paint((-collar, wall_top - 1, -collar, collar, wall_top + 1, collar), materials.trim,
                lambda x, y, z: _octagon(x, z) <= r + 1)
    patch.paint((-collar, wall_top + 2, -collar, collar, wall_top + 3, collar), materials.wall,
                lambda x, y, z: (_octagon(x, z) >= r - 1) & (_octagon(x, z) <= r + 1)
                & ((np.abs(x) + np.abs(z)) % 3 != 1))
    roof_base = wall_top + 2
    for y in range(roof_base, height):
        f = (y - roof_base) / max(1, height - roof_base - 1)
        r_y = max(0, r * (1.0 - f) ** 1.30)
        lim = math.ceil(r_y)
        patch.paint((-lim, y, -lim, lim, y, lim), materials.roof if y % 7 else materials.trim,
                    lambda x, _, z: _octagon(x, z) <= r_y)
    return patch


def rotunda_dome(radius, height, *, columns=12, dome_rise=None, materials=WHITE, palette=None):
    """Circular colonnade, annular entablature and a ribbed ellipsoidal dome."""
    rise = max(4, round(radius * 0.64)) if dome_rise is None else dome_rise
    if radius < 7 or height < 8 or columns < 6 or rise < 3:
        raise ValueError('Rotunda radius, height or column count is too small')
    patch = VoxelPatch(palette)
    extent = radius + 2
    bounds = (-extent, 0, -extent, extent, height + rise + 3, extent)
    radial = lambda x, z: np.hypot(x, z)
    patch.paint(bounds, materials.rib, lambda x, y, z: (y <= 1) & (radial(x, z) <= radius + 1))
    for theta in np.linspace(0, 2 * np.pi, columns, endpoint=False):
        px, pz = round((radius - 1) * np.cos(theta)), round((radius - 1) * np.sin(theta))
        patch.paint((px - 1, 1, pz - 1, px + 1, height - 1, pz + 1), materials.body,
                    lambda x, y, z: (np.abs(x - px) + np.abs(z - pz) <= 1) | (y <= 2) | (y >= height - 2))
    patch.paint(bounds, materials.trim, lambda x, y, z: (y >= height - 2) & (y <= height)
                & (radial(x, z) <= radius + 1) & (radial(x, z) >= radius - 4))
    for y in range(height, height + rise + 1):
        t = (y - height) / rise
        outside = radius * math.sqrt(max(0, 1 - t * t))
        inside = max(0, radius * math.sqrt(max(0, 1 - ((y + 1 - height) / rise) ** 2)) - 2)
        layer = (-extent, y, -extent, extent, y, extent)
        patch.paint(layer, materials.body,
                    lambda x, y, z: (radial(x, z) <= outside) & (radial(x, z) >= inside))
        patch.paint(layer, materials.rib, lambda x, y, z: (radial(x, z) <= outside) & (radial(x, z) >= inside)
                    & (np.abs(np.sin(np.arctan2(x, z) * 4) * radial(x, z)) <= 1.1))
    patch.paint((-1, height + rise, -1, 1, height + rise + 2, 1), materials.trim)
    return patch


def pitched_roof(width, depth, *, hipped=False, eaves=1, materials=WHITE, palette=None):
    """A gable or hip roof whose pitches use the block stair collision shapes."""
    if min(width, depth) < 5 or eaves < 0:
        raise ValueError('Roof dimensions are too small')
    patch = VoxelPatch(palette)
    x0, z0, x1, z1 = -eaves, -eaves, width + eaves - 1, depth + eaves - 1
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            distances = (x - x0, x1 - x, z - z0, z1 - z) if hipped else (x - x0, x1 - x)
            y = min(distances)
            side = distances.index(y)
            if y == (x1 - x0) // 2 and not hipped:
                state = _slab(materials.roof_slab, 'bottom')
            else:
                shape = 'outer_left' if hipped and distances.count(y) == 2 else 'straight'
                state = _stair(materials.roof_stairs, ('east', 'west', 'south', 'north')[side], shape=shape)
            patch.put(x, y, z, state)
            # Adjacent staircase rows have one block of contact through the underlayment.
            if y:
                patch.put(x, y - 1, z, materials.roof)
    if not hipped:
        for z in (0, depth - 1):
            patch.paint((0, 0, z, width - 1, (width - 1) // 2, z), materials.body,
                        lambda x, y, _: y < np.minimum(x, width - 1 - x))
    return patch


def grounded_stairway(start, end, width, terrain=None, *, materials=WHITE, palette=None):
    """An integer-grade, cardinal stair with walkable landings and bearing walls."""
    x0, y0, z0 = start
    x1, y1, z1 = end
    if (x0 == x1) == (z0 == z1) or width < 3:
        raise ValueError('Stairway needs one horizontal axis and at least three blocks of width')
    length = abs(x1 - x0) + abs(z1 - z0)
    if abs(y1 - y0) > length:
        raise ValueError('Stair run must allow at most one vertical block per tread')
    dx, dz = (x1 - x0) // length, (z1 - z0) // length
    ascending = y1 >= y0
    fx, fz = (dx, dz) if ascending else (-dx, -dz)
    facing = {(1, 0): 'east', (-1, 0): 'west', (0, 1): 'south', (0, -1): 'north'}[fx, fz]
    patch = VoxelPatch(palette)
    levels = [y0 + round((y1 - y0) * step / length) for step in range(length + 1)]
    cells, treads = [], []
    first_tread, last_tread = 1 - width // 2, width - width // 2 - 2
    for step, y in enumerate(levels):
        x, z = x0 + dx * step, z0 + dz * step
        cells.append((x, y, z))
        treads.append(((x - dz * first_tread, y, z + dx * first_tread),
                       (x - dz * last_tread, y, z + dx * last_tread)))
        previous = step - 1 if ascending else step + 1
        lower_neighbor = 0 <= previous <= length and levels[previous] < y
        for across in range(-(width // 2), width - width // 2):
            bx, bz = x - dz * across, z + dx * across
            patch.put(bx, y - 1, bz, materials.body)
            patch.support(bx, y - 1, bz)
            side = across in (-(width // 2), width - width // 2 - 1)
            state = materials.trim if side else (_stair(materials.stairs, facing) if lower_neighbor
                                                   else _slab(materials.slab))
            patch.put(bx, y, bz, state)
            if side:
                patch.put(bx, y + 1, bz, materials.wall)
    patch.features.append({'kind': 'stairs', 'cells': cells, 'treads': treads})
    if terrain is not None:
        footing = ground_skirt(patch, terrain)
        for part in footing:
            patch.write((part.cx * 16, part.sy * 16, part.cz * 16), part.ids, 'keep_solid')
    return patch


def foliage_cluster(seed, count=9, *, radius=7, height=10, species='cypress', palette=None):
    """A small grove of conifers or clipped bushes rooted at y=0."""
    if radius < 0 or height < 2 or count < 1 or species not in ('cypress', 'pine', 'shrub'):
        raise ValueError('Invalid foliage-cluster dimensions or species')
    rng = np.random.default_rng(seed)
    patch = VoxelPatch(palette)
    occupied = set()
    trunks = []
    for x, z in rng.integers(-radius, radius + 1, size=(count, 2)):
        x, z = int(x), int(z)
        if x * x + z * z > radius * radius or (x, z) in occupied:
            continue
        occupied.add((x, z))
        h = max(2, height + int(rng.integers(-2, 3)))
        if species == 'shrub':
            h = max(2, h // 3)
        trunks.append((x, z, h))
        patch.support(x, 0, z)
        for y in range(max(1, h // 4), h + 1):
            fraction = y / h
            r = ((1.3 + 1.9 * np.sin(np.pi * fraction)) if species == 'cypress'
                 else (1 + (1 - fraction) * (4 if species == 'pine' else 2)))
            if y == h:
                r = 0.8
            span = math.ceil(r)
            patch.paint((x - span, y, z - span, x + span, y, z + span), 'spruce_leaves',
                        lambda px, _, pz: ((px - x) ** 2 + (pz - z) ** 2 <= r * r)
                        & (((px != x) | (pz != z)) | (y == h)))
    for x, z, h in trunks:
        patch.paint((x, 0, z, x, h - 1, z), 'spruce_log[axis=y]')
    return patch


def waterfall(steps, width, *, palette=None):
    """Layered water sources and falling sheets along descending XYZ steps."""
    if width < 2 or len(steps) < 2:
        raise ValueError('A waterfall needs descending steps and a visible width')
    patch = VoxelPatch(palette)
    for (x, y, z), (nx, ny, nz) in zip(steps, steps[1:]):
        if ny >= y or (nx != x and nz != z):
            raise ValueError('Waterfall steps must descend on a cardinal line')
        # Horizontal shelves are water source surfaces, vertical faces are falling water.
        along_x = nx != x
        dx, dz = max(-1, min(1, nx - x)), max(-1, min(1, nz - z))
        offsets = range(-(width // 2), width - width // 2)
        for offset in offsets:
            ox, oz = (0, offset) if along_x else (offset, 0)
            for i in range(abs(nx - x) + abs(nz - z) + 1):
                patch.put(x + dx * i + ox, y, z + dz * i + oz, 'water[level=0]')
            patch.paint((nx + ox, ny, nz + oz, nx + ox, y - 1, nz + oz), 'water[level=8]')
    return patch


def columned_portico(bays, span, story_height, depth, *, stories=2, materials=WARM, palette=None):
    """Columned porch with open arches, a capped entablature and a roof deck."""
    patch = arcade_colonnade(bays, span, story_height, depth, stories=stories,
                             materials=materials, palette=palette)
    front, length = depth // 2, bays * span
    for x in range(0, length + 1, span):
        for y in range(0, stories * story_height, story_height):
            patch.paint((x-1, y, front-1, x+1, y+story_height-1, front+1), materials.trim)
            for h in (y, y+2, y+story_height-3):
                patch.paint((x-2, h, front-2, x+2, h, front+2), materials.rib)
    for y in range(story_height, stories * story_height + 1, story_height):
        patch.paint((-2, y-1, -front-1, length+2, y, front+2), materials.rib)
    return patch


def bracket_balcony(width, depth, *, materials=WARM, palette=None):
    """Project a walkable balcony over corbels with an open balustrade."""
    if width < 7 or depth < 3:
        raise ValueError('Balconies need room for brackets and a walkable deck')
    patch = VoxelPatch(palette)
    patch.paint((0, 0, 0, width-1, 1, depth-1), materials.body)
    for x in range(1, width - 1, 5):
        for z in range(depth - 1):
            patch.paint((x, z-depth+1, z, x+1, -1, z), materials.rib)
    patch.paint((0, 2, depth-1, width-1, 2, depth-1), materials.wall)
    patch.paint((0, 3, depth-1, width-1, 3, depth-1), _slab(materials.slab, 'bottom'))
    return patch


def gothic_parapet(length, *, pitch=9, materials=WARM, palette=None):
    """A connected pierced crest with tapered pinnacles and copper finials."""
    if length < 7 or pitch < 7:
        raise ValueError('Gothic parapets need at least one bay of seven blocks')
    patch = VoxelPatch(palette)
    patch.paint((0, 0, 0, length-1, 1, 2), materials.rib)
    patch.paint((0, 2, 0, length-1, 6, 2), materials.trim,
                lambda x, y, z: (x % pitch <= 1) | (y == 6) | (y > 3 + abs(x % pitch - pitch/2)))
    for x in range(1, length - 1, pitch):
        patch.paint((x-1, 6, 0, x+1, 8, 2), materials.body)
        patch.paint((x, 9, 1, x, 11, 1), materials.trim)
        patch.put(x, 12, 1, 'waxed_cut_copper')
    return patch


def ceremonial_arch(span, rise, spring, depth, *, rings=5, ring_width=4, materials=WARM, palette=None):
    """A double-sided ceremonial arch with recessed blind bays and a ribbed barrel."""
    if depth < 9 or rings < 3:
        raise ValueError('A ceremonial arch needs a deep barrel and room for its facade layers')
    patch = arch_vault(span, rise, spring, depth, rings=rings, ring_width=ring_width,
                       materials=materials, palette=palette)
    for (_, sy, _), ids in patch.sections.items():
        if sy == 0:
            floor = ids[:, 0, :]
            floor[floor == 0] = UNSET
    radius = (span - 1) / 2
    reach = math.floor(radius) + rings * ring_width
    front, back = -(depth // 2), (depth - 1) // 2
    top = spring + rise + rings * ring_width + 5
    # The added tympanum starts beyond the visible inner rings, which preserves their reveal.
    patch.paint((-reach, spring, front+2, reach, top, back-2), materials.body,
                lambda x, y, z: ~_arch(x, y, radius+2*ring_width, spring, rise+2*ring_width))
    for z, sign in ((front-1, -1), (back+1, 1)):
        lo, hi = sorted((z, z + 2*sign))
        inside = z - 3*sign
        patch.paint((-reach, spring+5, min(lo, inside), reach, top, max(hi, inside)), materials.rib,
                    lambda x, y, z: (~_arch(x, y, radius+3*ring_width, spring, rise+3*ring_width))
                    & (((x+reach) % 13 < 3) | (y % 25 < 3) |
                       (y % 25 > 18 + abs((x+reach) % 13 - 6))))
        patch.paint((-reach, top-1, min(lo, inside), reach, top+1, max(hi, inside)), materials.trim)
        crest = gothic_parapet(2*reach+1, pitch=11, materials=materials, palette=patch.palette)
        for part in crest:
            patch.write((part.cx*16-reach, part.sy*16+top+1, part.cz*16+lo), part.ids)
    for z in range(front+3, back-2):
        rib = (z-front) % 11 < 2
        for x in range(-math.floor(radius), math.floor(radius)+1):
            y = _arch_height(x, radius, spring, rise) + 1
            if rib:
                patch.put(x, y, z, materials.trim)
            elif (x + math.floor(radius)) % 11 < 2 or (z-front) % 11 in (3, 10):
                patch.put(x, y, z, materials.rib)
            elif 2 < (x + math.floor(radius)) % 11 < 9 and (z-front) % 11 in (6, 7):
                patch.put(x, y, z, 'polished_andesite')
    return patch


def royal_dome(radius, height, *, columns=12, dome_rise=None, materials=WARM, palette=None):
    """Warm stone colonnade carrying a royal blue dome with gold and copper ribs."""
    patch = rotunda_dome(radius, height, columns=columns, dome_rise=dome_rise,
                         materials=materials, palette=palette)
    rose, blue, light, gold, copper = map(patch.palette.id, BLUE_GOLD)
    trim, masonry, ribs = map(patch.palette.id, (materials.trim, materials.body, materials.rib))
    for part in patch:
        x, y, z = np.ogrid[part.cx*16:part.cx*16+16, part.sy*16:part.sy*16+16, part.cz*16:part.cz*16+16]
        roof = y > height
        body = roof & (part.ids == masonry)
        rib = roof & (part.ids == ribs)
        part.ids[body] = np.broadcast_to(np.where((y-height) % 7 == 1, light,
                                                 np.where((x//3 + z//3) % 3 == 0, rose, blue)), part.ids.shape)[body]
        part.ids[rib] = np.broadcast_to(np.where((y-height) % 5 == 0, copper, gold), part.ids.shape)[rib]
        part.ids[roof & (part.ids == trim)] = gold
    return patch


def court_complex(width, depth, height, *, wing=12, layout='u', materials=WARM, palette=None):
    """Two or three linked wings of different heights around a connected court."""
    if min(width, depth) < 3 * wing or wing < 7 or height < 17 or layout not in ('l', 'u'):
        raise ValueError('Court requires usable wings, height and L or U plan')
    patch = VoxelPatch(palette)
    patch.paint((0, 0, 0, width-1, 1, depth-1), materials.rib)
    wings = [(0, 0, width-1, wing-1, height), (0, wing, wing-1, depth-1, height-4)]
    if layout == 'u':
        wings.append((width-wing, wing, width-1, depth-1, height-7))
    for x0, z0, x1, z1, top in wings:
        box = (x0, 2, z0, x1, top, z1)
        patch.paint(box, materials.body, lambda x, y, z: (x <= x0+1) | (x >= x1-1)
                    | (z <= z0+1) | (z >= z1-1) | (y % 9 == 0) | (y >= top-1))
        patch.paint(box, _AIR, lambda x, y, z: (y < top-2) & (y % 9 >= 3) & (y % 9 <= 7)
                    & ((((x == x0) | (x == x1)) & ((z-z0) % 8 >= 3) & ((z-z0) % 8 <= 5))
                    | (((z == z0) | (z == z1)) & ((x-x0) % 8 >= 3) & ((x-x0) % 8 <= 5))))
        for y in range(9, top, 9):
            patch.paint((x0, y, z0, x1, y, z1), materials.rib,
                        lambda x, _, z: (x == x0) | (x == x1) | (z == z0) | (z == z1))
        patch.paint((x0, top+1, z0, x1, top+3, z1), materials.trim,
                    lambda x, y, z: ((x == x0) | (x == x1) | (z == z0) | (z == z1))
                    & ((y == top+1) | ((x+z) % 6 < 2)))
    return patch


def water_court(radius_x, radius_z, rim_height=2, fountain_height=4, *, materials=WHITE, palette=None):
    """A lined elliptical pool with a raised coping and contained fountain."""
    if min(radius_x, radius_z) < 3 or rim_height < 2 or fountain_height < rim_height:
        raise ValueError('Pool radii, coping and fountain height are too small')
    patch = VoxelPatch(palette)
    for x in range(-radius_x, radius_x + 1):
        for z in range(-radius_z, radius_z + 1):
            if (x / radius_x) ** 2 + (z / radius_z) ** 2 > 1:
                continue
            inside = (x / (radius_x - 1)) ** 2 + (z / (radius_z - 1)) ** 2 <= 1
            patch.put(x, 0, z, materials.body)
            patch.support(x, 0, z)
            if inside:
                patch.paint((x, 1, z, x, rim_height - 1, z), 'water')
            else:
                patch.paint((x, 1, z, x, rim_height, z), materials.rib)
    patch.paint((0, 1, 0, 0, fountain_height - 1, 0), materials.trim)
    patch.put(0, fountain_height, 0, 'water')
    return patch


def garden_pergola(width, depth, height, *, materials=WARM, palette=None):
    """Pairs of columns support an open timber trellis over a garden walk."""
    if min(width, depth) < 5 or height < 4:
        raise ValueError('Pergola needs a walkable central aisle')
    patch = VoxelPatch(palette)
    for x in (0, width - 1):
        for z in sorted({0, depth - 1, *range(0, depth, 5)}):
            patch.paint((x, 0, z, x, height - 1, z), materials.trim)
            patch.support(x, 0, z)
        patch.paint((x, height - 1, 0, x, height - 1, depth - 1), 'stripped_oak_log[axis=z]')
    for z in sorted({0, depth - 1, *range(0, depth, 2)}):
        patch.paint((0, height, z, width - 1, height, z), 'stripped_oak_log[axis=x]')
    center = width // 2
    spans = [((x, 0, z), (x, height - 2, z)) for x in range(1, width - 1) for z in range(depth)]
    patch.features.append(dict(kind='arch', cells=[(center, 0, 0)], clearance_spans=spans))
    return patch


def arcade_hall(width, depth, stories=1, roof='gable', *, materials=WARM, palette=None):
    """An open two-sided market arcade, upper galleries and pitched roof."""
    if width < 9 or depth < 7 or not 1 <= stories <= 6 or roof not in ('gable', 'hip'):
        raise ValueError('Hall needs a full arcade bay and a gable or hip roof')
    patch = VoxelPatch(palette)
    floor_height = 9
    bays = max(1, (width - 1) // 8)
    ends = np.rint(np.linspace(0, width - 1, bays + 1)).astype(int).tolist()
    for y in range(0, stories * floor_height + 1, floor_height):
        patch.paint((0, y, 0, width - 1, y, depth - 1), materials.body)
    for left, right in zip(ends, ends[1:]):
        center = (left + right) / 2
        for z in (0, depth - 2):
            for story in range(stories):
                y0 = story * floor_height
                patch.paint(
                    (left, y0 + 1, z, right, y0 + 8, z + 1),
                    materials.rib,
                    lambda x, y, _: ~_arch(x - center, y - y0, (right - left) * 0.38, 4, 3, False),
                )
                point = (round(center), y0 + 1, z)
                patch.features.append(
                    dict(
                        kind='arch',
                        cells=[point],
                        clearance_spans=[
                            ((x, y0 + 1, zz), (x, y0 + 4, zz))
                            for zz in (z, z + 1)
                            for x in range(left + 1, right)
                            if abs(x - center) <= (right - left) * 0.38
                        ],
                    )
                )
            for x in (left, right):
                patch.support(x, 0, z)
    roof_patch = pitched_roof(width, depth, hipped=roof == 'hip', materials=materials, palette=patch.palette)
    for part in roof_patch:
        patch.write(
            (16 * part.cx, stories * floor_height + 16 * part.sy, 16 * part.cz), part.ids, 'overwrite'
        )
    return patch
