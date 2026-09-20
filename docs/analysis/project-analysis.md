# autoContents 项目解析文档

> 本文档基于当前代码仓库（commit `de39f4e`）的源码逐文件阅读后撰写，重点梳理业务逻辑、流水线结构、以及**大模型调用的次数、规模和由此产生的成本**。

---

## 1. 项目定位

autoContents 是一款**为扫描版 PDF 自动生成可跳转书签**的工具，核心价值是把 PDF 里"印在目录页上的目录条目"自动抽取出来，并以书签形式回写到 PDF。典型用户场景：拿到一本几百页扫描版电子书，希望在阅读器左侧栏直接看到分层目录。

**核心约束**：依赖"目录页"必须存在（README 明确写"适用于全部自带目录页面的中英文文档"）。如果整本 PDF 没有目录页，工具无法凭空生成。

---

## 2. 目录结构与角色

```
autoContents/
├── app.py                 # Flask Web 服务器（前端 + LLM 配置管理 + 任务调度）
├── mcp_server.py          # MCP 服务器（让 AI Agent 也能调）
├── mainprogress/
│   ├── pipeline.py        # 6 步流水线编排（创建会话、子进程执行、重试）
│   ├── llm_config.py      # LLM 配置统一加载（env > 配置文件）
│   ├── pdf_metadata_extractor.py   # Step1：抽取书名、偏移量、目录范围（★ LLM）
│   ├── pdf_to_image.py    # Step2：目录页转 JPG（不调 LLM）
│   ├── qwen_vl_extract.py # Step3：每张目录页 → CSV（★ LLM，每页 1+2 次）
│   ├── determine_toc_levels.py     # Step4：CSV → 带层级的 JSON（★ LLM，每页 1~5 次）
│   ├── content_postprocessor.py    # Step5：合并 + 层级归一（不调 LLM）
│   └── pdf_generator.py   # Step6：写回书签到 PDF（不调 LLM）
├── contents_editor/       # 离线书签编辑工具（CSV ↔ PDF，不调 LLM）
├── templates/index.html   # 前端单页 UI
├── static/llm_config.json # LLM 配置持久化文件
├── .env                   # 路径配置（环境变量名 → 文件夹路径）
├── pyproject.toml         # Python ≥3.13，依赖 openai/aiohttp/fastmcp/pikepdf/PyMuPDF/Pillow/flask/pypinyin
├── docs/                  # 流程图、数据关系图
└── readme.md              # 项目说明
```

---

## 3. 业务逻辑全景

### 3.1 总体流水线（mainprogress/pipeline.py `STEP_SEQUENCE`）

```
Step 1. pdf_metadata_extractor  → 写入 input_pdf/<书名拼音>.json：
                                  book_name、content_start（页码偏移）、toc_start/toc_end
Step 2. pdf_to_image            → 把 toc_start..toc_end 的每一页渲染成 JPG
                                  （长边统一放大到 1500px，输出到 mark/input_image/）
Step 3. qwen_vl_extract         → 对每张 JPG 调 VL 模型，输出 CSV(title,page_number)
                                  → 写入 raw_content/<页码>.csv
Step 4. determine_toc_levels    → 对每张 JPG + 对应 CSV 调 VL 模型，输出
                                  CSV(title,page_number,level) → raw_content/<页码>_merged.json
                                  （首图作为 Few-shot 锚定，其余并发处理）
Step 5. content_postprocessor   → 合并所有 *_merged.json、归一化 level（min→1）
                                  → 写入 level_adjusted_content/<书名>_final.json
Step 6. pdf_generator           → 用 pikepdf 把目录项作为书签（OutlineItem）写入 PDF
                                  → 输出 output_pdf/<书名>_with_toc.pdf
```

#### 3.1.1 业务流程图（Mermaid）

