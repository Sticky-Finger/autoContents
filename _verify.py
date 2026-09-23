import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import pikepdf

path = r'C:\Users\wpw\Downloads\应用随机过程_with_toc.pdf'
p = pikepdf.open(path)

pages = list(p.pages)

def walk(node, depth=0, max_depth=3):
    cur = node.get('/First')
    while cur is not None:
        try:
            title = str(cur.get('/Title'))
        except Exception:
            title = '<unreadable>'
        dest = cur.get('/Dest')
        a = cur.get('/A')
        idxstr = ''
        target = dest if dest is not None else (a.get('/D') if a is not None else None)
        if target is not None:
            try:
                page_obj = target[0]
                # find page index by iterating pages
                for i, pg in enumerate(pages):
                    if pg.obj == page_obj:
                        idxstr = f' -> phys_page={i+1}'
                        break
                else:
                    # try is not the same obj - use from_objgen match
                    gen_obj = page_obj.objgen
                    for i, pg in enumerate(pages):
                        if pg.objgen == gen_obj:
                            idxstr = f' -> phys_page={i+1}'
                            break
                    else:
                        idxstr = f' -> objgen={gen_obj} (NOT FOUND)'
            except Exception as e:
                idxstr = f' -> ERR {e}'
        else:
            idxstr = ' (no target)'
        print('  ' * depth + f'- {title}{idxstr}')
        first_child = cur.get('/First')
        if first_child is not None and depth < max_depth:
            walk(cur, depth + 1)
        cur = cur.get('/Next')

walk(p.Root.Outlines)