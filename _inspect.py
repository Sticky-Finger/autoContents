import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import fitz

doc = fitz.open(r'C:\Users\wpw\Downloads\应用随机过程 (钱伟民, 梁汉营, 杨国庆) .pdf')
print(f'page count: {doc.page_count}')

# print first 12 pages text (likely TOC)
for i in range(min(12, doc.page_count)):
    page = doc[i]
    text = page.get_text('text')
    snippet = text[:300].replace('\n', ' | ')
    print(f'--- p{i+1} (len={len(text)}) ---')
    print(snippet)
    print()