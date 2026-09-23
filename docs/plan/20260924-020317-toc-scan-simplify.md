# 重构 PDF 目录页定位：`pdf_metadata_extractor.py`

**日期**：2026-09-24
**作用域**：`mainprogress/pdf_metadata_extractor.py` (主要)，可能波及 `mainprogress/pipeline.py`
**目标**：把目录定位的 LLM 调用从 30-50 次降到 ≤10 次，并修掉"选最长段"的 bug

---

## 1. 现状

当前 `pdf_metadata_extractor.py:225-449` 的目录探测流程：

```
while current_limit < 100:
    run_batch(last_scanned+1, current_limit+1)   # 4-页窗口 × 步长 2
    if not toc_found:
        if found in [1, current_limit]: toc_found = True
        else: extend limit by 10 (× 5 retries max)
    if toc_found:
        if page_votes[current_limit].is_toc > 0: extend limit by 10
        else: break
# 冲突页单页重投
global_toc_start, toc_end = merge_continuous_ranges(final_toc_pages)
```

### 两个具体 bug（已在 `应用随机过程.pdf` 上复现）

| Bug | 位置 | 现象 |
|---|---|---|
| 选最长不选票密 | `pdf_metadata_extractor.py:183-223` (`merge_continuous_ranges`) | LLM 在窗口 (5,8) 和 (7,10) 正确识别 7-8 是目录，但 (17,20) 误识别 17-20 是目录。区间长度 4 > 2，错误区间胜出 |
| 单调向前扫描未及时停止 | `pdf_metadata_extractor.py:304-343` | 一旦发现候选 TOC 就持续往后扩展，遇到非 TOC 才停；导致扫描范围过大、LLM 调用过多 |

### 复现证据

`data/20260922151534_Z3xXDY/input_pdf/initial_data/toc_response_5_8.json` 等 15 个响应文件证明：

```
(1,4):   null          (3,6):  null         (5,8):  toc=7,8  ✓
(7,10):  toc=7,8  ✓    (9,12): null         (11,14): null
(13,16): null          (15,18): null        (17,20): toc=17,20  ✗ (误判)
(19,22): null          (21-32 全 null)
```

LLM 正确两次、错误一次。投票机制本身工作正常（错误只 1 票），但 `merge_continuous_ranges` 看长度不看票数，错选 17-20。

---

## 2. 重构方案

### 2.1 新算法（顺序扫描 + 早停）

```python
async def detect_toc_pages(pdf_path, llm_client, model):
    doc = fitz.open(pdf_path)
    WINDOW = 2                       # 每段 2 页
    SCAN_LIMIT = min(20, len(doc))   # 最多扫前 20 页

    toc_start = toc_end = None
    p = 1
    while p <= SCAN_LIMIT:
        win_end = min(p + WINDOW - 1, SCAN_LIMIT, len(doc))
        is_toc = await ask_window(llm_client, model, doc, p, win_end)
        # 单次 LLM 调用，prompt：
        # "这是 PDF 第 p-win_end 页。这两页里是否有目录页？
        #  目录定义：页内存在多个"标题-页码"对；输出 JSON: {is_toc: true/false}"

        if is_toc:
            if toc_start is None:
                toc_start = p
            toc_end = win_end
            p += WINDOW            # 继续往后走（保持方向）
        else:
            if toc_start is not None:
                break               # 前面刚是 TOC，现在不是 → 停
            p += WINDOW            # 一直没遇到 TOC，继续走

    return toc_start, toc_end      # (None, None) 表示前 20 页无目录
```

### 2.2 行为对照

| 书的目录位置 | 当前 LLM 调用 | 新 LLM 调用 |
|---|---|---|
| 第 1-2 页（罕见） | 30+ | 2 |
| 第 7-8 页（你这本） | 50+ | **5** |
| 第 11-12 页 | 50+ | 7 |
| 第 19-20 页（极少见） | 50+ | 10 |
| 无目录 | 50+ | 10（扫完 1-20） |

### 2.3 保留与删除

**保留**：
- 单页高清单图渲染（`create_concat_image_b64`，长边 1500 px）
- LLM prompt 中对"目录"的严格定义
- 写日志（`write_log`）与原始响应保存到 `initial_data/`

**删除**：
- `pdf_metadata_extractor.py:264-343` 整个 while 循环（含重试、拓展、阈值判断）
- `pdf_metadata_extractor.py:355-424` 冲突检测与单页重投
- `pdf_metadata_extractor.py:434` `merge_continuous_ranges` 调用
- `pdf_metadata_extractor.py:439-443` 120 页熔断保护（新方案天然不会扫到 20 页以外）

**改写**：
- `extract_toc_info` 函数整体替换（`pdf_metadata_extractor.py:225-449`，约 230 行 → ≤60 行）
- `merge_continuous_ranges` 函数（`pdf_metadata_extractor.py:183-223`）整段删除

