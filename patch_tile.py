p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
start=s.index('def write(g):')
end=s.index('def main():')
new='''def write(g, tile=400, batch=400):
    """Write tile by tile: a 2400x1300 site is 12,382 chunks, far beyond one server load."""
    import mc
    cmds = []
    for box in g:
        for x1, y1, z1, x2, y2, z2, block in split(box):
            cmds.append((x1, y1, z1, x2, y2, z2, block))
    tiles = {}
    for c in cmds:
        key = (((c[0] + c[3]) // 2) // tile, ((c[2] + c[5]) // 2) // tile)
        tiles.setdefault(key, []).append(c)
    progress = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'v6_massing_progress.json')
    done_tiles = []
    total = len(cmds)
    ok = 0
    for key in sorted(tiles):
        x0, z0 = key[0] * tile, key[1] * tile
        chunk_list = tiles[key]
        with mc.loaded_area((x0, z0, x0 + tile - 1, z0 + tile - 1)):
            for i in range(0, len(chunk_list), batch):
                part = chunk_list[i:i + batch]
                res = mc.cmds([f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]}'
                               for c in part])
                bad = []
                for item in res:
                    out = item[1] if isinstance(item, tuple) else item
                    if out and not str(out).lower().startswith(
                            ('successfully', 'changed the block', 'no blocks', 'could not')):
                        bad.append(item)
                ok += len(part) - len(bad)
                if bad:
                    print('  error:', bad[0], flush=True)
        mc.cmd('save-all flush')
        done_tiles.append(key)
        with open(progress, 'w', encoding='utf-8') as fh:
            json.dump({'tiles': len(done_tiles), 'tile_total': len(tiles),
                       'commands_ok': ok, 'commands_total': total}, fh)
        print(f'  tile {len(done_tiles)}/{len(tiles)} at ({x0},{z0}) ok={ok}/{total}', flush=True)
    print('massing written')


'''
s=s[:start]+new+s[end:]
open(p,'w',encoding='utf-8').write(s)
print('write() now tiles the site and saves per tile')