```mermaid
flowchart TD
    PDF([扫描版 PDF 文件]) --> Entry{入口选择}

    Entry -->|Web 浏览器| WebUI["app.py<br/>Flask"]
    Entry -->|AI Agent 调用| MCP["mcp_server.py<br/>FastMCP"]
    Entry -->|脚本批量处理| Batch["pipeline.process_pdfs"]

    WebUI --> Session
    MCP --> Session
    Batch --> Session

    Session["data/session_id/<br/>会话目录"] --> S1

    S1["<b>★ Step 1</b><br/>pdf_metadata_extractor<br/>调 LLM 5~50 次<br/>输出 book_name / toc_start..end / content_start"]:::llm
    S2["<b>Step 2</b><br/>pdf_to_image<br/>不调 LLM<br/>目录页 → JPG 1500px"]:::nolm
    S3["<b>★ Step 3</b><br/>qwen_vl_extract<br/>调 LLM 每页 1~3 次<br/>JPG → CSV title,page_number"]:::llm
    S4["<b>★ Step 4</b><br/>determine_toc_levels<br/>调 LLM 每页 1~5 次<br/>首图 Few-shot → JSON + level"]:::llm
    S5["<b>Step 5</b><br/>content_postprocessor<br/>不调 LLM<br/>合并 + 归一化 level"]:::nolm
    S6["<b>Step 6</b><br/>pdf_generator<br/>不调 LLM<br/>pikepdf 写书签到 PDF"]:::nolm

    S1 -->|JSON 元数据| S2
    S2 -->|JPG 目录页| S3
    S3 -->|CSV title,page| S4
    S4 -->|带 level JSON| S5
    S5 -->|final JSON| S6
    S6 --> Done(["带书签 PDF<br/>浏览器下载 / MCP 返回路径"])

    classDef llm fill:#ffcccc,stroke:#cc0000,stroke-width:2px,color:#000
    classDef nolm fill:#cce5cc,stroke:#006600,stroke-width:1px,color:#000
```

**图例**：
- 🔴 红色框 = 调用 LLM 的步骤（共 3 个：Step 1 / 3 / 4）
- 🟢 绿色框 = 纯本地处理的步骤（共 3 个：Step 2 / 5 / 6）
- 实线箭头 = 数据/文件流转方向

**会话目录结构**（在 `data/<session_id>/` 下）：
```
input_pdf/         上传的 PDF + 初始 metadata JSON
mark/input_image/  Step2 渲染出的目录页 JPG（每页一张 ~1500px 长边）
raw_content/       Step3 CSV、Step4 *_merged.json
level_adjusted_content/   Step5 合并后的最终 JSON
output_pdf/        Step6 写回书签的成品 PDF
initial_data/      Step1 中间产物（拼接图、单页图、原始响应、偏移量日志）
```

### 3.2 两条入口

- **Web（app.py）**：浏览器拖 PDF 上传 → Flask 路由 `/upload` 落盘 → 前端逐脚本触发 `/run_script/<sid>/<idx>/<retry>` 拉进度（SSE `/stream_log` 推日志）。`SESSION_TIMEOUT=3000` 秒（单步超时上限）。
- **MCP（mcp_server.py）**：暴露 `generate_pdf_bookmarks(pdf_paths, output_dir)` 和 `check_llm_config()` 两个工具，让 Claude Desktop / Cherry Studio 等 AI Agent 直接批量处理。本地直接调 `process_pdfs()`，失败不互相影响。

### 3.3 LLM 配置管理

- `llm_config.py` 是唯一的配置解析器，优先级：**环境变量 > `static/llm_config.json`**。
- 三项配置：`api_key` / `base_url` / `model`，base_url 默认 `https://dashscope.aliyuncs.com/compatible-mode/v1`（阿里云百炼 OpenAI 兼容模式），model 默认 `qwen3.5-397b-a17b`（**注意：见 §5 的兼容性讨论**）。
- 配置文件中支持 `$ENV_VAR$` 占位符引用环境变量（如 `api_key: "$DASHSCOPE_API_KEY$"`）。
- Web 端可保存多套配置 + 切换 `active_id`，底层落到 `static/llm_config.json`。
- `pipeline.run_step` 在创建子进程前把当前配置写回环境变量（`AUTOCONTENTS_API_KEY/BASE_URL/MODEL`），防止子进程隔离丢配置。

