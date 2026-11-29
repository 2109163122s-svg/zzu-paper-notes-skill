# 字段字典、锚点格式与人机判定边界（Field Dictionary）

## 1. 论文卡片 6 大标准字段（`paper_card`）

每项均采用统一对象结构 `{"summary": "...", "conditions": "...", "evidence": [{"anchor": "pN-bM", "page": N, "quote": "..."}]}`，便于跨论文并排比较：

| 字段键 | 含义与必填内容 | 未报告时的处置 |
|-|-|-|
| `research_question` | 本文要解决的核心科学问题与研究空白 | 极少缺失；若缺失列入 `not_reported` |
| `data_and_cohort` | 数据集名称、样本量（`n`）、物种/队列来源与筛选条件 | 列入 `not_reported`，禁止编造样本量 |
| `methods_and_conditions` | 核心方法、模型/实验协议及**使结论成立的前提条件**（剂量、温度、超参、对照组） | 写清已报告条件，缺失条件列入 `not_reported` |
| `key_findings` | 主要定量/定性发现，必须保留精确数字、单位、显著性水平与图表编号 | 不得模糊概括替代关键数值 |
| `conclusions` | 作者基于证据给出的核心结论与贡献边界 | 与发现区分开，不过度外推 |
| `limitations` | 作者明确提及的局限性、未验证假设、适用边界与未来工作 | 若原文未讨论局限性，显式写入 `not_reported` |

## 2. 章节对齐摘要（`section_summaries[]`）
按论文原生章节顺序排列，每项包含：`section`（与 `outline.json` 中 `sections[].title` 对齐）、`summary`、`transition`（与上一节/下一节的论证承接关系）、`evidence[]`。

## 3. 可检索知识点清单（`knowledge_points[]`）
每条包含：`canonical_name`（唯一规范名，机器校验去重）、`aliases[]`（缩写与同义表述）、`category`（`concept|variable|method|finding`）、`definition`、`evidence[]`。

## 4. 原文锚点格式
统一四元组：`{"anchor": "pN-bM", "page": N, "section": "...", "quote": "原文逐字片段"}`，其中 `N` 为 1-based PDF 物理页码，`pN-bM` 与 `outline.json` 的 `blocks[].anchor` 精确对应。

## 5. 机器判定 vs 人工确认边界
- **可由机器确定性判定**（`verify_notes.py`）：章节名、顺序与 ≥80% 主章节覆盖率是否忠于原文、6 大卡片字段是否齐全、锚点与页码是否存在且一致、引文是否逐字匹配且无数字篡改/编造、**`summary` / `conditions` 中出现的数值是否均能在同一字段的 `evidence[]` 原文块中溯源**、跨别名知识点是否重复、是否存在 `TODO`/`TBD` 占位符。
- **需人工确认**（列入 `uncertainty`）：OCR 低置信度页、纯图片中的未提取表格/公式数值、论文未显式写出但隐含的实验前提假设、跨图表潜在矛盾。
