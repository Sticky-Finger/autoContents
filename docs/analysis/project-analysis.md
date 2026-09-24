# autoContents 项目解析文档

> 本文梳理业务的业务逻辑、流水线结构、以及**大模型调用的成本**。最新重构已把目录定位的 LLM 调用从 30-50 次降到 5 次。

---

## 1. 项目定位

**autoContents = "扫描版 PDF 的目录 OCR 流水线"**。

- **输入**：自带目录页的扫描版 PDF（中文/英文均可）
- **输出**：在原 PDF 上追加**可跳转书签**的副本
- **核心约束**：依赖目录页存在。无目录页的 PDF 工具无法凭空生成

---

## 2. 业务域划分

按职责切三块：

| 业务域 | 角色 |
|--------|------|
| 入口层 | Web 浏览器 / AI Agent / 批量脚本 |
| 处理流水线 | 6 步顺序处理，串起"找目录 → 抽条目 → 定层级 → 写书签" |
| 配置管理 | 多套 LLM 配置切换（API key / base_url / model） |

会话之间数据隔离：每个上传创建一个独立工作目录，6 步在同一个工作目录里接力落盘与读盘。

---

## 3. 业务逻辑全景

### 3.1 总体流水线（Mermaid）

```mermaid
flowchart LR
    PDF([扫描版 PDF]) --> Entry{入口}

    Entry -->|Web 浏览器| WebUI["Web UI<br/>浏览器拖拽上传"]
    Entry -->|AI Agent| MCP["MCP 工具"]
    Entry -->|批量脚本| Batch["批量处理入口"]

    WebUI --> Session
    MCP --> Session
    Batch --> Session

    subgraph Session["会话工作目录"]
        direction TB
        S1["Step 1<br/>识别书名 + 定位目录范围<br/>★ 调 LLM（≤5 次）"]:::llm
        S2["Step 2<br/>目录页 → 图片"]:::nolm
        S3["Step 3<br/>图片 → 目录条目 CSV<br/>★ 调 LLM（每页 1 次）"]:::llm
        S4["Step 4<br/>CSV + 图片 → 带层级 JSON<br/>★ 调 LLM（首图 Few-shot）"]:::llm
        S5["Step 5<br/>合并 + 层级归一"]:::nolm
        S6["Step 6<br/>写书签到 PDF"]:::nolm

        S1 --> S2 --> S3 --> S4 --> S5 --> S6
    end

    S6 --> Done(["带书签 PDF"])

    classDef llm fill:#ffcccc,stroke:#cc0000,stroke-width:2px,color:#000
    classDef nolm fill:#cce5cc,stroke:#006600,stroke-width:1px,color:#000
```

**图例**：🔴 调 LLM 的步骤 ｜ 🟢 纯本地处理

---

### 3.2 目录内容扫描（细化业务流）

Step 3 / 4 / 5 是核心工作。本节展开成单页级别的流程图：

```mermaid
flowchart TB
    Start([Step 1 输出：<br/>toc_start, toc_end]) --> Render["Step 2：渲染<br/>目录页 → JPG<br/>（1500px 长边）"]

    Render --> LoopStart{目录页遍历}

    LoopStart -->|每页一张|Extract["Step 3：抽取<br/>JPG + Prompt → VL<br/>→ CSV(title, page_number)"]

    Extract --> Validate{"CSV 校验<br/>2 列？"}
    Validate -->|否|Retry1["重试<br/>最多 2 次"]
    Retry1 --> Extract
    Validate -->|是|FirstPass[/首页 Few-shot 锚定<br/>结果存入全局/]

    FirstPass --> LoopNext{其他页?}

    LoopNext -->|是|Level["Step 4：定层级<br/>首图 + 首图结果（Few-shot）<br/>+ 当前图 + 当前 CSV → VL<br/>→ CSV(title, page_number, level)"]
    Level --> ValidateL{"格式 + 层级<br/>校验"}
    ValidateL -->|否|Retry2["重试<br/>最多 5 次"]
    Retry2 --> Level
    ValidateL -->|是|LoopNext

    LoopNext -->|否|Merge["Step 5：合并<br/>所有页结果<br/>→ 单一 final JSON"]

    Merge --> Norm["层级归一<br/>最小值对齐到 1"]
    Norm --> Out([Step 6 接手])

    style Extract fill:#ffcccc,stroke:#cc0000,color:#000
    style Level fill:#ffcccc,stroke:#cc0000,color:#000
    style Retry1 fill:#fff4cc,stroke:#cc9900,color:#000
    style Retry2 fill:#fff4cc,stroke:#cc9900,color:#000
```

