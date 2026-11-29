# 最小调用示例（示意输出，非正式案例结果）

> **声明**：以下输入、命令与输出均为**虚构的最小示意示例**，仅用于演示接口与完整调用流程，不代表平台任何正式测试案例或成绩。

## 1. 示意输入

- `/input/case.json`：
```json
{
  "case_id": "demo-notes-001",
  "input_file": "/input/demo_paper.md",
  "output_contract": {"paper_card": "dict", "section_summaries": "list", "knowledge_points": "list", "qa": "dict"}
}
```

## 2. 调用命令

```bash
SKILL=/skills/weekly-skill

python3 "$SKILL/scripts/make_result.py" init --case /input/case.json --out /app/output/result.json
python3 "$SKILL/scripts/extract_outline.py" /input/demo_paper.md --out /app/work/outline
python3 "$SKILL/scripts/search_source.py" section /app/work/outline/outline.json --name "Methods" --max-chars 6000
# If truncated==true, continue with: --start-anchor <next_anchor>
# (Agent drafts /app/work/notes.json following references/field_dictionary.md)
python3 "$SKILL/scripts/verify_notes.py" /app/work/outline/outline.json /app/work/notes.json \
  --out /app/work/qa_report.json --strict
python3 "$SKILL/scripts/make_result.py" finalize --case /input/case.json \
  --outline /app/work/outline/outline.json --notes /app/work/notes.json \
  --qa /app/work/qa_report.json --out /app/output/result.json
python3 "$SKILL/scripts/make_result.py" validate --case /input/case.json --result /app/output/result.json
```

## 3. 示意输出（`/app/output/notes.md` 节选，非正式案例结果）

```markdown
| 字段 | 内容 | 原文锚点 |
|-|-|-|
| **研究问题** | 研究 ILC3 如何调控肠道炎症稳态。 | `p1-b2`(p.1) |
| **方法与前提条件** | 在 5 mg/kg 剂量条件下开展对照干预实验（n = 12）。 | `p1-b4`(p.1) |
| **主要发现与数值** | 干预使结肠炎评分降低 42.5%。 | `p1-b6`(p.1) |
| **局限与适用边界** | *未报告 / not_reported*（若原文未明确陈述局限性，严禁自行编造“样本量小”等套话，须列入 `not_reported`；若原文明确陈述，则逐字挂锚点引用） | — |
```
