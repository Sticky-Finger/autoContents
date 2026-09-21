"""锚点校正：基于"第一个目录条目"对全体页码做一次定向校验。

按用户口述实现的算法：
1. 取排序后第一个目录项的 OCR 印页 N1，对应的"期望物理页" P = N1 + offset_hint
   （自动流里 offset_hint = content_start；分步流里若用户没改过节点，可传 0 让程序去目录前后翻）。
2. 渲染 P 页小图，调 VL 让它只看页面上"真正印刷"的页码数字。
3. 如果读到 V1 != N1，delta = V1 - N1，调用方决定是否把这个 delta 平移给全部 items。
4. P 上没读到印页码时，向前 / 向后翻 ±MAX_SEARCH_OFFSET 范围继续找，找到第一个带印页码的页面。
5. 仍读不到 → 返回 actual=None，由调用方决定后续（默认保留原数据 + 在 UI 提示人工校准）。

调用约定：
  - 安全地"只读不写"：用 `suggest_anchor_delta(items, pdf_path, ...)`，返回 AnchorSuggest 对象。
  - 应用 delta：`apply_delta(items, suggest.delta)`。
  - 一体化封装：`calibrate_anchors(items, pdf_path, **kwargs)`，
    当 abs(delta) <= SAFE_DELTA 时自动 apply，否则只返回建议。
"""

import asyncio
import base64
import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Tuple

import fitz
from openai import AsyncOpenAI

# ---- 跨平台 stdout UTF-8 ----
def _reconfigure_streams():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            try:
                if hasattr(s, 'buffer'):
                    new = io.TextIOWrapper(s.buffer, encoding='utf-8', errors='replace')
                    if s is sys.stdout:
                        sys.stdout = new
                    elif s is sys.stderr:
                        sys.stderr = new
            except Exception:
                pass

_reconfigure_streams()


# ---- 配置常量 ----
DEFAULT_OFFSET_HINT = 0
MAX_SEARCH_OFFSET = 5
SAFE_DELTA = 10                       # abs(delta) 大于此阈值时不自动 apply

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ---- 日志 ----
def write_log(message: str) -> None:
    try:
        ts = datetime.now().strftime('%H:%M:%S')
        base_dir = os.getenv('BASE_DIR')
        if base_dir:
            sl = Path(base_dir) / 'session.log'
            sl.parent.mkdir(parents=True, exist_ok=True)
            with open(sl, 'a', encoding='utf-8') as f:
                f.write(f'[{ts}] [Anchor Calibrator] {message}\n')
        gl = PROJECT_ROOT / 'log.txt'
        with open(gl, 'a', encoding='utf-8') as f:
            f.write(f'[{ts}] [Anchor Calibrator] {message}\n')
    except Exception:
        pass


from llm_config import load_llm_config  # noqa: E402  延迟导入


# ---- 渲染 ----
def _render_page_bytes(doc: fitz.Document, page_num_1based: int,
                       save_path: Optional[str] = None,
                       max_dim: int = 1500) -> Optional[bytes]:
    """把物理页渲染成 JPEG bytes。可选落盘便于排查。"""
    if page_num_1based < 1 or page_num_1based > len(doc):
        return None
    page = doc[page_num_1based - 1]
    rect = page.rect
    if rect.width == 0 or rect.height == 0:
        return None
    longest = max(rect.width, rect.height)
    zoom = max_dim / longest
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    data = pix.tobytes('jpeg')
    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        Path(save_path).write_bytes(data)
    return data


# ---- VL 读印页码 ----
async def _vl_read_printed_page_number(client: AsyncOpenAI, model: str,
                                       page_bytes: bytes) -> Optional[int]:
    """OCR 一页，让模型只输出'页面印刷页码数字'，没有则空。"""
    if not page_bytes:
        return None
    b64 = base64.b64encode(page_bytes).decode('utf-8')
    url = f'data:image/jpeg;base64,{b64}'
    prompt = (
        '你是一个 OCR 助手。这是一本扫描书 PDF 中的某一页（可能来自序言、目录或正文）。\n'
        '请只找**页面角落或底/顶位置真正印有的页码数字**（如 "1"、"− 2 −"、"· 3 ·" 等）。\n'
        '**不要**返回：章节首图里的页码注、正文段落里出现的年份或页码引用、表格里的数字。\n'
        '如果该页确实没有任何印刷页码，输出空字符串（直接留空）。\n'
        '如果有，输出这一行的阿拉伯数字本身。例如看到"− 47 −"就输出 47。\n'
        '仅输出那一行数字（或空），不要有其他说明。'
    )
    resp = await client.chat.completions.create(
        model=model,
        messages=[{'role': 'user', 'content': [
            {'type': 'text', 'text': prompt},
            {'type': 'image_url', 'image_url': {'url': url}},
        ]}],
        temperature=0,
        extra_body={'enable_thinking': False},
    )
    content = (resp.choices[0].message.content or '').strip()
    if not content:
        return None
    m = re.search(r'\d{1,4}', content)
    return int(m.group(0)) if m else None


