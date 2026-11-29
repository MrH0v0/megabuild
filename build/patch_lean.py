p='v6_massing.py'
s=open(p,encoding='utf-8').read()
# base: only outer face ring + a top plate, not a plate per course per cell
s=s.replace("""                out.append((x - CELL // 2, y, z - CELL // 2, x + CELL // 2 - 1, y + 1, z + CELL // 2 - 1,
                            'stone', None))
                nxt = BASE_STEPS[i + 1] if i + 1 < len(BASE_STEPS) else 1150
                if nxt - y > 8:
                    out.append((x - CELL // 2, y, z - CELL // 2, x - CELL // 2 + 1, nxt - 1, z + CELL // 2 - 1,
                                'deepslate', None))""",
"""                nxt = BASE_STEPS[i + 1] if i + 1 < len(BASE_STEPS) else 1150
                edge = (not inside(x + CELL, z) or not inside(x - CELL, z)
                        or not inside(x, z + CELL) or not inside(x, z - CELL)
                        or abs(half_width(z) - abs(x)) < CELL)
                if edge:
                    out.append((x - CELL // 2, y, z - CELL // 2, x + CELL // 2 - 1, nxt - 1,
                                z + CELL // 2 - 1, 'stone', 'hollow'))""")
# shelf faces 1 thick
s=s.replace("""                if dx == -1:
                    x1 = x0 + 1
                elif dx == 1:
                    x0 = x1 - 1
                elif dz == -1:
                    z1 = z0 + 1
                else:
                    z0 = z1 - 1""","""                if dx == -1:
                    x1 = x0
                elif dx == 1:
                    x0 = x1
                elif dz == -1:
                    z1 = z0
                else:
                    z0 = z1""")
open(p,'w',encoding='utf-8').write(s)
print('base as hollow rings, shelf faces 1 thick')