---

## 4. 大模型调用点详查（核心）

> 所有脚本统一通过 OpenAI 兼容 SDK 调用（`from openai import AsyncOpenAI`），每处都加了 `extra_body={"enable_thinking": False}`，关闭思考模式以节省 token。

### 4.1 调用点总览

| # | 脚本 | 函数 | 触发时机 | 输入 | 输出 | 并发 | 单页重试 |
|---|------|------|----------|------|------|------|----------|
| ❶ | pdf_metadata_extractor | `extract_book_name` | 每本 1 次 | 封面 JPG（1000px 长边）+ 文件名 | 书名字符串 | 1（与其他 gather） | APIError 重试依赖 `max_retries=2` |
| ❷ | pdf_metadata_extractor | `extract_toc_info` | 每本 ~10~50 次 | 4 页横向拼图 + "哪些页是目录" Prompt | JSON `{toc_start, toc_end}` | 8（Semaphore） | 失败丢弃，整轮重扫 |
| ❸ | pdf_metadata_extractor | `resolve_conflict` | 每本 0~N 次（仅冲突页） | 单页 JPG + "是否目录" Prompt | JSON `{is_toc: bool}` | 8（Semaphore） | 错误丢弃 |
| ❹ | pdf_metadata_extractor | `calculate_offset` | 每本 5~10 次 | 单页 JPG（1500px）+ "印刷页码-物理页码" Prompt | 偏移量数字（或 Error） | 顺序（gather 内并发） | 不重试 |
| ❺ | qwen_vl_extract | `process_image_async` | **每张目录页 1~3 次** | 单页 JPG（1500px）+ 大段 Prompt | CSV(title,page_number) | 15（Semaphore） | `POST_PROCESS_RETRIES=2` |
| ❻ | determine_toc_levels | `process_first_page` | **每本 1 次**（首图） | 单页 JPG + 当前页 CSV + Prompt | CSV(title,page_number,level) | 串行 | `MAX_RETRIES=5` |
| ❼ | determine_toc_levels | `process_level_async` | **每张后续目录页 1~5 次** | 首图 + 首图结果（Few-shot）+ 当前图 + CSV + Prompt | CSV(title,page_number,level) | 15（Semaphore） | `MAX_RETRIES=5` |
| ❽ | app.py | `test_qwen_service` / `test_llm_service` | **仅手动点击测试** | 简单文本 Prompt | "正常" | 1 | 无 |

### 4.2 每个调用点的细节

#### ❶ 书名识别 `extract_book_name`
- 入口：`asyncio.gather` 中与 ❷❹ 并发启动。1 次调用。
- 输入：PDF 第 1 页缩到 1000px 长边 + 提示词"结合图片内容和原始文件名，识别并输出这本书的书名"。
- 输出：纯文本书名（去掉 `\/:*?"<>|`）。
- 失败返回 `""`，不会终止流程。

#### ❷ 目录范围扫描 `extract_toc_info`
- 这是**调用次数最不可预测**的环节。扫描策略：
  1. **滑动窗口**：从第 1 页开始，每 2 页一个 4 页宽窗口（如 1-4、3-6、5-8…），每个窗口并发调一次 LLM，统计每页"被判定为目录/非目录"的票数。
  2. **初始窗口**：前 20 页扫描；若未发现目录，每次往后扩 10 页，最多 5 次重试，总上限 100 页。
  3. **发现目录后**：继续往后扫，直到边界页被判为"非目录"才停。
  4. **冲突页**：对同时被多窗口"既判目录又判非目录"的页做单页投票（再调一次）。
- **调用次数估算**：
  - 乐观（目录在 1~20 页内）：约 10 个窗口 × 1 次 = **10 次**
  - 典型（目录在 20~40 页内）：约 20 个窗口 = **20 次**
  - 极端（目录拖到 100 页）：50 个窗口 + 多个边界重扫 = **60~80 次**
  - 冲突页投票一般 0~10 次，可忽略。
