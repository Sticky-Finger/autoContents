"""Markdown 大纲 ↔ TOC list 互转

约定的 Markdown 语法:

    - 第1章 科学计算与MATLAB [50]
      - §1.1 科学计算的意义 [50]
      - §1.2 误差基础知识 [51]
    - 第2章 线性代数方程组的直接法 [82]
        - §2.1 高斯消去法 [82]

- '-' 后必须有空格（标准 Markdown listitem）。
- 缩进按 2 空格倍数递增代表向下 1 级。
- 行末 [数字] 是该节点的页码（可以是物理页也可以是印刷页，由调用方语义决定）。
  缺省时 number=None，写书签时该条会被 pdf_generator 跳过（见原代码 102-105 行）。
- 同一行的 # 之后内容视为注释并丢弃（方便用户贴注释到草稿里）。
"""

import io
import re
import sys
from typing import List, Dict, Optional

# 命令行直接运行（不是 pipeline 子进程）时，stdout 默认 cp1252。
# 强制重配 UTF-8，让 self-test 在 PowerShell 里也能 print 中文样本。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        try:
            _stream = io.TextIOWrapper(_stream.buffer, encoding='utf-8', errors='replace')
        except Exception:
            pass


_LINE_RE = re.compile(r'^(?P<indent>\s*)-\s+(?P<rest>.+?)$')


def _indent_width(indent: str) -> int:
    """把缩进统一成 4 空格倍数（兼容 tab）。"""
    expanded = indent.replace('\t', '    ')
    return len(expanded)


def _strip_inline_comment(line: str) -> str:
    """把行内 # 之后的内容当成注释去除（注意 # 必须前导空格或行尾才视为注释）。"""
    # 不切掉行首的 #（虽然语法里也不会出现）
    # 仅当成行尾注释：找第一个 " #" 或 "  #"
    m = re.search(r'\s+#\s', line)
    if m:
        line = line[:m.start()]
    return line.rstrip()


def parse_markdown_outline(text: str) -> List[Dict]:
    """把 markdown 大纲文本解析为 [{text, number, level}, ...] 列表。

    规则：
    - 空行 / 缩进不匹配的行直接跳过。
    - 层级由缩进宽度推断：第一个非空 '-' 视为 L1。
    - 末尾 '[N]' 提取为 number；缺省为 None。
    """
    items: List[Dict] = []
    # 栈中每个元素是 (indent_width, level)，用于推断当前行的 level
    stack: List[tuple] = []  # [(indent_width, level), ...]

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        line = _strip_inline_comment(line)
        m = _LINE_RE.match(line)
        if not m:
            continue
        indent = _indent_width(m.group('indent'))
        rest = m.group('rest').strip()
        # 提取末尾 [N]
        page_match = re.search(r'\s*\[(\d+)\]\s*$', rest)
        number: Optional[int] = int(page_match.group(1)) if page_match else None
        title = rest[:page_match.start()].rstrip() if page_match else rest

        # 根据 indent 与栈对齐
        while stack and stack[-1][0] >= indent:
            stack.pop()
        level = (stack[-1][1] if stack else 0) + 1
        items.append({'text': title, 'number': number, 'level': level})
        stack.append((indent, level))

    return items


def render_markdown_outline(items: List[Dict]) -> str:
    """把 TOC 列表渲染回 markdown。每级缩进 2 空格。"""
    lines = []
    for it in items:
        level = max(1, int(it.get('level', 1)))
        indent = '  ' * (level - 1)
        number = it.get('number')
        page_part = f" [{number}]" if isinstance(number, int) else ''
        line = f"{indent}- {it.get('text','')}{page_part}"
        lines.append(line.rstrip())
    return '\n'.join(lines)


# ---- 简单的 sanity check ----
if __name__ == '__main__':
    sample = """\
# 一些注释

- 第1章 科学计算与MATLAB [50]
  - §1.1 科学计算的意义 [50]   # 这是注释
  - §1.2 误差基础知识 [51]
- 第2章 线性代数方程组的直接法 [82]
  - §2.1 高斯消去法
- 参考文献 [220]
"""
    parsed = parse_markdown_outline(sample)
    print('--- parsed ---')
    for it in parsed:
        print(f"  L{it['level']}  {it['text']!r:30s}  number={it['number']}")
    print('--- re-rendered ---')
    print(render_markdown_outline(parsed))
