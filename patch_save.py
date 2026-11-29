p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("        mc.cmd('save-all flush')", "        try:\n            mc.cmd('save-all')\n        except Exception as exc:\n            print('  save deferred:', exc, flush=True)")
s=s.replace("""    print('massing written')""","""    p = mc.read_props()
    conn = mc.Rcon('127.0.0.1', int(p.get('rcon.port', 25575)), p['rcon.password'], timeout=300)
    try:
        conn.command('save-all flush')
    finally:
        conn.close()
    print('massing written')""")
open(p,'w',encoding='utf-8').write(s)
print('per-tile save is async; final flush uses a 300 s timeout')
