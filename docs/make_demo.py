"""Record docs/demo.gif: the MCP server builds a lighthouse step by step on a temporary server.

Every frame is a real MCP tool call (same JSON-RPC a client like Claude or Codex sends), followed by a
render of the world files.  Needs Minecraft installed (see README).  python docs/make_demo.py
"""
import base64, json, math, os, shutil, subprocess, sys, tempfile, time
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'mcp_minecraft'))
import isorender as R  # noqa: E402

SRV_DIR = os.path.join(tempfile.gettempdir(), 'mcp-demo-server')
CX, CZ = -58, -79                       # a small floating island of the bundled map
BOX = (CX - 15, 96, CZ - 15, CX + 15, 150, CZ + 15)
W, H = 860, 640


class Client:
    def __init__(self):
        env = dict(os.environ, MC_SERVER_DIR=SRV_DIR, PYTHONIOENCODING='utf-8')
        self.p = subprocess.Popen([sys.executable, os.path.join(ROOT, 'mcp_minecraft', 'mcp_server.py')],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.n = 0
        self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                'clientInfo': {'name': 'demo', 'version': '1'}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write((json.dumps({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params}) + '\n').encode())
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())['result']

    def tool(self, name, **args):
        r = self.rpc('tools/call', {'name': name, 'arguments': args})
        txt = ' '.join(c['text'] for c in r['content'] if c['type'] == 'text')
        print(f'{name}: {txt[:160]}')
        if r['isError']:
            raise RuntimeError(txt)
        return txt


def font(size, mono=False):
    cands = (['C:/Windows/Fonts/consolab.ttf', 'C:/Windows/Fonts/consola.ttf',
              '/System/Library/Fonts/Menlo.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf']
             if mono else
             ['C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf',
              '/System/Library/Fonts/Supplemental/Arial Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'])
    for f in cands:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


F_CHAT, F_MONO, F_SMALL = font(26), font(19, True), font(17)