# ---- 在 ±N 页范围内找第一个'带印刷页码'的页面 ----
async def _find_actual_printed_page(
    client: AsyncOpenAI,
    model: str,
    doc: fitz.Document,
    target_phys_page: int,
    skip_pages: Optional[List[int]] = None,
    save_dir: Optional[str] = None,
) -> Tuple[Optional[int], int, List[Dict]]:
    skip = set(skip_pages or [])
    order = [0]
    for off in range(1, MAX_SEARCH_OFFSET + 1):
        order.append(-off)
        order.append(off)
    trace: List[Dict] = []

    for do in order:
        cand = target_phys_page + do
        if cand < 1 or cand > len(doc) or cand in skip:
            continue
        save_path = os.path.join(save_dir, f'anchor_check_p{cand}.jpg') if save_dir else None
        page_bytes = _render_page_bytes(doc, cand, save_path=save_path)
        if page_bytes is None:
            trace.append({'phys_page': cand, 'value': None, 'reason': 'render-failed'})
            continue
        v = await _vl_read_printed_page_number(client, model, page_bytes)
        trace.append({'phys_page': cand, 'value': v})
        if v is not None:
            return v, cand, trace

    return None, target_phys_page, trace


# ---- 公共结果对象 ----
class AnchorSuggest:
    """一次校验的完整产出，供上层决定是否应用 delta。"""

    __slots__ = ('first_printed', 'target_phys', 'anchored_phys',
                 'actual_printed', 'delta', 'trace', 'note')

    def __init__(self, first_printed=None, target_phys=None, anchored_phys=None,
                 actual_printed=None, delta=0, trace=None, note=''):
        self.first_printed = first_printed
        self.target_phys = target_phys
        self.anchored_phys = anchored_phys
        self.actual_printed = actual_printed
        self.delta = delta
        self.trace = trace or []
        self.note = note

    def to_dict(self) -> Dict:
        return {
            'first_printed': self.first_printed,
            'target_phys': self.target_phys,
            'anchored_phys': self.anchored_phys,
            'actual_printed': self.actual_printed,
            'delta': self.delta,
            'trace': self.trace,
            'note': self.note,
        }


def apply_delta(items: List[Dict], delta: int) -> int:
    """把 delta 应用到 items 中所有数字页码。返回被修改的条目数。"""
    if not delta:
        return 0
    n = 0
    for it in items:
        if isinstance(it.get('number'), int):
            it['number'] = int(it['number']) + delta
            n += 1
    return n


def suggest_anchor_delta(items: List[Dict], pdf_path: str,
                         offset_hint: int = 0,
                         toc_start: Optional[int] = None,
                         toc_end: Optional[int] = None,
                         save_dir: Optional[str] = None,
                         client: Optional[AsyncOpenAI] = None,
                         model: Optional[str] = None) -> AnchorSuggest:
    """只读 VL 给出建议 delta，**不**直接修改 items。

    调用方写法：
        sug = suggest_anchor_delta(items, pdf, offset_hint=cs, toc_start=ts, toc_end=te)
        if sug.actual_printed is not None and abs(sug.delta) <= SAFE_DELTA:
            apply_delta(items, sug.delta)
    """
    sug = AnchorSuggest()

    items_with_num = [i for i in items if isinstance(i.get('number'), int)]
    if not items or not items_with_num:
        sug.note = 'empty items or no numeric page numbers'
        return sug

    items_sorted = sorted(
        items,
        key=lambda x: (x.get('number') if isinstance(x.get('number'), int) else 1 << 30),
    )
    first = items_sorted[0]
    expected_printed = int(first['number'])
    sug.first_printed = expected_printed
    target_phys = expected_printed + offset_hint
    sug.target_phys = target_phys

    if target_phys < 1:
        sug.note = f'computed phys page {target_phys} < 1, skip'
        return sug

    cfg = load_llm_config()
    client = client or AsyncOpenAI(api_key=cfg['api_key'], base_url=cfg['base_url'])
    model = model or cfg['model']

    doc = fitz.open(pdf_path)
    try:
        if target_phys > len(doc):
            sug.note = f'target phys page {target_phys} > PDF length {len(doc)}'
            return sug

        if toc_start and toc_end:
            lo, hi = sorted([int(toc_start), int(toc_end)])
            skip = list(range(lo, hi + 1))
        else:
            skip = []

        actual, anchored_phys, trace = asyncio.run(
            _find_actual_printed_page(client, model, doc, target_phys,
                                      skip_pages=skip, save_dir=save_dir)
        )
        sug.anchored_phys = anchored_phys
        sug.trace = trace
        if actual is None:
            sug.note = 'no printed page number found nearby'
            return sug
        sug.actual_printed = actual
        sug.delta = actual - expected_printed
        sug.note = '' if sug.delta == 0 else f'delta={sug.delta}'
        return sug
    finally:
        doc.close()


