"""Launch the lab server with a bigger heap than the MCP launcher uses.

The MCP launcher hardcodes `-Xmx4G`; this world has 131 chunk sections (Y -64..2031), so a
320x320 write tile plus light updates overruns 4 GB and the JVM dies silently.  This is a
tool-side limitation (recorded in docs/TOOL-ISSUES.md), not something to fix in MCB source.

  python build/v7/server.py start [--mem 12]
  python build/v7/server.py stop
  python build/v7/server.py status
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(ROOT, 'mcserver', 'lab', 'server')
os.environ.setdefault('MC_SERVER_DIR', SERVER)
os.environ.setdefault('MC_DIR', os.path.join(ROOT, 'mcserver', 'lab', 'minecraft'))
os.environ.setdefault('MC_VERSION', '26.3')
os.environ.setdefault('JAVA', os.path.join(ROOT, 'mcserver', 'lab', 'java25',
                                          'jdk-25.0.5.1+2-jre', 'bin', 'java.exe'))
sys.path.insert(0, os.path.join(ROOT, 'mcp_minecraft'))

import mc  # noqa: E402

LOG = os.path.join(HERE, 'server.log')


def big_classpath():
    """Classpath built by hand: the libraries live in the server dir, the game jar in the
    version dir.  mc.classpath() wants both under one MC_DIR, which this lab does not have."""
    libs = []
    for root, _dirs, files in os.walk(os.path.join(SERVER, 'libraries')):
        for f in files:
            if f.endswith('.jar'):
                libs.append(os.path.join(root, f))
    jar = os.path.join(ROOT, 'mcserver', 'lab', 'minecraft', 'versions', '26.3', '26.3.jar')
    if not os.path.exists(jar):
        raise SystemExit(f'game jar missing: {jar}')
    return os.pathsep.join(libs + [jar]), len(libs)


def start(mem=12):
    if mc.is_running():
        print('already running')
        return
    java = os.path.join(ROOT, 'mcserver', 'lab', 'java25', 'jdk-25.0.5.1+2-jre', 'bin',
                        'java.exe')
    cp, n = big_classpath()
    f = open(LOG, 'ab', buffering=0)
    f.write(f'\n==== start {time.strftime("%H:%M:%S")} -Xmx{mem}G ({n} libs) ====\n'.encode())
    kw = {}
    if os.name == 'nt':
        kw['creationflags'] = 0x08000000 | 0x00000200
    p = subprocess.Popen([java, '-Xms2G', f'-Xmx{mem}G', '-XX:+UseG1GC',
                          '-XX:MaxGCPauseMillis=200', '-cp', cp, 'net.minecraft.server.Main',
                          '--nogui'], cwd=SERVER, stdin=subprocess.DEVNULL, stdout=f,
                         stderr=f, **kw)
    t0 = time.time()
    while time.time() - t0 < 240:
        if p.poll() is not None:
            print('server exited early; see', LOG)
            return
        if mc.is_running():
            print(f'started in {time.time()-t0:.0f}s (pid {p.pid}, mem {mem}G, {n} libs)')
            return
        time.sleep(1)
    print('timeout waiting for RCON')


def stop(wait=120):
    try:
        c = mc.rcon()
        c.command('save-all flush')
        c.command('stop')
        c.close()
    except Exception as exc:
        print('not running:', exc)
        return
    t0 = time.time()
    while time.time() - t0 < wait:
        if not mc.is_running():
            print(f'stopped in {time.time()-t0:.0f}s')
            return
        time.sleep(1)
    print('still running')


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if what == 'start':
        mem = 12
        if '--mem' in sys.argv:
            mem = int(sys.argv[sys.argv.index('--mem') + 1])
        start(mem)
    elif what == 'stop':
        stop()
    else:
        print('running' if mc.is_running() else 'not running')
