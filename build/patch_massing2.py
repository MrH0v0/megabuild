p='v6_massing.py'
s=open(p,encoding='utf-8').read()
# instrument: count blocks by category
s=s.replace("def plan():\n    ops = []", "def plan():\n    ops = []\n    kind = []")
s=s.replace("""            if out_front or out_back or out_side:
                ops.append({'from': [x - CELL // 2, below, z - CELL // 2],
                            'to': [x + CELL // 2 - 1, floor - 5, z + CELL // 2 - 1],
                            'block': face})""",
"""            if out_front or out_back or out_side:
                for side in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    if not inside(x + side[0] * CELL, z + side[1] * CELL):
                        x0 = x - CELL // 2 + (0 if side[0] >= 0 else 0)
                        x1 = x + CELL // 2 - 1
                        z0 = z - CELL // 2
                        z1 = z + CELL // 2 - 1
                        if side[0] == -1:
                            x1 = x0 + 3
                        elif side[0] == 1:
                            x0 = x1 - 3
                        elif side[1] == -1:
                            z1 = z0 + 3
                        else:
                            z0 = z1 - 3
                        ops.append({'from': [x0, below, z0], 'to': [x1, floor - 5, z1], 'block': face})
                        kind.append('wall')""")
s=s.replace("""    blocks = sum((o['to'][0] - o['from'][0] + 1) * (o['to'][1] - o['from'][1] + 1) *
                 (o['to'][2] - o['from'][2] + 1) for o in ops)""",
"""    blocks = sum((o['to'][0] - o['from'][0] + 1) * (o['to'][1] - o['from'][1] + 1) *
                 (o['to'][2] - o['from'][2] + 1) for o in ops)
    slab = sum((o['to'][0]-o['from'][0]+1)*(o['to'][1]-o['from'][1]+1)*(o['to'][2]-o['from'][2]+1)
               for o in ops if o['block'] == 'minecraft:smooth_quartz')
    wall = sum((o['to'][0]-o['from'][0]+1)*(o['to'][1]-o['from'][1]+1)*(o['to'][2]-o['from'][2]+1)
               for o in ops if o['block'] in ('minecraft:calcite', 'minecraft:stone'))
    print(f'slab {slab:,}  wall {wall:,}  rest {blocks-slab-wall:,}')""")
open(p,'w',encoding='utf-8').write(s)
print('instrumented walls per face')