- 提示词要点："目录严格定义=能提取出多个标题-页码对"，"空白页不算目录"，"PDFNumber 以下方标注为准"，输出严格 JSON。
- 单次输入：4 页拼成一张横图（每页长边 1500px），底部加 `PDFNumber N` 标注；总 prompt ~250 字。

#### ❸ 冲突页单页投票 `resolve_conflict`
- 仅当某页同时被多个窗口判定为"是目录"和"非目录"时触发。
- 每页 1 次，提示词极简：纯文本 "这是物理页码 X 的图片，是否是目录？输出 `{is_toc: bool}`"。
- 通常几页，调用次数可忽略。

#### ❹ 正文偏移量计算 `calculate_offset`
- 目的：识别"印刷页码 = 物理页码 - 偏移量"，让书签跳转到正确印刷页（很多扫描版封面、序言占用了前 N 页）。
- 算法：随机抽 5 页（PDF 总页数的 20%~80% 区间），各调 1 次让 LLM 输出"印刷页码"，推得偏移量；众数若 < 4，则再随机抽 5 页不重叠的，合 10 个样本取众数。
- **典型 5~10 次**，1 次失败样本不影响结果（被忽略）。OCR 难度较高（要求识别页眉页脚的阿拉伯数字），错误率不低。

#### ❺ 目录条目提取 `process_image_async`（qwen_vl_extract）
- 每张目录页都要走这里，**并发 15**。
- 单次重试：`total_attempts = 1 + POST_PROCESS_RETRIES = 3`（初始 1 次 + CSV 校验失败后再来 2 次）。
- APIError 走指数退避（`2 ** attempt` 秒）。
- 提示词极长（约 1300 字符的 `PROMPT_TEXT` + `IMPORTANT_NOTE`），详细规定：
  - 输出 CSV：`title,page_number`，半角逗号
  - 忠于原文（含空格、繁简、`01` 前缀等）
  - 缺失页码条目要"向下/向上找最近项填充"
  - 中文标点、英文标点分场景
- 输入：单张目录页（1500px 长边 JPEG，base64 内联）。
- 输出：CSV 文本，脚本再用 `csv`/`validate_and_fix_csv_content`/`fix_null_page_numbers` 三道关本地校验+修正。
- **每张目录页成功路径：1 次调用**；遇到 CSV 列数错（全角逗号）、null 页码等：1~3 次。
- 这是**消耗 token 的绝对主力**。

#### ❻❼ 层级判定 `process_first_page` / `process_level_async`（determine_toc_levels）
- ❻ 串行处理第一张图：纯文本 Prompt + CSV + 单图 → CSV(title, page_number, level)，结果存入全局 `FIRST_PAGE_EXAMPLE` 作 Few-shot。
- ❼ 其余图片并发处理（15）：消息体包含**首图（base64）+ 首图结果（CSV 文本）+ 当前图 + 当前 CSV + Prompt**——也就是说**每张后续图片的请求都会带上第一张图片的 base64**。
- 单张重试：`MAX_RETRIES=5`，遇到 APIError/Timeout/CSV 解析失败都重试，指数退避 `2 ** attempt` 秒。
- `REQUEST_TIMEOUT=180s`。
- 提示词约 700 字符，要求：视觉特征（字号/字体/缩进）优先、节/子节关系不能同层、思考题是章下一级、不能丢任何行等。
- **成功路径：每张图 1 次**；失败/格式错：1~5 次。
- 后处理（不调 LLM）：扫所有 `*_merged.json`，把非首页的 `level` 都"提升"到与首页最高层级对齐（避免跨页时序号突然回到 1）。

### 4.3 单本书的 token 估算（以 20 页目录、Step1 20 次窗口为例）

