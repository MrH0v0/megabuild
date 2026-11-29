import socket, sys, time
sys.path.insert(0, 'mcp_minecraft')
import mc

port = int(mc.read_props()['rcon.port'])
pwd = mc.read_props()['rcon.password']
for i in range(120):
    s = socket.socket(); s.settimeout(1)
    if s.connect_ex(('127.0.0.1', port)) == 0:
        break
    time.sleep(15)
else:
    print('rcon never opened'); raise SystemExit(1)

c = mc.Rcon('127.0.0.1', port, pwd, timeout=600)
print(c.command('reload'))
print(c.command('datapack list')[:200])
for i in range(1, 17):
    print(i, c.command(f'function v6:p{i:02d}')[:80], flush=True)
print(c.command('save-all flush'))
c.close()
print('MASSING RUN COMPLETE')
