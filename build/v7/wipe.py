"""Stop the server and delete the V7 build regions so a redesign starts from clean air.

  python build/v7/wipe.py [--dry]
"""
import glob
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(ROOT, 'mcserver', 'lab', 'server')
os.environ.setdefault('MC_SERVER_DIR', SERVER)
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))

import mc  # noqa: E402

REGION = os.path.join(SERVER, 'world', 'dimensions', 'minecraft', 'overworld', 'region')
RX = (-5, 4)
RZ = (-16, -9)


def main():
    dry = '--dry' in sys.argv
    try:
        c = mc.rcon()
        c.command('save-all flush')
        c.command('stop')
        c.close()
        print('stop sent')
    except Exception as exc:
        print('server not reachable:', exc)
    for _ in range(40):
        time.sleep(1)
        if not mc.is_running():
            break
    time.sleep(2)
    killed = 0
    freed = 0
    for p in sorted(glob.glob(os.path.join(REGION, 'r.*.mca'))):
        m = re.match(r'r\.(-?\d+)\.(-?\d+)\.mca$', os.path.basename(p))
        if not m:
            continue
        x, z = int(m.group(1)), int(m.group(2))
        if RX[0] <= x <= RX[1] and RZ[0] <= z <= RZ[1]:
            freed += os.path.getsize(p)
            killed += 1
            if not dry:
                os.remove(p)
    print(f'{"would delete" if dry else "deleted"} {killed} region files, {freed/1e6:.0f} MB')


if __name__ == '__main__':
    main()