| 阶段 | 调用次数 | 单次 prompt input tokens | 单次 output tokens |
|------|----------|------------------------|-------------------|
| 书名（封面 1000px） | 1 | 图 ~850 tok + 文 ~50 tok | ~10 |
| TOC 范围扫描 | 20 | 拼图 ~3400 tok + 文 ~250 tok | ~30 |
| 单页冲突投票 | 0~5 | 图 ~850 tok + 文 ~30 tok | ~10 |
| 偏移量 | 10 | 图 ~850 tok + 文 ~120 tok | ~5 |
| Step3 提取（20 页） | 20（成功路径） | 图 ~850 tok + 文 ~1300 tok | ~150 |
| Step4 层级首图 | 1 | 图 ~850 tok + 文 ~700 tok + CSV ~300 tok | ~150 |
| Step4 层级其余 19 页 | 19 | 2 图 ~1700 tok + 文 ~700 tok + 2 CSV ~600 tok | ~150 |
| **合计** | **~71 次** | **~95K input tok** | **~5.4K output tok** |

> 1500px 长边 JPEG 经 base64 后约 850 visual tokens（千问 VL 转换系数约 0.5 tok/px）。这只是成功路径估算，**实际重试会让 token 放大 1.3~3 倍**。

---

## 5. 钱从哪里来——成本与计费

### 5.1 默认配置 + 默认模型的"坑"

`llm_config.py` 里：
```python
DEFAULT_MODEL = "qwen3.5-397b-a17b"
```
`qwen3.5-397b-a17b` 实际上是 Qwen3.5 系列 **397B 总参数 / 17B 激活** 的 MoE 文本模型，**不是原生视觉模型**。然而本项目所有调用都走 `chat.completions.create` 并传入 `image_url`，正常情况下纯文本 MoE 模型接 image_url 会报"unsupported content type"或直接拒绝。

**实际可用且 README 推荐的视觉模型**：
- 阿里云百炼：`qwen-vl-plus` / `qwen3-vl-plus`
- README 的 MCP 配置示例里写的是 `qwen3.7-plus`（疑似 OCR 错误，实际并不存在该 SKU），猜测作者想表达 `qwen3-vl-plus`。

### 5.2 阿里云百炼模型价格（人民币原价，不含优惠，2025~2026 年）

| 模型 | 输入（元 / 百万 tok） | 输出（元 / 百万 tok） | 备注 |
|------|---------------------|---------------------|------|
| **qwen-vl-plus** | 0.8 | 2.0 | 当前主力推荐 |
| **qwen3-vl-plus** | 1.0（≤32k） | 10.0 | 上下文 ≤32k；>32k 时 1.5/15 |
| qwen3.5-397b-a17b | 1.2（≤128k） | 7.2 | **纯文本，不能跑本项目** |

> 国际站/部分第三方目录的美元价（$0.20/$1.60 等）与官方人民币价换算后存在差异，请以百炼控制台实际开票为准。

### 5.3 单本 PDF 的成本估算（典型 20 页目录）

按 **qwen3-vl-plus**（最常见的实际选择，¥1/¥10）：

```
输入： 95,000  tok × ¥1/1M  ≈ ¥0.095
输出：  5,400  tok × ¥10/1M ≈ ¥0.054
单次成功路径合计：≈ ¥0.15 / 本
```

按 **qwen-vl-plus**（更便宜的方案，¥0.8/¥2）：

```
输入： 95,000 tok × ¥0.8/1M ≈ ¥0.076
输出：  5,400 tok × ¥2/1M  ≈ ¥0.011
合计：≈ ¥0.087 / 本（约 8 分钱）
```

**全失败 / 全重试**的最坏情况（约 3~5 倍放大）：¥0.3 ~ ¥0.5 / 本。

按 100 本 PDF 批量处理：qwen-vl-plus 约 **¥8~30**；qwen3-vl-plus 约 **¥15~75**。

### 5.4 节省成本的几条建议

