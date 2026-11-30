---
name: weekly-skill
description: Section-aligned scientific literature summarization and structured note-taking skill with deterministic 6-dimension anchor verification. Use whenever a task requires turning a research paper (PDF, Markdown, or text) into reusable paper cards, section-by-section summaries preserving original argument flow, deduplicated knowledge points, explicit limitations/conditions, and verbatim block-anchored evidence.
---

# 文献总结与结构化笔记 Skill（Evidence-Anchored Structured Paper Notes）

本 Skill 围绕科研阅读中**对得上、留得住、找得回、用得上**四个核心要求，把大模型总结包裹在确定性结构提取与 7 维反幻觉核验护栏之中：
1. **原文章节骨架提取**（`extract_outline.py`，0 次模型请求）：支持 12 pt 窄栏缝双栏 PDF（零跨栏交错、首字下沉回收、多行标题合并、图内标签过滤、`ONLINE METHODS` 防吞并、扫描页 OCR/PNG 渲染、加密 PDF 安全退出码 `2`）与 Markdown/TXT，产出 `outline.json`（含 `[pN-bM]` 锚点、章节树、图注、缩写词表、候选局限性线索）与精简的 `reading_brief.md`。
2. **按节精准分页阅读**（`search_source.py`）：按章节名、关键词或锚点定向读取原文，显式返回 `truncated` 与 `next_anchor` 支持 `--start-anchor` 续读，避免长章节被静默截断。
3. **7 维确定性笔记核验**（`verify_notes.py`）：强制校验**原文章节顺序与 ≥80% 覆盖率对齐、论文卡片 6 大必填字段完整性、锚点与页码一致性、精确滑窗引文与双向独立数字 token 保真、摘要/条件正文数字溯源（防 `summary` 编造数值）、跨别名知识点去重、占位符清零**。
4. **可复用多格式交付与诚实状态机**（`make_result.py`）：第 1 步先写 `partial` 骨架防超时；`finalize` 渲染 `notes.md`、`notes.json`、`qa_report.json` 与符合 `/input/case.json` 全部 `output_contract` 字段的 `/app/output/result.json`（**未跑 `--qa` 严禁升级为 `success`**）；`validate` 与 `status` 解绑，严格拦截任何未申报的 `null` 必填字段。

## 路径与预算原则（64 请求 / 900 秒 / 16384 token）

- Skill 目录：`SKILL_DIR=${SKILL_DIR:-/skills/weekly-skill}`
- 输入目录：`/input/case.json`、`/input/task.md` 及实际论文文件（**以实际文件内容为事实依据**）
- 工作目录：`/app/work`；最终输出目录：`/app/output`
- **先落盘、再完善**：第 1 步即落盘 `status: "partial"` 骨架。
- **诚实声明**：论文未报告的卡片字段写进 `not_reported[]`；前提条件/局限性必须独立成字段；原文矛盾写进 `conflicts[]`；扫描模糊或无法确认的项写进 `uncertainty[]`。

## 7 步执行流程

### 第 1 步：读取任务边界并初始化骨架（预算 ≤ 4 次请求）
```bash
SKILL_DIR=${SKILL_DIR:-/skills/weekly-skill}
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/extract_outline.py" --probe > /app/work/env_probe.json
python3 "$SKILL_DIR/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
```
读取 `/input/task.md` 与 `/input/case.json`，确认 `case_id`、输入文件、`output_contract` 字段与任何特殊格式约束。

### 第 2 步：确定性提取大纲与阅读简报（预算 ≤ 3 次请求）
```bash
python3 "$SKILL_DIR/scripts/extract_outline.py" <INPUT_FILE> --out /app/work/outline
```
读取 `/app/work/outline/reading_brief.md` 与 `quality.json`，掌握论文原生的章节骨架、图表题注、缩写词表及候选局限性线索。

### 第 3 步：按原文章节顺序定向精读（预算 ≤ 16 次请求）
逐节调用 `search_source.py` 读取核心章节（如 Abstract / Introduction / Methods / Results / Discussion / Conclusion）。**务必检查返回 JSON 中的 `truncated` 与 `next_anchor`**：若 `truncated: true`，继续传入 `--start-anchor <next_anchor>`（或调大 `--max-chars`）翻页读完该章节，避免长章节后半段被静默遗漏：
```bash
python3 "$SKILL_DIR/scripts/search_source.py" section /app/work/outline/outline.json --name "Results" --max-chars 6000
python3 "$SKILL_DIR/scripts/search_source.py" section /app/work/outline/outline.json --name "Results" --max-chars 6000 --start-anchor p5-b12
python3 "$SKILL_DIR/scripts/search_source.py" search /app/work/outline/outline.json --q "limitation"
python3 "$SKILL_DIR/scripts/search_source.py" get /app/work/outline/outline.json p2-b1 p4-b5 --window 1
```

