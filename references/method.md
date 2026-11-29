# 方法与边界对比（Evidence-Anchored Structured Paper Notes）

## 1. 解决科研文献总结与笔记的四个核心痛点

| 痛点 | 基础 Agent 常见失败 | 本 Skill 的确定性方案 |
|-|-|-|
| **对得上** | 脱离原文章节套用死板摘要模板，丢失论证承接 | `extract_outline.py` 先提取原论文真实章节树与图注；`verify_notes.py` 强制校验 `section_summaries` 的章节名与原文章节顺序一致 |
| **留得住** | 只泛泛总结结论，丢掉样本量、剂量、前提条件与局限性 | 统一 6 字段论文卡片（`paper_card`）强制覆盖数据队列、方法前提条件与局限性；`extract_outline.py` 自动扫描 `limitation_cues` 提醒 Agent 不遗漏局限段 |
| **找得回** | 只给笼统出处（如“方法部分”），甚至编造页码或改写数字 | 每条笔记携带四元组锚点 `{anchor, page, section, quote}`；`verify_notes.py` 用真滑窗 `ratio()` + 实词覆盖 + 独立数字 token `Counter` 精确比对，拦截 `5→15` 篡改与编造数字 |
| **用得上** | 输出一大段不可检索的纯文本，换篇论文无法并排对比 | 同时交付带 YAML frontmatter 的 `notes.md` 与机器可检索的 `notes.json`（含去重后的 `knowledge_points` 与缩写映射），支持跨论文横向对比与二次写作 |

## 2. 相对通用摘要方案的边界对比
- **对比通用“一键总结 PDF”工具**：通用工具只给压缩大意、无章节顺序约束、无独立数字与引文反幻觉核验、容易把多栏正文读串行；本 Skill 在 1.5 秒内以 0 次模型请求完成 12 pt 窄栏双栏提取与大纲简报，再通过 6 维确定性核验保证每条笔记可回溯。
- **已知边界**：纯图片中的实验表格/曲线数值若无文本层无法由脚本直接读取，将通过 `unreadable_page` 告警与 `flagged_pages/page_N.png` 渲染交由视觉或人工核实，不臆测补齐。