def frame(world, prompt, call, step):
    ids, pal = R.load_box(world, *BOX)
    raw = R.render(ids, pal, a=12, sky=False)
    bg = R.sky_gradient((W, H))
    avail_h = H - 150
    s = min((W - 40) / raw.width, avail_h / raw.height)
    im = raw.resize((int(raw.width * s), int(raw.height * s)), Image.LANCZOS)
    bg.alpha_composite(im, ((W - im.width) // 2, 78 + (avail_h - im.height) // 2))
    d = ImageDraw.Draw(bg)
    # chat bubble (the user's request)
    d.rounded_rectangle((18, 16, W - 18, 66), radius=14, fill=(255, 255, 255, 235))
    d.text((34, 26), prompt, font=F_CHAT, fill=(30, 34, 48))
    # tool call bar
    d.rounded_rectangle((18, H - 62, W - 18, H - 16), radius=10, fill=(22, 26, 38, 240))
    d.text((34, H - 51), call, font=F_MONO, fill=(140, 230, 160))
    d.text((W - 120, H - 50), step, font=F_SMALL, fill=(150, 160, 185))
    return bg.convert('RGB')


def ring(y, r_in, r_out, block_fn):
    out = []
    ri = int(math.ceil(r_out))
    for dx in range(-ri, ri + 1):
        for dz in range(-ri, ri + 1):
            d = math.hypot(dx, dz)
            if r_in <= d <= r_out:
                b = block_fn(dx, y, dz)
                if b:
                    out.append([CX + dx, y, CZ + dz, b])
    return out


def main():
    if os.path.exists(SRV_DIR):
        shutil.rmtree(SRV_DIR)
    c = Client()
    c.tool('server_start')
    world = os.path.join(SRV_DIR, 'world')
    flush = lambda: (c.tool('run_command', command='save-all flush'), time.sleep(0.8))
    flush()
    ids, pal = R.load_box(world, CX, 90, CZ, CX, 140, CZ)
    col = ids[0, :, 0]
    g = max(i for i in range(len(col)) if col[i] and 'grass_block' in pal[col[i]]) + 90  # ground y
    print('ground', g)
    frames = []
    P = 'build a lighthouse on that little island'
    frames.append((frame(world, P, '> player_info()  # looking at the island', ''), 1400))

    def step(blocks, call, label, hold=900):
        c.tool('place_blocks', blocks=blocks)
        flush()
        frames.append((frame(world, P, call, label), hold))

    stripe = lambda dx, y, dz: 'red_concrete' if ((y - g - 1) // 3) % 2 else 'white_concrete'
    door = lambda dx, y, dz: None if (dx == 0 and dz > 0 and y <= g + 2) else stripe(dx, y, dz)
    # 1. base: clear plants, stone disk
    base = []
    for dx in range(-5, 6):
        for dz in range(-5, 6):
            d = math.hypot(dx, dz)
            if d <= 4.6:
                base.append([CX + dx, g, CZ + dz, 'stone_bricks' if d > 3.6 else 'polished_andesite'])
                base += [[CX + dx, g + 1, CZ + dz, 'air'], [CX + dx, g + 2, CZ + dz, 'air']]
    step(base, f'> place_blocks({len(base)} blocks)   # stone foundation', '1 / 7')
    t1 = sum((ring(y, 1.6, 2.9, door) for y in range(g + 1, g + 7)), [])
    step(t1, f'> place_blocks({len(t1)} blocks)   # tower, red & white', '2 / 7')
    t2 = sum((ring(y, 1.6, 2.9, stripe) for y in range(g + 7, g + 15)), [])
    step(t2, f'> place_blocks({len(t2)} blocks)   # tower keeps rising', '3 / 7')
    gal = ring(g + 15, 0, 3.9, lambda *a: 'smooth_stone') + ring(g + 16, 3.0, 3.9, lambda *a: 'smooth_stone_slab[type=bottom]')
    step(gal, f'> place_blocks({len(gal)} blocks)   # balcony', '4 / 7')
    lamp = (ring(g + 16, 1.5, 2.5, lambda *a: 'glass') + ring(g + 17, 1.5, 2.5, lambda *a: 'glass')
            + ring(g + 16, 0, 1.2, lambda *a: 'sea_lantern') + ring(g + 17, 0, 1.2, lambda *a: 'sea_lantern'))
    step(lamp, f'> place_blocks({len(lamp)} blocks)   # lamp room', '5 / 7')
    roof = (ring(g + 18, 0, 3.0, lambda *a: 'red_concrete') + ring(g + 19, 0, 2.0, lambda *a: 'red_concrete')
            + ring(g + 20, 0, 1.0, lambda *a: 'red_concrete') + [[CX, g + 21, CZ, 'lightning_rod']])
    step(roof, f'> place_blocks({len(roof)} blocks)   # roof', '6 / 7')
    posts = []
    for dx, dz in ((4, 1), (-4, 1), (1, 4), (-1, -4)):
        posts += [[CX + dx, g + 1, CZ + dz, 'stone_brick_wall'], [CX + dx, g + 2, CZ + dz, 'lantern']]
    step(posts, f'> place_blocks({len(posts)} blocks)   # lanterns', '7 / 7')
    c.tool('render', x1=BOX[0], y1=BOX[1], z1=BOX[2], x2=BOX[3], y2=BOX[4], z2=BOX[5])
    frames.append((frame(world, P, '> render()   # checked the result - done!', 'done'), 3000))
    c.tool('server_stop')
    c.p.stdin.close()
    c.p.wait(30)

    imgs = [f for f, _ in frames]
    durs = [d for _, d in frames]
    out = os.path.join(HERE, 'demo.gif')
    pal_img = imgs[-1].quantize(colors=200, method=Image.Quantize.MEDIANCUT)
    q = [im.quantize(palette=pal_img, dither=Image.Dither.NONE) for im in imgs]
    q[0].save(out, save_all=True, append_images=q[1:], duration=durs, loop=0, optimize=True)
    imgs[-1].save(os.path.join(HERE, 'demo_final.png'))
    print('saved', out, os.path.getsize(out) // 1024, 'KB')
    shutil.rmtree(SRV_DIR, ignore_errors=True)


if __name__ == '__main__':
    main()
