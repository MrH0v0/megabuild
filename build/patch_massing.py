p='v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""            # shelf slab (ledge) 14 thick
            ops.append({'from': [x - CELL // 2, floor - 14, z - CELL // 2],
                        'to': [x + CELL // 2 - 1, floor, z + CELL // 2 - 1],
                        'block': 'minecraft:smooth_quartz'})
            # vertical mass down to the next shelf (coarse wall)
            below = SHELVES[k - 1] if k else Y0 + 260
            ops.append({'from': [x - CELL // 2, below, z - CELL // 2],
                        'to': [x + CELL // 2 - 1, floor - 15, z + CELL // 2 - 1],
                        'block': 'minecraft:calcite' if k >= 3 else 'minecraft:stone'})""",
"""            # shelf slab (ledge), thin: massing only needs the visible surface
            ops.append({'from': [x - CELL // 2, floor - 4, z - CELL // 2],
                        'to': [x + CELL // 2 - 1, floor, z + CELL // 2 - 1],
                        'block': 'minecraft:smooth_quartz'})
            # vertical face only where this cell looks out over a lower shelf or the void
            below = SHELVES[k - 1] if k else Y0 + 260
            face = 'minecraft:calcite' if k >= 3 else 'minecraft:stone'
            back = CZ + D // 2 - (z - CZ)          # mirror for the back face
            out_front = not inside(x, z + CELL)
            out_back = not inside(x, z - CELL)
            out_side = (not inside(x + CELL, z)) or (not inside(x - CELL, z))
            if out_front or out_back or out_side:
                ops.append({'from': [x - CELL // 2, below, z - CELL // 2],
                            'to': [x + CELL // 2 - 1, floor - 5, z + CELL // 2 - 1],
                            'block': face})""")
s=s.replace("""            hb = int(40 + r * 100)""","""            hb = int(40 + r * 80)""")
open(p,'w',encoding='utf-8').write(s)
print('massing shells instead of solid columns')