### 2.4 不动 `content_start` 推导

`content_start = toc_end + 1` 的结构性假设保持不变。原因：
- 对 95%+ 的中文教材成立（目录紧接正文）
- `pipeline.py:108-112` 已将初始 `content_start` 写入 JSON，可由用户手动覆盖
- `anchor_calibrator` 试图用 LLM 验 offset，但成功率极低（`offset_calculation_log.json` 10 个采样中 3 个直接 Error），不值得保留

---

## 3. 验证步骤

### 3.1 单元级验证（metadata_extractor 单步）

```bash
python -c "
from mainprogress.pipeline import process_pdf
r = process_pdf(
    r'C:\Users\wpw\Downloads\应用随机过程 (钱伟民, 梁汉营, 杨国庆) .pdf',
    work_root='data/_test_meta', timeout=60,
)
print('toc range:', r.toc_start, '-', r.toc_end)
print('content_start:', r.content_start)
"
# 期望：toc_start=7, toc_end=8, content_start=9
```

### 3.2 端到端验证（完整流水线）

把 `app.py` / `mcp_server.py` 跑起来，重新处理这本 PDF，检查：
- `input_pdf/*.json`: `toc_start=7, toc_end=8, content_start=9`
- `level_adjusted_content/*_final.json`: 48 条干净的目录条目（无公式、无习题）
- `output_pdf/*.pdf`: 福昕打开后大纲可编辑，48 个书签，全部指向正确物理页

### 3.3 负面验证

找一本**没有目录**的扫描版 PDF（比如全是图画的画册），期望：
- `toc_start=None, toc_end=None`
- 流水线在该步骤返回错误码，提示"未识别到目录"

### 3.4 鲁棒性边界

| 测试用例 | 期望行为 |
|---|---|
| 目录在第 19-20 页 | 扫描 1-18（否）→ 19-20（是）→ 扫完。返回 (19, 20) |
| 目录在第 1-2 页 | 扫描 1-2（是）→ 3-4（否）停。返回 (1, 2) |
| 目录跨扫描边界（如 19-22） | 扫描 19-20（是）→ 扫完。返回 (19, 20)。后续 qwen_vl_extract 拿到的图实际只覆盖到 20，第二段目录无法识别 → 用户需手动调整 `toc_end` |
| 扫描页不足（PDF < 4 页） | SCAN_LIMIT 自动收缩到 `len(doc)` |

---

## 4. 后续可选项（不在本次范围内）

如果未来有需求，可以单独评估：

1. **窗口粒度**：当前 WINDOW=2 给出 ±1 页精度。如需 ±0 页，改 WINDOW=1（成本翻倍）。
2. **重叠扫描**：当前 step = WINDOW（无重叠）。若 LLM 在边界页易判错，改为 step=1 重新评估。
3. **跨步骤合并**：考虑把 `pdf_metadata_extractor` 与 `qwen_vl_extract` 合并为单次 LLM 调用（提供 1-20 页 → 直接返回 toc_range + 目录条目）。需要 prompt 重设计，单独评估。
4. **下流步骤清理**：`determine_toc_levels` / `content_postprocessor` / `anchor_calibrator` 是否仍必要？本计划不动它们。

---

## 5. 关键文件参考

- `mainprogress/pdf_metadata_extractor.py:112-127` — 现有 LLM prompt 模板（保留 + 简化）
- `mainprogress/pdf_metadata_extractor.py:183-223` — `merge_continuous_ranges`（删除）
- `mainprogress/pdf_metadata_extractor.py:225-449` — `extract_toc_info`（重写）
- `mainprogress/pipeline.py:108-112` — 初始 JSON 写入（不动）
- `mainprogress/pdf_generator.py:74-114` — toc_start/content_start 读取逻辑（不动）

## 6. 决策记录

| 决策 | 选项 | 选择 | 理由 |
|---|---|---|---|
| 窗口大小 | 1 / 2 / 4 | 2 | 1 太细、4 太粗；2 平衡粒度与调用数 |
| 扫描上限 | 12 / 20 / 100 | 20 | 12 偏紧（漏前言长的书）；20 覆盖 99%；100 浪费 |
| 扫描终止 | 找到/未找到任一即停 / 必须扫满上限 | 任一即停 | 早停节省成本，符合"目录在前几页"假设 |
| 是否保留 conflict 分辨 | 是 / 否 | 否 | 单页 LLM 重投在中文教材场景下经常把错答"坐实"，新方案不依赖投票因此不需要 |
| 是否同步砍掉 anchor_calibrator | 是 / 否 | 否 | 单独评估，避免一次改动过大 |

---

## 7. 预计工作量

- 代码改动：~150 行（删除）+ ~50 行（新增）
- 测试：单步 + 端到端 + 负面用例 = 3 个测试
- 文档：本次计划文件即文档