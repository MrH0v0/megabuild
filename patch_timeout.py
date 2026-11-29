p='build/v6_write_batched.py'
s=open(p,encoding='utf-8').read()
s=s.replace("    conn = mc.rcon()", "    props = mc.read_props()\n    conn = mc.Rcon('127.0.0.1', int(props.get('rcon.port', 25576)), props['rcon.password'], timeout=120)")
open(p,'w',encoding='utf-8').write(s)
print('rcon timeout 120 s')
