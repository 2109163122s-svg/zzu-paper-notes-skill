# 异常识别与处置手册（Failure Modes & Fallbacks）

| 异常类型 | 识别信号 | 处置动作 | 在 `result.json` 中的声明方式 |
|-|-|-|-|
| **加密或权限受限 PDF** | `extract_outline.py` 返回退出码 `2`，`quality.json` 含 `fatal: "encrypted"` | 不强行破解，调用 `make_result.py finalize --answers '{"status":"refused","status_reason":"encrypted PDF requires password"}'` 落盘并终止 | `status: "refused"`，`validate` 返回 `valid: true` |
| **扫描件 / 无文字层页面** | `unreadable_page` 告警，自动生成 `flagged_pages/page_N.png` | 若环境含 `tesseract` 自动 OCR；否则跳过纯图页并在笔记中注明未读取页码 | 自动并入 `uncertainty[]`；其余已读章节通过 QA 后收敛 `status: "success"` 并在 `status_reason` 注明不确定项条数 |
| **双栏错序 / 首字下沉 / 标题拆行** | `extract_outline.py` 内置 12 pt 窄栏安全切分、同基线齐行重组、首字下沉回收与多行标题合并 | 若某页仍存在异常版式，用 `search_source.py get --window 2` 查看上下文确认 | 在 `change_log` 记录人工/二次校对动作 |
| **图表或公式缺失** | 正文引用某图/表但仅有题注无内部数值 | 仅总结题注与正文已报告内容，严禁编造图内读数 | 将缺失细节写入 `uncertainty[]` 或 `not_reported[]` |
| **超长文献（>30 页）** | `reading_brief.md` 提示总字符数过大 | 用 `search_source.py section` 按核心章节（Abstract / Methods / Results / Discussion / Conclusion）分节精读，跳过参考文献区 | 保证 64 请求/900s 预算内完成全部主干章节 |
| **非中文论文（英文/混排）** | 原文为英文或中英混排 | 笔记正文用中文清晰表述，关键术语保留英文原词与缩写；`evidence[].quote` **必须保留原文逐字片段**以通过 `verify_notes.py` | 保证中英溯源一致 |
| **论文未报告某卡片字段（如局限性）** | `search_source.py search` 确认原文未讨论 | 严禁编造“样本量小”等套话 | 在 `not_reported[]` 显式申报字段名与检索依据 |
| **时间或请求预算临近上限** | 已消耗 >50 次模型请求或 >720 秒 | 立即对已完成章节跑 `verify_notes.py` 并 `make_result.py finalize` | `status: "partial"`，说明已覆盖章节与待补范围 |
