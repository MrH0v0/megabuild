p='build/v6_massing.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""            res = mc.cmds(cmds[i:i + 500])
            bad = [r for r in res if r and not str(r).lower().startswith(
                ('successfully', 'changed the block', 'no blocks', 'could not'))]""",
"""            res = mc.cmds(cmds[i:i + 500])
            bad = []
            for item in res:
                out = item[1] if isinstance(item, tuple) else item
                if out and not str(out).lower().startswith(
                        ('successfully', 'changed the block', 'no blocks', 'could not')):
                    bad.append(item)""")
open(p,'w',encoding='utf-8').write(s)
print('write() now unpacks (command, response) tuples')
