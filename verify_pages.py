"""抽出每页的页码标注，对照物理页 vs 印刷页"""
import fitz
import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from pathlib import Path
import re

src = Path(r'C:\Users\wpw\Downloads\现代数值计算.pdf')
doc = fitz.open(src)
total = len(doc)
print(f'PDF 总页数: {total}')

# 采样每个章起始附近的物理页码 + 抽前 10 页
sample_pages = [1, 2, 3, 7, 8, 9, 10, 11, 12, 13, 14, 15, 20, 30, 40, 49, 50, 51, 60, 80, 100, 120, 150, 180, 200, 230]
for pn in sample_pages:
    if pn > total:
        continue
    page = doc[pn - 1]
    text = page.get_text()
    # 在文本里找可能的页码数字
    # 通常页码出现在独立行中: 只有数字或者「- 1 -」「-1-」
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    page_number_candidates = []
    for line in lines:
        m = re.match(r'^[-\s]*(\d{1,3})[-\s]*$', line)
        if m:
            page_number_candidates.append(int(m.group(1)))
    # 看页码候选是什么，以及正文片段
    body_excerpt = ''
    for line in lines:
        if line and not re.match(r'^[-\s]*\d{1,3}[-\s]*$', line) and len(line) > 3:
            body_excerpt = line[:30]
            break
    first_footer = page_number_candidates[-1] if page_number_candidates else '?'
    first_anything = ', '.join(str(x) for x in page_number_candidates[:5])
    print(f"物理页#{pn}: 页码候选=[{first_anything}] 取最后一个={first_footer} | 起始正文='{body_excerpt}'")
doc.close()
