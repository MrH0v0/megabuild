p='v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("                        if side[0] == -1:\n                            x1 = x0 + 3\n                        elif side[0] == 1:\n                            x0 = x1 - 3\n                        elif side[1] == -1:\n                            z1 = z0 + 3\n                        else:\n                            z0 = z1 - 3",
            "                        if side[0] == -1:\n                            x1 = x0 + 1\n                        elif side[0] == 1:\n                            x0 = x1 - 1\n                        elif side[1] == -1:\n                            z1 = z0 + 1\n                        else:\n                            z0 = z1 - 1")
s=s.replace("""            w = CELL // 2 - 4
            ops.append({'from': [x - w, floor + 1, z - w],
                        'to': [x + w, floor + hb, z + w],
                        'block': 'minecraft:quartz_block' if r > 0.55 else 'minecraft:calcite'})""",
"""            w = CELL // 2 - 6
            blk = 'minecraft:quartz_block' if r > 0.55 else 'minecraft:calcite'
            y0, y1 = floor + 1, floor + hb
            ops.append({'from': [x - w, y1 - 1, z - w], 'to': [x + w, y1, z + w], 'block': blk})   # roof
            ops.append({'from': [x - w, y0, z - w], 'to': [x + w, y1 - 2, z - w + 1], 'block': blk})
            ops.append({'from': [x - w, y0, z + w - 1], 'to': [x + w, y1 - 2, z + w], 'block': blk})
            ops.append({'from': [x - w, y0, z - w], 'to': [x - w + 1, y1 - 2, z + w], 'block': blk})
            ops.append({'from': [x + w - 1, y0, z - w], 'to': [x + w, y1 - 2, z + w], 'block': blk})""")
s=s.replace("    chunks = [ops[i:i + 900] for i in range(0, len(ops), 900)]",
            "    chunks = [ops[i:i + 2000] for i in range(0, len(ops), 2000)]")
s=s.replace("    print(f'chunks {len(chunks)} x <=900 ops')", "    print(f'chunks {len(chunks)} x <=2000 ops')")
open(p,'w',encoding='utf-8').write(s)
print('districts hollow, walls 2 thick')
