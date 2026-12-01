"""Cull voxel interiors and merge coplanar material runs into Wavefront quads."""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .anvil import GeometryReader
from .audit import _Source
from .renderer import native


def _runs(planes, face, origin, axis, sign, materials):
    """Accumulate horizontal material spans instead of individual vertices."""
    u, v = (axis + 1) % 3, (axis + 2) % 3
    slices = face.transpose(axis, v, u)
    for level in np.flatnonzero(slices.any(axis=(1, 2))):
        mask = slices[level]
        plane = planes[axis, sign, origin[axis] + int(level) + (sign > 0)]
        for j in np.flatnonzero(mask.any(axis=1)):
            row = mask[j]
            edges = np.flatnonzero(np.diff(row, prepend=-1, append=-1))
            for left, right in zip(edges, edges[1:]):
                if row[left]:
                    plane[int(j) + origin[v]].append(
                        (int(left) + origin[u], int(right) + origin[u], materials[row[left] - 1])
                    )


def _rectangles(rows):
    """Greedily extend each remaining span over matching spans in later rows."""
    for row, spans in rows.items():
        merged = []
        for a, b, material in sorted(spans):
            if merged and merged[-1][1:] == (a, material):
                merged[-1] = (merged[-1][0], b, material)
            else:
                merged.append((a, b, material))
        rows[row] = merged
    for first in sorted(rows):
        while rows[first]:
            left, right, material = rows[first].pop()
            end = first + 1
            while end in rows:
                match = next(
                    (
                        i
                        for i, (a, b, m) in enumerate(rows[end])
                        if a <= left and b >= right and m == material
                    ),
                    None,
                )
                if match is None:
                    break
                a, b, _ = rows[end].pop(match)
                if a < left:
                    rows[end].append((a, left, material))
                if b > right:
                    rows[end].append((right, b, material))
                end += 1
            yield left, right, first, end, material


def _planes(world, bounds):
    source = _Source(GeometryReader(str(world)))
    planes = defaultdict(lambda: defaultdict(list))
    lo, hi = np.asarray(bounds[:3]), np.asarray(bounds[3:])
    for origin, ids, palette in source.sections(bounds):
        inside = np.ones((16, 16, 16), bool)
        for axis, coords in enumerate(np.ogrid[:16, :16, :16]):
            inside &= (coords + origin[axis] >= lo[axis]) & (coords + origin[axis] <= hi[axis])
        solid = (
            np.asarray(
                [s not in ('minecraft:air', 'minecraft:cave_air', 'minecraft:void_air') for s in palette]
            )[ids]
            & inside
        )
        if not solid.any():
            continue
        for axis in range(3):
            for sign in (-1, 1):
                neighbor = np.roll(solid, -sign, axis=axis)
                edge = [slice(None)] * 3
                edge[axis] = 0 if sign < 0 else -1
                neighbor[tuple(edge)] = False
                offset = list(origin)
                offset[axis] += 16 * sign
                outside = origin[axis] + (-1 if sign < 0 else 16)
                if lo[axis] <= outside <= hi[axis]:
                    chunk = source._chunk(offset[0], offset[2])
                    section = chunk[1].get(offset[1] >> 4) if chunk else None
                    if section:
                        arr, names = section
                        opposite = list(edge)
                        opposite[axis] = -1 if sign < 0 else 0
                        surface = arr.transpose(2, 0, 1)[tuple(opposite)]
                        neighbor[tuple(edge)] = np.asarray(
                            [
                                s not in ('minecraft:air', 'minecraft:cave_air', 'minecraft:void_air')
                                for s in names
                            ]
                        )[surface]
                mask = np.where(solid & ~neighbor, ids.astype(np.int32) + 1, 0)
                _runs(planes, mask, origin, axis, sign, palette)
    return planes


def export(world, bounds, directory, name):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / (name + '.mesh')
    if destination.exists():
        raise FileExistsError(destination)
    planes = _planes(world, bounds)
    materials = {}
    quads = 0
    with TemporaryDirectory(dir=directory, prefix='.mesh-') as parent:
        stage = Path(parent) / 'mesh'
        stage.mkdir()
        obj, mtl = name + '.obj', name + '.mtl'
        with (stage / obj).open('w', encoding='utf-8') as output:
            output.write(f'mtllib {mtl}\n')
            active = None
            for (axis, sign, coordinate), rows in sorted(planes.items()):
                u, v = (axis + 1) % 3, (axis + 2) % 3
                for a, b, c, d, state in _rectangles(rows):
                    material = materials.setdefault(state, 'm' + str(len(materials)))
                    if active != material:
                        output.write(f'usemtl {material}\n')
                        active = material
                    corners = ((a, c), (b, c), (b, d), (a, d))
                    for x, y in corners if sign > 0 else reversed(corners):
                        point = [0] * 3
                        point[axis], point[u], point[v] = coordinate, x, y
                        output.write('v %d %d %d\n' % tuple(point))
                    output.write('f ' + ' '.join(str(4 * quads + i) for i in (1, 2, 3, 4)) + '\n')
                    quads += 1
        with (stage / mtl).open('w', encoding='utf-8') as output:
            for state, key in materials.items():
                color = native.flat_color(state.split(':')[-1].split('[')[0])
                output.write(
                    f'# {state}\nnewmtl {key}\nKd ' + ' '.join(f'{v / 255:.5f}' for v in color) + '\n\n'
                )
        stage.rename(destination)
    return dict(
        obj=str(destination / obj),
        mtl=str(destination / mtl),
        quads=quads,
        materials=len(materials),
        bounds=list(bounds),
    )