def calibrate_anchors(items: List[Dict], pdf_path: str, **kwargs) -> Tuple[List[Dict], Dict]:
    """便捷同步入口：abs(delta) <= SAFE_DELTA 时自动 apply，否则只返回建议。

    实际工程里推荐改用 suggest_anchor_delta + apply_delta，自行决定阈值。
    """
    safe = kwargs.pop('safe_delta', SAFE_DELTA)
    sug = suggest_anchor_delta(items, pdf_path, **kwargs)
    if sug.actual_printed is None:
        return items, sug.to_dict()
    if abs(sug.delta) <= safe:
        apply_delta(items, sug.delta)
        sug.note = (sug.note + f' | applied abs({sug.delta})<={safe}').strip(' |')
    else:
        sug.note = (sug.note + f' | delta={sug.delta} > safe={safe}, NOT auto-applied').strip(' |')
    return items, sug.to_dict()


# ---- 作为 STEP_SEQUENCE 一步的子进程入口 ----
def _pick_pdf_path() -> str:
    """取原始 PDF 路径。

    优先级：ANCHOR_PDF_PATH/<dir>/*.pdf  →  INPUT_PDF/<dir>/*.pdf
    （pipeline 同时注入 ANCHOR_PDF_PATH / PDF_GENERATOR_INPUT_2 给到 input_pdf）
    """
    for env_name in ('ANCHOR_PDF_PATH', 'PDF_GENERATOR_INPUT_2'):
        d = os.getenv(env_name)
        if not d:
            continue
        try:
            pdfs = sorted(p for p in Path(d).glob('*.pdf') if p.is_file())
            if pdfs:
                return str(pdfs[0])
        except Exception:
            continue
    # fallback：BASE_DIR/input_pdf/*.pdf
    bd = os.getenv('BASE_DIR')
    if bd:
        cand = list((Path(bd) / 'input_pdf').glob('*.pdf'))
        if cand:
            return str(cand[0])
    return ''


def _pick_final_json(la_dir: Path) -> Optional[Path]:
    files = sorted(la_dir.glob('*_final.json'))
    return files[0] if files else None


