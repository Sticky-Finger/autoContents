import json, sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass
from pathlib import Path
from collections import Counter

p = Path('data/_diag_session/20260921212621_qfQNUI/level_adjusted_content/xiandaishuzhijisuan_final.json')
data = json.loads(p.read_text(encoding='utf-8'))
print('total:', len(data))

titles = [d['text'] for d in data]
c = Counter(titles)
dups = [t for t,n in c.items() if n > 1]
print('重复条目数:', len(dups))
print('前 10 个重复示例:')
for t in dups[:10]:
    print(f'  ({c[t]}次) {t!r}')

# 看所有 L1 出现位置
print('\n--- 所有 L1 出现 ---')
for i, d in enumerate(data):
    if d.get('level') == 1:
        print(f'  位置#{i}: {d["text"]!r} → 印刷页 {d["number"]}')
