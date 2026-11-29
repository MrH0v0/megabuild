p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("def write(g, tile=400, batch=400):", "def write(g, tile=400, batch=400, start=0):")
s=s.replace("    for key in sorted(tiles):\n        x0, z0 = key[0] * tile, key[1] * tile",
            "    for idx, key in enumerate(sorted(tiles)):\n        if idx < start:\n            continue\n        x0, z0 = key[0] * tile, key[1] * tile")
s=s.replace("    ap.add_argument('--write', action='store_true')",
            "    ap.add_argument('--write', action='store_true')\n    ap.add_argument('--start', type=int, default=0)")
s=s.replace("        write(g)", "        write(g, start=a.start)")
open(p,'w',encoding='utf-8').write(s)
print('resume support added')
