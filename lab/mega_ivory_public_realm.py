"""Gardens, water courts and district thresholds for the tapered citadel."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np

from megabuild.geometry import VoxelPatch


class Ground(IntEnum):
    GARDEN = 1
    WATER = 2
    PROMENADE = 3
    PLAZA = 4


@dataclass(frozen=True, slots=True)
class Place:
    radius: float
    bearing: float
    frontage: float
    depth: float
    pool: bool = False


# The four districts use different sequences of public space. The long
# western gardens serve housing; the southern basins link the market and gate;
# the eastern courts are spread between the loggias and rotundas.
PLACES = (
    Place(478, .34, 108, 27, True), Place(428, .70, 103, 22),
    Place(369, 1.01, 112, 23, True), Place(312, .29, 90, 24),
    Place(479, 1.31, 112, 27, True), Place(422, 1.96, 100, 23),
    Place(367, 2.32, 125, 22), Place(311, 2.83, 108, 26, True),
    Place(478, 2.83, 104, 27), Place(425, 3.52, 112, 24, True),
    Place(369, 4.10, 108, 25), Place(312, 4.49, 108, 25, True),
    Place(480, 4.66, 102, 28), Place(425, 5.15, 112, 24),
    Place(370, 5.85, 91, 25, True), Place(312, 6.04, 92, 24),
    Place(474, 6.03, 94, 27), Place(247, 3.65, 91, 19),
)


@dataclass(slots=True)
class Realm:
    eligible: np.ndarray
    landscape_boundary: np.ndarray
    reserved: np.ndarray
    surfaces: np.ndarray
    pool_rims: np.ndarray
    pools: list[tuple[int, int]]
    shelters: list[tuple[int, int]]


def _find_landing(ground, park, distance, *, half_width, half_depth):
    """Find an uninterrupted patch of one terrace grade near the park center."""
    dx, dz = np.ogrid[-half_width:half_width+1, -half_depth:half_depth+1]
    shape = (dx / half_width) ** 2 + (dz / half_depth) ** 2 <= 1
    nearby = np.argwhere(park & (distance < 55))
    if not nearby.size:
        return None
    centers = nearby[distance[tuple(nearby.T)].argsort()[:512]]
    for u, v in centers:
        if not (half_width <= u < ground.shape[0] - half_width
                and half_depth <= v < ground.shape[1] - half_depth):
            continue
        window = np.s_[u-half_width:u+half_width+1, v-half_depth:v+half_depth+1]
        if np.all(park[window][shape] & (ground[window][shape] == ground[u, v])):
            return (int(u), int(v)), window, shape
    return None


def reserve_public_realm(land, radials, widths, places=PLACES):
    grid = land.grid
    radius = grid.radius
    eligible = (radius >= 226) & (radius <= 508) & ~land.locked
    landscape_boundary = (radius >= 226) & (land.height >= 0) & ~land.locked
    plots = eligible & ~grid.pavement
    surfaces = np.zeros(radius.shape, np.uint8)
    reserved = np.zeros(radius.shape, bool)
    pool_rims = np.zeros(radius.shape, bool)
    pools, shelters = [], []

    # The principal cross-district streets get strolling space at their
    # margins. These widen at the junctions and sit on the terrace bank.
    for bearing, width in zip(radials[::2], widths[::2], strict=True):
        angle = grid.bearing - bearing
        cross = radius * np.sin(angle)
        verge = abs(cross) - width / 2
        width_at_grade = 8 + 5 * (1 + np.cos((radius - 246) / 29))
        district_edge = plots & (np.cos(angle) > 0) & (verge > 0) & (verge < width_at_grade)
        reserved |= district_edge
        surfaces[district_edge] = Ground.GARDEN
        surfaces[district_edge & ((verge < 4) | (abs(verge - width_at_grade + 3) < 1.5))] = Ground.PROMENADE

    for number, spec in enumerate(places):
        angle = (grid.bearing - spec.bearing + np.pi) % (2 * np.pi) - np.pi
        along = spec.radius * angle
        across = radius - spec.radius
        bend = 4 * np.cos(along / spec.frontage * np.pi) + (number % 3 - 1) * along / spec.frontage * 5
        distance = np.hypot(along / spec.frontage, (across - bend) / spec.depth)
        park = plots & (distance <= 1) & (surfaces != Ground.WATER) & ~pool_rims
        reserved |= plots & (distance <= 1.13)
        surfaces[park] = Ground.GARDEN
        # Give the pool gardens a complete walk, and give the quieter
        # neighborhood gardens a single curved path with broad planted edges.
        walk = bend if spec.pool else bend + 6*np.sin(along / spec.frontage * np.pi)
        path = park & ((abs(across - walk) < 2.6) | (spec.pool & (.86 < distance) & (distance < .94)))
        surfaces[path] = Ground.PROMENADE

        # Every park has one terrace landing. The larger parks get a sealed
        # pool with a continuous stone curb at a single, verified grade.
        node = np.hypot(along, across)
        sizes = ((17, 12), (13, 10), (11, 9)) if spec.pool else ((8, 8),)
        found = None
        for width, depth in sizes:
            found = _find_landing(land.height, park, node, half_width=width, half_depth=depth)
            if found is not None:
                break
        if found is None:
            continue
        center, window, landing = found
        surfaces[window][landing] = Ground.PLAZA
        if not spec.pool:
            shelters.append(center)
            continue
        dx, dz = np.ogrid[-width:width+1, -depth:depth+1]
        bowl = np.hypot(dx / (width - 3), dz / (depth - 3))
        pool_rims[window] |= landing & (bowl > 1)
        surfaces[window][bowl <= 1] = Ground.WATER
        u, v = center
        surfaces[u-1:u+2, v-1:v+2] = Ground.PLAZA
        pools.append(center)

    # Existing nodes and through streets are civic space too.
    surfaces[eligible & grid.plaza] = Ground.PLAZA
    surfaces[eligible & grid.pavement & ~grid.plaza] = Ground.PROMENADE
    return Realm(eligible, landscape_boundary, reserved, surfaces, pool_rims, pools, shelters)


def ground_report(realm, roofs, planted_courts):
    """Count each developed column once, by its actual site-plan use."""
    zones = np.where(realm.eligible, realm.surfaces, 0).copy()
    zones[realm.eligible & planted_courts & (zones == 0)] = Ground.GARDEN
    roof = len(Ground) + 1
    zones[realm.eligible & roofs] = roof
    area = int(realm.eligible.sum())
    breakdown = {kind.name.lower(): int(np.count_nonzero(zones == kind)) for kind in Ground}
    breakdown['roof'] = int(np.count_nonzero(zones == roof))
    developed = sum(breakdown.values())
    full_area = int(np.count_nonzero(realm.landscape_boundary | realm.eligible))
    return {
        'eligible_urban_columns': area,
        'programmed_columns': developed,
        'landscape_columns': full_area,
        'functional_coverage': developed / full_area,
        'programmed_share_inside_city': developed / area,
        'roof_share': breakdown['roof'] / area,
        'open_program_share': (developed - breakdown['roof']) / area,
        'columns_by_use': breakdown,
    }


def landscape_patch(land, realm):
    """Build the public landscapes at grade without changing the roadbed."""
    from lab import mega_ivory_urban as urban
    from megabuild.grammar import foliage_cluster

    patch = VoxelPatch()
    rng = np.random.default_rng(96871)
    ox, oz = land.origin
    paintable = (realm.surfaces > 0) & ~land.grid.pavement
    for u, v in np.argwhere(paintable):
        x, y, z = int(u + ox), int(land.height[u, v]), int(v + oz)
        surface = realm.surfaces[u, v]
        if surface == Ground.WATER:
            patch.put(x, y - 1, z, 'prismarine_bricks')
            block = 'water[level=0]'
        elif realm.pool_rims[u, v]:
            block = 'polished_diorite'
        elif surface == Ground.PLAZA:
            block = 'chiseled_sandstone' if (x - z) % 9 <= 1 else 'smooth_sandstone'
        elif surface == Ground.PROMENADE:
            block = 'polished_diorite' if (x + z) % 13 <= 1 else 'smooth_sandstone'
        else:
            stripe = (x * 2 + z) % 19
            block = 'moss_block' if stripe > 5 else 'grass_block'
        patch.put(x, y, z, block)
    for u, v in realm.pools:
        x, y, z = int(ox + u), int(land.height[u, v]), int(oz + v)
        patch.paint((x-1, y, z-1, x+1, y, z+1), 'prismarine_bricks')
        patch.paint((x, y+1, z, x, y+3, z), 'chiseled_quartz_block')
        patch.put(x, y+4, z, 'sea_lantern')
    for u, v in realm.shelters:
        x, y, z = int(ox + u), int(land.height[u, v]), int(oz + v)
        for dx in (-4, 4):
            for dz in (-3, 3):
                patch.paint((x+dx, y+1, z+dz, x+dx, y+6, z+dz), 'quartz_pillar[axis=y]')
            patch.paint((x+dx, y+6, z-3, x+dx, y+6, z+3), 'smooth_sandstone')
        for dz in (-3, 0, 3):
            patch.paint((x-4, y+6, z+dz, x+4, y+6, z+dz), 'smooth_sandstone')
        for dx in (-4, 0, 4):
            patch.paint((x+dx, y+7, z-3, x+dx, y+7, z+3), 'azalea_leaves[persistent=true]')
    greens = paintable & (realm.surfaces == Ground.GARDEN)
    for u in range(10, greens.shape[0] - 10, 11):
        for v in range(10, greens.shape[1] - 10, 10):
            a, b = u + int(rng.integers(-3, 4)), v + int(rng.integers(-3, 4))
            if not greens[a-2:a+3, b-2:b+3].all():
                continue
            y = int(land.height[a, b])
            if rng.random() < .67:
                height = int(rng.integers(5, 10))
                tree = foliage_cluster(int(rng.integers(50000)), 1, radius=0, height=height,
                                       species='cypress', palette=patch.palette)
                urban.place_tree(patch, tree, (int(a + ox), y + 1, int(b + oz)))
            else:
                for du, dv in ((-1, 0), (0, -1), (0, 0), (1, 1), (0, 2)):
                    patch.put(int(a + ox + du), int(land.height[a + du, b + dv]) + 1, int(b + oz + dv),
                              'flowering_azalea_leaves[persistent=true]')
    return patch