**关键业务要点**：

- Step 3 每张目录页都从零问 LLM；首页结果被**单独保存**作为 Step 4 的 Few-shot 锚
- Step 4 除了当前图外，**每张图都要带首页 base64 + 首页结果**进入 prompt（用一次首页"教"模型学这本书的层级约定）
- Step 3 校验失败的常见原因：全角逗号导致多列、null 页码（会被本地填充）
- Step 4 校验失败常见原因：层级跳跃（强制收窄为相邻层）、CSV 解析错
- Step 5 的"层级归一"防止多页目录时层级数字"重置"（如首页说层级 2，下一页突然出现层级 1）

---

### 3.3 两条入口

| 入口 | 触发方式 | 进度反馈 | 适用场景 |
|------|----------|----------|----------|
| Web UI | 浏览器拖 PDF 上传 | 实时进度条 + SSE 日志 | 单本人工处理 |
| MCP | AI Agent 调用工具 | 同步返回路径 | 批量/自动化 |
| 批量脚本 | 直接调处理入口 | 单本串行，失败不互影响 | 离线批量 |

---

### 3.4 LLM 配置管理

- **配置项**：`api_key` / `base_url` / `model` 三件套
- **优先级**：环境变量 > 持久化配置文件
- **多套支持**：Web UI 可保存多套配置并切换
- **兼容协议**：默认走 OpenAI 兼容协议，因此 Azure OpenAI / 自部署 vLLM / 其他国产云只要填对应 base_url + model + api_key 都能用

---

## 4. 大模型调用的成本

### 4.1 默认模型的坑

默认配置指向一个**纯文本 MoE 模型**（千问 3.5 397B/17B 激活），不是原生视觉模型。本项目所有调用都传图片，纯文本模型会拒绝。

**实际可用的视觉模型**：

- 阿里云百炼：`qwen-vl-plus`（推荐，便宜）/ `qwen3-vl-plus`（更强但贵）
- README 提到的 `qwen3.7-plus` 实际不存在，疑似 OCR 错误，应是 `qwen3-vl-plus`

### 4.2 阿里云百炼模型价格

| 模型 | 输入（¥/M tok） | 输出（¥/M tok） | 备注 |
|------|----------------|----------------|------|
| qwen-vl-plus | 0.8 | 2.0 | **推荐**：输出便宜 5 倍 |
| qwen3-vl-plus | 1.0 | 10.0 | 上下文 ≤32k；>32k 时 1.5/15 |

### 4.3 单本 PDF 成本估算（典型 20 页目录）

```
成功路径：约 0.08 元/本（qwen-vl-plus）或 0.15 元/本（qwen3-vl-plus）
最坏情况（全失败/全重试）：约 0.3-0.5 元/本
批量 100 本：qwen-vl-plus 约 8-30 元；qwen3-vl-plus 约 15-75 元
```

---

## 5. 节省成本的几条建议

1. **优先 qwen-vl-plus**：输出便宜 5 倍，本项目输出只有几千 token，输出价差占大头
2. **修默认模型**：默认指向纯文本模型会让新用户首跑报错
3. **降低单图分辨率**：当前 1500px 可下探到 1200px（视觉 token 数线性下降，代价是极小字号印刷体识别率略降）
4. **Few-shot 优化**：Step 4 每张后续图都带首页 base64；若首页特别复杂，可考虑把首页上传 OSS、用 URL 引用（部分平台对 OSS 链接有缓存命中价）

---

## 6. 一句话总结

**autoContents = "目录页 OCR 流水线"**：

1. 用 VL 模型定位目录范围（≤5 次调用）
2. 渲染目录页为图片
3. 每页调 VL 抽取条目（CSV）
4. 每页带 Few-shot 调 VL 定层级
5. 本地合并、归一、写书签

**全程仅依赖一个 OpenAI 兼容的视觉 LLM**，推荐 `qwen-vl-plus`，单本约 8 分钱。