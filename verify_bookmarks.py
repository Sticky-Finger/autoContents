"""诊断脚本:对比带书签 PDF 的实际跳转页码和真实页码"""
import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import fitz
import json
import pikepdf
from pathlib import Path

base = Path('data/_diag_session/20260921212621_qfQNUI')

# 1. 读最终 JSON
final_json = list((base / 'level_adjusted_content').glob('*_final.json'))[0]
print('final json =', final_json)
toc = json.loads(final_json.read_text(encoding='utf-8'))
print(f'条目数 = {len(toc)}')
print('--- 前 5 条目 ---')
for item in toc[:5]:
    print(f"  [{item['level']}] {item['text']!r} → 印刷页 {item['number']}")
print('--- 后 5 条目 ---')
for item in toc[-5:]:
    print(f"  [{item['level']}] {item['text']!r} → 印刷页 {item['number']}")

# 2. 读 metadata JSON
info_json = list((base / 'input_pdf').glob('*.json'))[0]
info_data = json.loads(info_json.read_text(encoding='utf-8'))
print('---')
print(f"content_start = {info_data.get('content_start')}")
print(f"toc_start..toc_end = {info_data.get('toc_start')}..{info_data.get('toc_end')}")

# 3. 读 PDF 书签
out_pdf = list((base / 'output_pdf').glob('*.pdf'))[0]
with pikepdf.Pdf.open(out_pdf) as pdf:
    with pdf.open_outline() as outline:
        toc_items = list(outline.root)

    def iter_items(items, depth=0):
        for it in items:
            yield depth, it.title, it.destination
            if it.children:
                yield from iter_items(it.children, depth + 1)

    print('--- PDF 书签 (前 15) ---')
    for d, title, dest in list(iter_items(toc_items))[:15]:
        if isinstance(dest, pikepdf.Array) and len(dest) > 1:
            page_ref = dest[0]
            page_idx = pdf.pages.index(page_ref)
            print(f"  L{d} 物理页{page_idx+1}: {title!r}")

    print('--- PDF 总页数 ---', len(pdf.pages))

# 4. 用 PyMuPDF 把书内每页的印刷页码(底部数字)提取出来做交叉对照
#    抽样 5 个目录项，让模型应该跳过去的物理页上看看实际页码是多少
print('--- 5 个抽样:目录项声明的印刷页 → 我们去算它物理页上的实际标注 ---')
import re
sample = [t for t in toc if t.get('level') == 1][:5]
src_pdf = list((base / 'input_pdf').glob('*.pdf'))[0]
content_start = info_data.get('content_start')
doc = fitz.open(src_pdf)
print(f"PDF 总页数: {len(doc)}")

def get_visible_page_text(page):
    """提取页脚/页眉里可能的阿拉伯数字"""
    text = page.get_text()
    # 找页脚区域
    rect = page.rect
    bottom_text = ''
    top_text = ''
    blocks = page.get_text('blocks')
    for b in blocks:
        x0, y0, x1, y1, txt, *_ = b
        if y1 > rect.height * 0.9 and txt.strip().isdigit():
            bottom_text = txt.strip()
        if y0 < rect.height * 0.1 and txt.strip().isdigit():
            top_text = txt.strip()
    return top_text, bottom_text, text[:200].replace('\n', ' ').strip()

for item in sample:
    printed = item['number']
    # 用 pdf_generator 同样的逻辑计算目标物理页
    target_page = printed + content_start  # because +1 and -1 cancel
    if target_page > len(doc):
        continue
    page_obj = doc[target_page - 1]
    top, bottom, snippet = get_visible_page_text(page_obj)
    print(f"  '{item['text']!r}' 印刷页={printed} → 物理页={target_page}; 顶部页码='{top}' 底部页码='{bottom}'")
doc.close()