1. **用 qwen-vl-plus 而不是 qwen3-vl-plus**：输出便宜 5 倍，本项目输出仅几千 token，输入单价差 0.2 元，效果差异对本任务（CSV 抽取 + 层级判定）影响不大。
2. **修默认模型**：把 `llm_config.py` 里 `DEFAULT_MODEL = "qwen3.5-397b-a17b"` 改成 `"qwen-vl-plus"`，否则首次启动报错。
3. **降低单图分辨率**：`MAX_IMAGE_DIMENSION = 1500` 是当前值，可下探到 1200（视觉 token 数线性下降，效果对小字号印刷体稍差）。
4. **Few-shot 优化**：`determine_toc_levels` 每张后续图都带首图 base64，一张 850 visual token × N 次是最大头。若首图特别复杂，可考虑把首图上传 OSS、用 image_url 引用而非内联 base64（部分平台对 OSS 链接有缓存命中价）。
5. **冲突页阈值**：当前"单页被多窗口冲突"时再调一次。若觉得不必要，可在 `extract_toc_info` 里改成"直接信任滑动窗口的多数票"以省去 ❸ 的调用。

---

## 6. 各脚本的"非 LLM"业务逻辑（速览）

| 脚本 | 关键逻辑 |
|------|---------|
| `pdf_to_image.py` | `fitz.Matrix(zoom)` 把指定页码范围渲染成 1500px 长边 JPG；不调 LLM |
| `content_postprocessor.py` | 合并所有 `*_merged.json`，对 `level` 做归一化（最小值变 1），写 `_final.json` |
| `pdf_generator.py` | 用 `pikepdf` 构建 `OutlineItem` 树：当前 level 1/2/3/4+ 各自挂到对应父节点；硬编码在顶部插入"目录"条目（page = toc_start）；写元数据 `Creator/Producer = autoContents` |
| `contents_editor/extract.py` | 用 PyMuPDF `doc.get_toc()` 把已有书签导出成 CSV（BOM UTF-8），供用户手工编辑 |
| `contents_editor/merge.py` | 把编辑后的 CSV 用 `doc.set_toc()` 写回 PDF（独立工具，与 LLM 流水线无关） |

---

## 7. 已知"奇怪"的小细节

- `.env` 里仍有 `LEVEL_ADJUSTER_*` 三个变量，但 `mainprogress/` 里已无 `level_adjuster.py`，脚本被 `determine_toc_levels.py` 取代；属于历史遗留。
- `pipeline.py` 的 `DATA_FOLDERS` 仍包含 `merged_content`，但流水线已不产生它（直接由 `raw_content` 进 `level_adjusted_content`）。
- 流水线把每个 step 跑成**子进程**（`subprocess.run([sys.executable, ...])`），目的是隔离环境和重置全局状态（VL 客户端、图片缓存）。代价：每步要重新读 .env / 重新初始化 OpenAI 客户端，约 1~2 秒额外开销。
- `web_search` 默认 base URL 是 `dashscope.aliyuncs.com/compatible-mode/v1`——这是兼容 OpenAI 协议的 endpoint，意味着只要用户填入**任何兼容 OpenAI 的服务**（Azure OpenAI、自部署 vLLM、其他国产云）的 base_url + model + api_key 都能跑通。Web 前端的"模型服务测试"按钮即测任意 base_url/model 是否可用。
- 所有 LLM 原始响应都被落盘到 `input_pdf/initial_data/`（拼接图、单页图、原始响应 JSON、偏移量日志），便于排查；占空间较大，处理百本 PDF 后可能产生 GB 级中间产物，目前没有自动清理。

---

## 8. 一句话总结

**autoContents = "目录页 OCR 流水线"**：
1. 用 VL 模型把封面、目录页、文字页各扫一遍，定位目录范围；
2. 用 VL 模型逐页把目录页读成 CSV；
3. 用 VL 模型（带 Few-shot）逐页判定每条目录的层级；
4. 本地代码合并、归一、写书签。

**全程仅依赖一个 OpenAI 兼容的视觉 LLM**，推荐 `qwen-vl-plus`（¥0.8/¥2 每百万 tok），单本约 **8 分钱**，百本约 **¥10**。