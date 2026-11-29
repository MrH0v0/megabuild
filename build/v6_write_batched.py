"""Batched writer: load a 768x768 block batch, write it, save, unload, next.

The per-tile writer spent most of its wall time on forceload/save/settle for tiles that
held a few dozen commands. This groups commands into 2,304-chunk batches instead.

Run:  python build/v6_write_batched.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcp_minecraft'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mc
from v6_massing import CX, CZ, geometry, split

SPAN = 384
BATCH_CMDS = 2000


def chunk_tickets(conn, x0, z0, x1, z1):
    """forceload in <=256-chunk steps."""
    cx0, cz0, cx1, cz1 = x0 // 16, z0 // 16, x1 // 16, z1 // 16
    step = 16
    for cx in range(cx0, cx1 + 1, step):
        for cz in range(cz0, cz1 + 1, step):
            conn.command(f'forceload add {cx * 16} {cz * 16} {min(cx + step - 1, cx1) * 16} '
                         f'{min(cz + step - 1, cz1) * 16}')


def main():
    props = mc.read_props()
    conn = mc.Rcon('127.0.0.1', int(props.get('rcon.port', 25576)), props['rcon.password'], timeout=120)
    conn.command('forceload remove all')
    cmds = []
    for box in geometry():
        for b in split(box):
            cmds.append(b)
    groups = {}
    for c in cmds:
        key = (((c[0] + c[3]) // 2) // SPAN, ((c[2] + c[5]) // 2) // SPAN)
        groups.setdefault(key, []).append(c)
    total = len(cmds)
    done = 0
    print(f'{total} fills in {len(groups)} batches of {SPAN}x{SPAN}', flush=True)
    for i, key in enumerate(sorted(groups), 1):
        x0, z0 = key[0] * SPAN, key[1] * SPAN
        chunk_tickets(conn, x0, z0, x0 + SPAN - 1, z0 + SPAN - 1)
        part = groups[key]
        for j in range(0, len(part), BATCH_CMDS):
            piece = part[j:j + BATCH_CMDS]
            cmd = ' ; '.join(f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]} strict'
                             for c in piece)
            # run_commands path: send as separate commands over one connection
            for c in piece:
                conn.command(f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]} strict')
            done += len(piece)
        try:
            conn.command('save-all')
        except Exception as exc:
            print('  save deferred:', exc, flush=True)
        print(f'  batch {i}/{len(groups)} ({x0},{z0}) {done}/{total}', flush=True)
        if i != len(groups):
            time.sleep(15)
    conn = mc.Rcon('127.0.0.1', int(mc.read_props().get('rcon.port', 25576)),
                   mc.read_props()['rcon.password'], timeout=300)
    conn.command('save-all flush')
    conn.close()
    print(f'done {done}/{total}', flush=True)


if __name__ == '__main__':
    main()