def _read_meta_from_input_pdf(pdf_dir: Path) -> dict:
    """读 input_pdf/下的 info *.json（非 _final 后缀）。

    这是 Step1 pdf_metadata_extractor 写下来的元数据，包含 content_start / toc_start / toc_end。
    """
    for fp in sorted(pdf_dir.glob('*.json')):
        if fp.name.endswith('_final.json'):
            continue
        try:
            with open(fp, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            continue
    return {}


def main() -> int:
    """子进程入口：由 pipeline.run_step 启动。

    行为：
    1. 找 PDF 路径 + content_start/toc_start/toc_end + final.json 路径。
    2. 读 final.json → items
    3. 调 suggest_anchor_delta → 取 AnchorSuggest
    4. abs(delta) <= SAFE_DELTA 时 apply_delta 写回 final.json
    5. 写 anchor_report.json
    6. 任何异常都吞掉，return 0（绝不让 pipeline 终止）
    """
    write_log('锚点校验步骤启动')
    try:
        bd = os.getenv('BASE_DIR') or ''
        if not bd:
            print('错误：未设置 BASE_DIR')
            return 0

        la_dir = Path(os.getenv('CONTENT_POSTPROCESSOR_OUTPUT') or f'{bd}/level_adjusted_content')
        input_pdf_dir = Path(os.getenv('PDF_METADATA_EXTRACTOR_INPUT') or f'{bd}/input_pdf')
        if not la_dir.exists():
            print(f'错误：找不到目录 {la_dir}')
            write_log(f'找不到 level_adjusted_content 目录：{la_dir}')
            return 0

        final_json = _pick_final_json(la_dir)
        if not final_json:
            print(f'错误：{la_dir} 下未找到 _final.json')
            write_log(f'未找到 _final.json under {la_dir}')
            return 0

        pdf_path = _pick_pdf_path()
        if not pdf_path or not Path(pdf_path).exists():
            print(f'错误：找不到原 PDF（已查找 ANCHOR_PDF_PATH / PDF_GENERATOR_INPUT_2）')
            write_log(f'找不到 PDF 路径；ANCHOR_PDF_PATH={os.getenv("ANCHOR_PDF_PATH")!r}')
            return 0

        meta = _read_meta_from_input_pdf(input_pdf_dir)
        content_start = meta.get('content_start')
        toc_start = meta.get('toc_start')
        toc_end = meta.get('toc_end')
        offset_hint = content_start if isinstance(content_start, int) else 0

        with open(final_json, 'r', encoding='utf-8') as f:
            items = json.load(f)
        if not isinstance(items, list):
            items = []

        sug = suggest_anchor_delta(
            items, pdf_path,
            offset_hint=int(offset_hint),
            toc_start=int(toc_start) if isinstance(toc_start, int) else None,
            toc_end=int(toc_end) if isinstance(toc_end, int) else None,
            save_dir=str(la_dir / 'anchor_checks'),
        )

        report = sug.to_dict()
        report['applied'] = False
        report['safe_delta'] = SAFE_DELTA
        report['offset_hint'] = int(offset_hint)
        report['input_pdf_dir'] = str(input_pdf_dir)

        if sug.actual_printed is None:
            report['note'] = 'no anchor found; items unchanged'
        elif abs(sug.delta) <= SAFE_DELTA:
            apply_delta(items, sug.delta)
            with open(final_json, 'w', encoding='utf-8') as f:
                json.dump(items, f, ensure_ascii=False, indent=2)
            report['applied'] = True
            report['note'] = f'delta={sug.delta} applied'
        else:
            report['note'] = f'delta={sug.delta} > safe={SAFE_DELTA}; NOT applied; items unchanged'

        report_path = la_dir / 'anchor_report.json'
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        write_log(f'锚点校验完成：{report["note"]}；报告写入 {report_path}')
        print(f'锚点校验：{report["note"]}')
        return 0
    except Exception as e:
        write_log(f'锚点校验子进程异常：{e}')
        # 容错：不能因为这一步让整条流水线挂掉
        print(f'锚点校验失败（已忽略）：{e}')
        return 0


# ---- 自测入口 ----
if __name__ == '__main__':
    # 优先作为子进程入口；若环境变量未设则走 self-test
    if os.getenv('BASE_DIR') or os.getenv('ANCHOR_TEST_PDF'):
        if os.getenv('BASE_DIR'):
            raise SystemExit(main())
    import json
    items_sample = [
        {'text': '第1章 科学计算与MATLAB', 'number': 1, 'level': 1},
        {'text': '§1.1 科学计算的意义', 'number': 1, 'level': 2},
        {'text': '§1.2 误差基础知识', 'number': 2, 'level': 2},
    ]
    pdf = os.environ.get('ANCHOR_TEST_PDF') or r'C:\Users\wpw\Downloads\现代数值计算.pdf'
    offset = int(os.environ.get('ANCHOR_TEST_OFFSET') or '49')
    toc_s = int(os.environ.get('ANCHOR_TEST_TOC_START') or '7')
    toc_e = int(os.environ.get('ANCHOR_TEST_TOC_END') or '12')

    print(f'PDF: {pdf}')
    print(f'offset_hint={offset}, toc_start..end={toc_s}..{toc_e}, SAFE_DELTA={SAFE_DELTA}')
    sug = suggest_anchor_delta(
        items_sample, pdf,
        offset_hint=offset, toc_start=toc_s, toc_end=toc_e,
        save_dir='_anchor_self_test',
    )
    print('--- suggestion ---')
    print(json.dumps(sug.to_dict(), ensure_ascii=False, indent=2))
    if sug.delta != 0:
        if abs(sug.delta) <= SAFE_DELTA:
            apply_delta(items_sample, sug.delta)
            print(f'--- applied delta={sug.delta} (within SAFE_DELTA) ---')
        else:
            print(f'--- delta={sug.delta} exceeds SAFE_DELTA={SAFE_DELTA}; not auto-applied ---')
    print('--- items after ---')
    for it in items_sample:
        print(f"  L{it['level']}  {it['text']!r:30s}  number={it['number']}")
