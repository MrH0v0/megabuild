"""Run the dedicated server (from the client jar) on a world folder.

Usage: python server.py <server_dir> [commands_file] [--upgrade]
The server dir must contain the world folder named 'world'.
Commands from commands_file are fed to stdin after "Done", then 'stop'.
"""
import os, subprocess, sys, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcp_minecraft'))
import mc  # noqa: E402  (shared Java / version / classpath detection)


def run(server_dir, commands=(), upgrade=False, timeout=600):
    args = [mc.find_java(), '-Xmx4G']
    server_jar = os.environ.get('MC_SERVER_JAR')
    if server_jar:
        args.extend(['-jar', os.path.abspath(server_jar)])
    else:
        args.extend(['-cp', mc.classpath(), 'net.minecraft.server.Main'])
    args.append('--nogui')
    if upgrade:
        args.append('--forceUpgrade')
    p = subprocess.Popen(args, cwd=server_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
    done = threading.Event()
    log = []

    def reader():
        for line in p.stdout:
            log.append(line)
            sys.stdout.write(line)
            sys.stdout.flush()
            if 'Done (' in line:
                done.set()
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    try:
        deadline = time.monotonic() + timeout
        while not done.wait(0.25) and p.poll() is None:
            if time.monotonic() >= deadline:
                raise TimeoutError(f'Minecraft map server was not ready after {timeout} seconds')
        if p.poll() is None:
            for c in commands:
                if c.startswith('WAIT '):
                    time.sleep(float(c.split()[1]))
                    continue
                p.stdin.write(c + '\n')
                p.stdin.flush()
                time.sleep(0.05)
            time.sleep(3)
            p.stdin.write('save-all flush\n')
            p.stdin.flush()
            time.sleep(3)
            p.stdin.write('stop\n')
            p.stdin.flush()
        result = p.wait(timeout=300)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=15)
        t.join(timeout=5)
        p.stdin.close()
        p.stdout.close()
    if result or not done.is_set():
        raise RuntimeError(f'Minecraft map server exited with code {result} before successful completion\n'
                           + ''.join(log[-15:]))
    return ''.join(log)


if __name__ == '__main__':
    sd = sys.argv[1]
    cmds = []
    if len(sys.argv) > 2 and not sys.argv[2].startswith('--'):
        cmds = [l.strip() for l in open(sys.argv[2], encoding='utf-8') if l.strip() and not l.startswith('#')]
    run(sd, cmds, upgrade='--upgrade' in sys.argv)
