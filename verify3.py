import json, sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass
from pathlib import Path

p = Path('data/_diag_session/20260921212621_qfQNUI/level_adjusted_content/xiandaishuzhijisuan_final.json')
data = json.loads(p.read_text(encoding='utf-8'))

# 找包含"第1章"的位置
print('--- 含「第1章」的所有条目位置 ---')
for i, d in enumerate(data):
    if '第1章' in d['text']:
        print(f'  位置#{i}: {d["text"]!r} → 印刷页 {d["number"]} L{d["level"]}')

print('\n--- 最后 15 条 ---')
for d in data[-15:]:
    print(f"  L{d['level']}: {d['text']!r} → {d['number']}")
