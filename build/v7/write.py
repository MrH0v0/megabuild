"""Tiled writer for V7: force-load one tile at a time, write, save, release, next.

  python build/v7/write.py --bench 600      # throughput measurement only
  python build/v7/write.py                  # full write (resumable)
  python build/v7/write.py --verify 400     # sample-check the written world files
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
os.environ.setdefault('MC_SERVER_DIR', os.path.join(ROOT, 'mcserver', 'lab', 'server'))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))
sys.path.insert(0, HERE)

import mc  # noqa: E402
from city import build  # noqa: E402

MAX_FILL = 32768
PROGRESS = os.path.join(HERE, 'progress.json')
TILE = 160


def split_box(b):
    x0, y0, z0, x1, y1, z1, mat = b
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    if z0 > z1:
        z0, z1 = z1, z0
    out = []
    stack = [(x0, y0, z0, x1, y1, z1)]
    while stack:
        a, b_, c, d, e, f = stack.pop()
        vol = (d - a + 1) * (e - b_ + 1) * (f - c + 1)
        if vol <= MAX_FILL:
            out.append((a, b_, c, d, e, f, mat))
            continue
        dx, dy, dz = d - a + 1, e - b_ + 1, f - c + 1
        if dx >= dy and dx >= dz:
            m = a + dx // 2
            stack.append((a, b_, c, m - 1, e, f))
            stack.append((m, b_, c, d, e, f))
        elif dz >= dy:
            m = c + dz // 2
            stack.append((a, b_, c, d, e, m - 1))
            stack.append((a, b_, m, d, e, f))
        else:
            m = b_ + dy // 2
            stack.append((a, b_, c, d, m - 1, f))
            stack.append((a, m, c, d, e, f))
    return out


def commands(boxes):
    for b in boxes:
        for x0, y0, z0, x1, y1, z1, mat in split_box(b):
            if x0 == x1 and y0 == y1 and z0 == z1:
                yield (x0, z0, f'setblock {x0} {y0} {z0} minecraft:{mat}')
            else:
                yield (x0, z0, f'fill {x0} {y0} {z0} {x1} {y1} {z1} minecraft:{mat} strict')


def tile_commands(boxes, size=TILE):
    """Clip every box to each tile it touches, so a tile's forceload is always enough."""
    out = {}
    for b in boxes:
        x0, y0, z0, x1, y1, z1, mat = b
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        if z0 > z1:
            z0, z1 = z1, z0
        for tx in range(x0 // size, x1 // size + 1):
            ax0, ax1 = max(x0, tx * size), min(x1, tx * size + size - 1)
            for tz in range(z0 // size, z1 // size + 1):
                az0, az1 = max(z0, tz * size), min(z1, tz * size + size - 1)
                for c in split_box((ax0, y0, az0, ax1, y1, az1, mat)):
                    if c[0] == c[3] and c[1] == c[4] and c[2] == c[5]:
                        cmd = f'setblock {c[0]} {c[1]} {c[2]} minecraft:{mat}'
                    else:
                        cmd = (f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} '
                               f'minecraft:{mat} strict')
                    out.setdefault((tx, tz), []).append(cmd)
    return out


def tiles(cmds, size=TILE):
    groups = {}
    for x, z, c in cmds:
        groups.setdefault((x // size, z // size), []).append(c)
    return groups


def force(conn, action, x0, z0, x1, z1):
    cx0, cx1 = x0 >> 4, x1 >> 4
    cz0, cz1 = z0 >> 4, z1 >> 4
    for a in range(cx0, cx1 + 1, 16):
        for b in range(cz0, cz1 + 1, 16):
            conn.command(f'forceload {action} {a * 16} {b * 16} '
                         f'{min(a + 15, cx1) * 16 + 15} {min(b + 15, cz1) * 16 + 15}')


def open_conn(timeout=180):
    p = mc.read_props()
    return mc.Rcon('127.0.0.1', int(p.get('rcon.port', 25575)), p['rcon.password'],
                   timeout=timeout)


def bench(n=700, size=TILE):
    bx = build()
    groups = tile_commands(bx.items, size)
    key = max(groups, key=lambda k: len(groups[k]))
    print(f'{sum(len(v) for v in groups.values())} commands, densest tile {key} has '
          f'{len(groups[key])}')
    conn = open_conn()
    x0, z0 = key[0] * size, key[1] * size
    force(conn, 'add', x0, z0, x0 + size - 1, z0 + size - 1)
    time.sleep(4)
    part = groups[key][:n]
    t0 = time.time()
    ok = 0
    vol = 0
    for c in part:
        r = conn.command(c)
        if mc.block_write_ok(r):
            ok += 1
        elif ok < 3:
            print('  rejected:', r[:100], '|', c[:80], flush=True)
    dt = time.time() - t0
    print(f'{ok}/{len(part)} in {dt:.1f}s -> {len(part)/dt:.1f} cmd/s ; '
          f'whole job {sum(len(v) for v in groups.values())/(len(part)/dt)/60:.1f} min')
    t1 = time.time()
    conn.command('save-all flush')
    print(f'flush {time.time()-t1:.1f}s')
    force(conn, 'remove', x0, z0, x0 + size - 1, z0 + size - 1)
    conn.close()


def write(start=0, size=TILE, settle=3.0, parts=None):
    bx = build(parts) if parts else build()
    groups = tile_commands(bx.items, size)
    keys = sorted(groups)
    total = sum(len(v) for v in groups.values())
    prog = {'tiles': start, 'tile_total': len(keys), 'commands_ok': 0, 'commands_total': total}
    print(f'{total} commands / {len(keys)} tiles of {size} ({len(bx)} boxes)', flush=True)
    conn = open_conn()
    conn.command('forceload remove all')
    done = 0
    bad_total = 0
    t_start = time.time()
    for i, key in enumerate(keys):
        if i < start:
            done += len(groups[key])
            continue
        x0, z0 = key[0] * size, key[1] * size
        x1, z1 = x0 + size - 1, z0 + size - 1
        t0 = time.time()
        force(conn, 'add', x0, z0, x1, z1)
        bad = 0
        sent = 0
        for c in groups[key]:
            try:
                r = conn.command(c)
            except Exception as exc:
                print('  CMD FAIL', exc, c[:70], flush=True)
                conn = open_conn()
                force(conn, 'add', x0, z0, x1, z1)
                bad += 1
                continue
            sent += 1
            if sent % 300 == 0:
                time.sleep(0.06)          # let the server tick between bursts
            if not mc.block_write_ok(r):
                bad += 1
                if bad < 3:
                    print('  rejected:', r[:80], '|', c[:80], flush=True)
        done += len(groups[key])
        bad_total += bad
        conn.command('save-all')
        prog = {'tiles': i + 1, 'tile_total': len(keys), 'commands_ok': done,
                'commands_total': total, 'bad': bad_total, 'last_tile': key}
        json.dump(prog, open(PROGRESS, 'w'))
        print(f'  tile {i+1}/{len(keys)} ({x0},{z0}) {done}/{total} bad={bad} '
              f'{time.time()-t0:.1f}s', flush=True)
        force(conn, 'remove', x0, z0, x1, z1)
        if i != len(keys) - 1:
            time.sleep(settle)
    t1 = time.time()
    conn.command('save-all flush')
    print(f'done {done}/{total} bad={bad_total} in {(t1-t_start)/60:.1f} min', flush=True)
    conn.close()


def verify(n=400, seed=1):
    """Read back N random filled cells from the region files."""
    import random
    bx = build()
    rng = random.Random(seed)
    wr = mc.WorldReader()
    conn = open_conn()
    conn.command('save-all flush')
    conn.close()
    boxes = bx.items
    ok = miss = 0
    for _ in range(n):
        b = boxes[rng.randrange(len(boxes))]
        x = rng.randint(b[0], b[3])
        z = rng.randint(b[2], b[5])
        y = rng.choice([b[1], b[4], (b[1] + b[4]) // 2])
        try:
            got = wr.block(x, y, z)
        except Exception as exc:
            print('read fail', x, y, z, exc)
            miss += 1
            continue
        if got and got.endswith(':' + b[6]):
            ok += 1
        else:
            miss += 1
            if miss <= 12:
                print(f'  MISMATCH ({x},{y},{z}) want {b[6]} got {got}')
    print(f'verify {ok}/{n} ok, {miss} bad')


if __name__ == '__main__':
    a = sys.argv[1:]
    if '--bench' in a:
        bench(int(a[a.index('--bench') + 1]) if len(a) > a.index('--bench') + 1 else 600)
    elif '--verify' in a:
        verify()
    else:
        st = int(a[a.index('--start') + 1]) if '--start' in a else 0
        parts = None
        if '--parts' in a:
            parts = tuple(a[a.index('--parts') + 1].split(','))
        write(st, parts=parts)

