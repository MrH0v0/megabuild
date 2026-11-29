p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""                res = mc.cmds([f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]}'
                               for c in chunk])""",
"""                res = mc.cmds([f'fill {c[0]} {c[1]} {c[2]} {c[3]} {c[4]} {c[5]} minecraft:{c[6]} strict'
                               for c in chunk])""")
s=s.replace("""        try:
            mc.cmd('save-all')
        except Exception as exc:
            print('  save deferred:', exc, flush=True)""",
"""        try:
            mc.cmd('save-all')
        except Exception as exc:
            print('  save deferred:', exc, flush=True)
        time.sleep(2)""")
s=s.replace("import argparse", "import argparse\nimport time")
open(p,'w',encoding='utf-8').write(s)
print('fills use strict placement, saves settle 2 s')
