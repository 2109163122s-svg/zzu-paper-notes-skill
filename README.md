# 阅读10｜文献总结与结构化笔记 Skill（weekly-skill）

面向科研论文结构化笔记、章节对齐摘要与证据回链核验的 Agent Skill，适用于玻尔产品周赛「阅读10｜文献总结与结构化笔记」（`product-arena-06-6d8cf72b`）及通用科研文献知识沉淀流水线。

## 1. 目录结构

```text
submission/
├── SKILL.md                      # Agent 入口：YAML frontmatter、7 步流程、预算控制与自查清单
├── README.md                     # 本说明文档
├── environment/
│   └── resources.yaml            # 评测环境依赖与文件清单（遵循 Harbor 资源约定）
├── scripts/
│   ├── extract_outline.py        # 12pt窄栏双栏PDF/MD/TXT大纲提取 + 章节树 + 缩写与局限性线索
│   ├── search_source.py          # 按章节/关键词/锚点定向读取原文，节省上下文预算
│   ├── verify_notes.py           # 6维确定性笔记核验器（章节序/卡片完整性/锚点页码/双向数字/引文/去重）
│   ├── make_result.py            # 渲染 notes.md/notes.json + 强绑定 QA 的 result.json 状态机与契约校验
│   ├── selftest.py               # 19项自动化回归与对抗核验测试（零二进制依赖）
│   └── benchmark_compare.py      # 公开论文实测基准脚本
├── references/
│   ├── field_dictionary.md       # 论文卡片 6 大字段字典、知识点 schema、锚点格式与人机分工
│   ├── method.md                 # 核心方法与通用摘要方案边界对比
│   ├── failure_modes.md          # 加密/扫描/双栏/超长文/非中文/缺失/超时处置手册
│   └── benchmark_results.md      # 本地公开论文实测数据（非平台正式案例）
└── examples/
    └── minimal_example.md        # 最小调用示例（明确标明为示意输出）
```

## 2. 依赖与快速自查

- **Python 3.9+**（纯标准库即可运行 Markdown/TXT 流程与全部核验脚本）
- **PDF 输入可选后端**：`PyMuPDF`（推荐）→ `pdftotext`；扫描页可选 `tesseract` OCR。
- 一键运行 19 项回归与对抗测试：
```bash
python3 scripts/selftest.py
```

## 3. 维护信息

- 协议版本：`weekly-skill/notes 4.0.0`
- 本地实测基准：见 `references/benchmark_results.md`
- 提交合规：全部为 UTF-8 纯文本文件，无软链、无二进制文件、无预制正式案例答案。
