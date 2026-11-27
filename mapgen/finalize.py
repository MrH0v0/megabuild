"""Build the final map: generate -> server upgrades it, computes light, lets liquids settle -> maps/sky-gardens.zip.

Usage: python mapgen/finalize.py <work_dir> [--to-saves]   (--to-saves also copies it to .minecraft/saves
under a new name; an existing world is never overwritten)
"""
import argparse, json, os, shutil, sys, subprocess, tempfile
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mcp_minecraft'))
import nbt  # noqa: E402
import server  # noqa: E402
from world import package_world

HERE = os.path.dirname(os.path.abspath(__file__))
WORLD_NAME = 'Небесные Сады'
import mc  # noqa: E402
SAVES = mc.SAVES
ROOT = os.path.dirname(HERE)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('work_dir')
parser.add_argument('--output', default=os.path.join(ROOT, 'maps', 'sky-gardens.zip'))
parser.add_argument('--to-saves', action='store_true')
args = parser.parse_args()
os.makedirs(args.work_dir, exist_ok=True)
SP = tempfile.mkdtemp(prefix='sky-gardens-', dir=args.work_dir)
srv = os.path.join(SP, 'server')
os.makedirs(srv)
open(os.path.join(srv, 'eula.txt'), 'w').write('eula=true\n')
open(os.path.join(srv, 'server.properties'), 'w').write(r'''level-name=world
level-type=minecraft\:flat
generator-settings={"layers"\:[{"block"\:"minecraft\:air","height"\:1}],"biome"\:"minecraft\:the_void","features"\:false,"lakes"\:false,"structure_overrides"\:[]}
generate-structures=false
online-mode=false
server-ip=127.0.0.1
server-port=0
spawn-protection=0
gamemode=creative
difficulty=peaceful
spawn-monsters=false
spawn-npcs=false
spawn-animals=false
view-distance=10
simulation-distance=4
''')

# 1) let the server create an empty 26.3 world
print('== creating base world')
server.run(srv, [])

# 2) drop our chunks in
region = os.path.join(srv, 'world', 'dimensions', 'minecraft', 'overworld', 'region')
if os.path.exists(region):
    shutil.rmtree(region)
for sub in ('entities', 'poi'):
    p = os.path.join(srv, 'world', 'dimensions', 'minecraft', 'overworld', sub)
    if os.path.exists(p):
        shutil.rmtree(p)
print('== generating')
subprocess.check_call([sys.executable, os.path.join(HERE, 'build.py'), region, '--artifacts', SP])
with open(os.path.join(SP, 'meta.json'), encoding='utf-8') as f:
    meta = json.load(f)


def esc(s):
    return ''.join(c if ord(c) < 128 else f'\\u{ord(c):04x}' for c in s)


def text_display(x, y, z, text, color, scale=1.6, bold=True):
    return (f'summon minecraft:text_display {x} {y} {z} {{billboard:"center",shadow:1b,'
            f'background:0,text:{{text:"{esc(text)}",color:"{color}",bold:{"true" if bold else "false"}}},'
            f'transformation:{{left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f],'
            f'translation:[0f,0f,0f],scale:[{scale}f,{scale}f,{scale}f]}}}}')


sx, sy, sz = meta['spawn']
P = meta['P']
cmds = []
for rule, val in [('advance_time', 'false'), ('advance_weather', 'false'), ('spawn_mobs', 'false'),
                  ('spawn_monsters', 'false'), ('spawn_phantoms', 'false'), ('spawn_patrols', 'false'),
                  ('spawn_wandering_traders', 'false'), ('raids', 'false'), ('spread_vines', 'false'),
                  ('mob_griefing', 'false'), ('random_tick_speed', '0'), ('fire_spread_radius_around_player', '0'),
                  ('respawn_radius', '0'), ('show_advancement_messages', 'false')]:
    cmds.append(f'gamerule minecraft:{rule} {val}')
cmds += ['time set 1000', 'weather clear', f'setworldspawn {sx} {sy} {sz} 180 0']
# force-load everything so light gets computed and entities get saved
for x0 in (-160, 0):
    for z0 in (-160, 0):
        cmds.append(f'forceload add {x0} {z0} {x0 + 159} {z0 + 159}')
cmds.append('WAIT 45')   # light + liquids settle (waterfalls take ~15 s to fall)
cmds.append(text_display(0.5, P + 9.5, 7.5, 'Небесные Сады', 'gold', scale=3.2))
cmds.append(text_display(0.5, P + 7.7, 7.5, 'добро пожаловать', 'white', scale=1.3, bold=False))
for (x, y, z, (label, color)) in meta['labels']:
    cmds.append(text_display(x, y, z, label, color, scale=2.0))
cmds.append('WAIT 5')
cmds.append('forceload remove all')
open(os.path.join(SP, 'final_cmds.txt'), 'w', encoding='utf-8').write('\n'.join(cmds))

print('== upgrading + lighting + entities')
log = server.run(srv, cmds, upgrade=True)
open(os.path.join(SP, 'final_log.txt'), 'w', encoding='utf-8').write(log)

# 3) patch level.dat
lvl = os.path.join(srv, 'world', 'level.dat')
name, d = nbt.load_file(lvl)
D = d['Data']
D['LevelName'] = nbt.String(WORLD_NAME)
D['allowCommands'] = nbt.Byte(1)
D['GameType'] = nbt.Int(1)
nbt.save_file(lvl, d, name)
for f in ('level.dat_old', 'session.lock'):
    p = os.path.join(srv, 'world', f)
    if os.path.exists(p):
        os.remove(p)
pl = os.path.join(srv, 'world', 'players')
if os.path.exists(pl):
    shutil.rmtree(pl)

# 4) icon
try:
    im = Image.open(os.path.join(ROOT, 'docs', 'hero.png')).convert('RGB')
    w, h = im.size
    c = im.crop((int(w * 0.36), int(h * 0.18), int(w * 0.64), int(h * 0.62)))
    s = min(c.size)
    c = c.crop(((c.width - s) // 2, (c.height - s) // 2, (c.width - s) // 2 + s, (c.height - s) // 2 + s))
    c.resize((64, 64), Image.LANCZOS).save(os.path.join(srv, 'world', 'icon.png'))
except Exception as e:
    print('icon failed', e)

# 5) pack into maps/sky-gardens.zip
out = os.path.abspath(args.output)
package_world(os.path.join(srv, 'world'), out)
print('== packed', out, os.path.getsize(out) // 1024, 'KB')

if args.to_saves:
    dst = os.path.join(SAVES, WORLD_NAME)
    k = 2
    while os.path.exists(dst):
        dst = os.path.join(SAVES, f'{WORLD_NAME} ({k})')
        k += 1
    shutil.copytree(os.path.join(srv, 'world'), dst)
    print('== copied to', dst)
