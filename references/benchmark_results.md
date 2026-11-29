# 本地实测基准报告（Benchmark Results）

> **重要声明**：以下全部指标来自本地公开论文与合成测试夹具的实测复跑（`scripts/selftest.py` 与 `scripts/benchmark_compare.py`），**不是平台正式案例的答案或成绩**。

## 1. 公开论文大纲、章节树、缩写与局限性线索提取实测（`weekly-skill/notes 4.0.0`，0 次模型请求）

复现命令：`python3 scripts/benchmark_compare.py --runs 3 --baseline <PDF>`（Windows / Python 3.12 / PyMuPDF）

| 样本 | 来源 / 版本 / SHA256 前 8 位 | 页数 | 提取耗时 `median (min–max, n=3)` | 还原章节数 | 干净正文段 / 残余 `<20` 字无标点段 | 题注 | 自动缩写 | 候选局限线索 | 告警 |
|-|-|-|-|-|-|-|-|-|-|
| `NatCommun 2020 circKcnt2` | Nature Communications 2020 (`s41467-020-16952-x`), `sha256:ce4bab9f` | 14 | **1.534 s** (`1.448–1.579 s`) | **9**（Title→Results→Discussion→Methods→Data→Refs→Ack→Auth→Competing） | **191 / 4**（过滤 412 个图内标签） | **7 / 7** | **21** | **1**（Discussion） | 无 |
| `Attention Is All You Need` | arXiv `1706.03762` (15p 版), `sha256:7e7171bc` | 15 | **1.439 s** (`1.433–1.502 s`) | **24**（含 3.2.1/3.2.2/5.1–5.4/6.1–6.3 多级章节） | **160 / 43**（过滤 89 个图内标签） | **10** | 1 | **1** | `unreadable_page` |

## 2. 19 项回归与对抗核验测试（`scripts/selftest.py`）

运行 `python3 scripts/selftest.py`（零二进制依赖），**19/19 项全通过**：
1. Markdown 章节树、缩写首字母对齐裁剪（`NuRD`）、过滤行内 `Fig. 2d).` 与裸 `Fig. 4`、无 `however` 局限性噪声；
2. 12 pt 窄栏缝双栏 PDF + 28 pt 首字下沉字母 `I` 回收；
3. `search_source.py` 分页续读（返回 `total_blocks`、`total_chars`、`truncated`、`next_anchor`，支持 `--start-anchor` 续读）与关键词检索；
4. 对抗拦截：缺失 `paper_card` 必填字段（`missing_card_field`，rc=1）；
5. 对抗拦截：章节摘要顺序违背原文顺序（`section_order_mismatch`，rc=1）；
6. 对抗拦截：错页码/假锚点（`page_mismatch`，rc=1）；
7. 对抗拦截：篡改引文实词（`quote_mismatch`，rc=1）；
8. 对抗拦截：子串数值陷阱 `5 mg/kg → 15 mg/kg`（`number_unsupported`，rc=1）；
9. 对抗拦截：跨 `aliases` 重复知识点条目（`duplicate_knowledge_point`，rc=1）；
10. 对抗拦截：主要正文章节覆盖率不足 `< 80%`（`insufficient_section_coverage`，rc=1）；
11. 对抗拦截：摘要正文编造数字（`summary` 写 `87.3%` 而原文块为 `42.5%`，即使引文逐字正确亦触发 `summary_number_unsupported`，rc=1）；
12. 生物标识符防误报：摘要中含 `C57BL/6`、`293T` 等品系/细胞系名不触发 `summary_number_unsupported` 假阳性；
13. 诚实状态机：未传 `--qa` 时 `finalize` 严格停留 `partial`，绝不虚称已通过 QA；
14. 全链路有效笔记通过 `verify_notes --strict` → 自动收敛 `success` → `result.json` 的 `evidence` 含 `knowledge_points` 证据且条数与 `qa_report` 一致 → `validate` 通过；
15. 契约空值强拦截：字典式契约含 `notes` 字段且为 `null` 时，`validate` 无论 `status` 均报 `valid: false`（rc=1）；
16. 声明 `uncertainty` 不阻断 `success`：QA 全过且存在诚实不确定项声明时，`status` 收敛为 `success`，并在 `status_reason` 中写明不确定项条数；
17. 纯文本 `.txt`（无 `#` 号）通过 `HEADING_RE` 还原章节树；
18. 加密 PDF（AES-256 密码保护）平稳返回退出码 `2` 并落盘 `quality.json`（`fatal: "encrypted"`），零未捕获异常。

## 3. 同论文、同解析、同预算可复跑确定性对照实验（`benchmark_compare.py --runs 3 --baseline`）

> 全部数字均由 `scripts/benchmark_compare.py --runs 3 --baseline` 与 `scripts/selftest.py` 在本地公开论文上直接跑出（同一 PyMuPDF 后端、同一 6,000 字符/次预算；**非平台正式案例**）：

| 评测指标 | 原始 PyMuPDF / 无护栏基线 | `weekly-skill/notes 4.0.0` | 实测增益 |
|-|-|-|-|
| `paper.pdf` `Results` 节覆盖率（6,000 字符预算/次，总 36,298 字） | 11.41%（单次截断，无续读提示） | **100%**（7 轮 `--start-anchor` 分页读全） | **+88.59 pp** |
| `paper.pdf` `<20` 字无句末标点碎片块数（原始 `fitz` 块 vs 正文段） | 728 块（总 958 原始块） | **4 块**（总 191 正文段） | **-99.5% 碎片** |
| `attn.pdf` `<20` 字无句末标点碎片块数（原始 `fitz` 块 vs 正文段） | 307 块（总 519 原始块） | **43 块**（总 160 正文段） | **-86.0% 碎片** |
| 8 类对抗篡改/缺漏拦截率（引文篡改、数值篡改、摘要编造数字、错页码、缺字段、章节乱序、覆盖率不足、别名重复） | 0 / 8（0%） | **8 / 8（100%，`verify_notes --strict` 全部 rc=1）** | **+100 pp** |