### 第 4 步：起草结构化笔记 `/app/work/notes.json`（预算 ≤ 16 次请求）
严格按 `references/field_dictionary.md` 写出 `/app/work/notes.json`，包含：
- `paper_card`：6 大字段（`research_question`、`data_and_cohort`、`methods_and_conditions`、`key_findings`、`conclusions`、`limitations`），每项携带精确 `evidence: [{"anchor": "pN-bM", "page": N, "quote": "原文逐字片段"}]`；
  - **三条词边界与语义铁律（①②由 `verify_notes.py` 脚本强制拦截，③由执行者核对）**：
    1. **完整词与数值边界**：`quote` 必须引用完整单词与科学数值，严禁截断词首尾或数字前缀（例如不得从 `"15 mg"` 或 `"0.5 mg"` 截取 `"5 mg"`）；
    2. **比较符方向一致**：严禁翻转或修改统计比较符（例如原文 `p < 0.05` 不得在笔记中写成 `p > 0.05`）；
    3. **表格脚注与行归属**：引用表格数值时必须核对原始脚注编号与对应行/列（`table / row / column / value` 四者一致）。
- `section_summaries`：按论文原有章节顺序逐节提炼目的/方法/结果/承接关系（`transition`），并挂原文锚点；
- `knowledge_points`：去重后的核心概念/变量/方法条目（`canonical_name`、`aliases`、`definition`、`evidence`）；
- `not_reported`、`uncertainty`、`conflicts`。

### 第 5 步：7 维确定性反幻觉核验（预算 ≤ 10 次请求，最多回炉 2 轮）
```bash
python3 "$SKILL_DIR/scripts/verify_notes.py" /app/work/outline/outline.json /app/work/notes.json \
  --out /app/work/qa_report.json --strict
```
注意：**每个写进 `summary` / `conditions` 的数值，都必须在同一字段的 `evidence[]` 所引原文块中逐字出现**。若返回退出码 1，根据 `qa_report.json` 中的 `errors[]`（`missing_card_field` / `unmatched_section` / `section_order_mismatch` / `insufficient_section_coverage` / `missing_anchor` / `page_mismatch` / `quote_mismatch` / `number_unsupported` / `summary_number_unsupported` / `duplicate_knowledge_point` / `placeholder_found`）回查原文并修正 `/app/work/notes.json`，重跑至全部通过。

### 第 6 步：生成 `notes.md`、`notes.json` 与 `/app/output/result.json` 并校验（预算 ≤ 4 次请求）
```bash
python3 "$SKILL_DIR/scripts/make_result.py" finalize \
  --case /input/case.json \
  --outline /app/work/outline/outline.json \
  --notes /app/work/notes.json \
  --qa /app/work/qa_report.json \
  --answers /app/work/answers.json \
  --out /app/output/result.json

python3 "$SKILL_DIR/scripts/make_result.py" validate \
  --case /input/case.json --result /app/output/result.json
```
若 `/input/case.json` 包含自定义 `output_contract` 字段，请在 `/app/work/answers.json` 中填充，或确认原文未报告时列入 `not_reported`。

### 第 7 步：交付前自查清单
- `/app/output/result.json` 合法 JSON，含 `case_id`、全部 `output_contract` 字段（未知键按类型兜底并记入 `unanswered_parts[]`）以及 `artifacts[]` 清单，`validate` 返回 `valid: true`；
- `verification.checks[].status` 四态取值图例：`pass`（通过）、`warn`（有疑点但不阻断，已在 `uncertainty` 留痕）、`fail`（硬错误阻断）、`skipped`（前置条件缺失，非本项失败）；
- `notes.md` 与 `notes.json` 章节顺序与原论文一致，全部关键笔记附 `[pN-bM]` 锚点；
- `qa_report.json` 通过 7 维核验，或已将未确认项诚实记录于 `uncertainty` 与 `status: "partial"`。

## 参考文档与最小示例
- 字段字典与机器/人工判定边界：`references/field_dictionary.md`
- 方法原理与边界对比：`references/method.md`
- 异常识别与处置手册：`references/failure_modes.md`
- 本地公开论文实测基准：`references/benchmark_results.md`
- 最小调用示例（示意输出）：`examples/minimal_example.md`、`examples/result.example.json`
