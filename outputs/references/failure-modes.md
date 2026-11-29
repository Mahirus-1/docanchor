# 异常处置：先判定，再决定交什么

原则：**能读多少写多少，读不了的说读不了。** 把"无法判断"写成事实，比少写十页更糟。

## 1. 扫描件 / 无文字层

判定：`quality.issues` 含 `sparse_text_layer`（每页字符中位数 < 220）或 `pages_without_text`（部分页 < 40 字符）。

处置顺序：

1. 有 OCR（`ocrmypdf` / `tesseract`，或平台提供的 `ocr-tool`）→ OCR 出可搜索 PDF，重跑 `prep`；
2. 只有渲染图 → 只对可读页出笔记，`run.status=partial`，`uncertainty.not_reported` 写"第 x–y 页无文字层，未做笔记"；
3. 全篇无文字层且无 OCR → `status=failed`，`code=no_text_layer`。**不要**凭标题或图注推测内容。

OCR 后的锚点仍然有效（页码不变），但字符识别错误会让 `quote` 校验失败——这时把 `quote` 去掉，只留 `span_ids`，由脚本回填原文。

## 2. 加密 / 损坏 / 空文件

判定：`pdf_extract.py` 退出码 2，输出 `{"status":"unreadable","code":"encrypted|corrupt"}`。

处置：`result.status=failed`，`error.code` 原样带上，写清"需要密码/文件损坏，人工接管"。不重试超过 1 次；不尝试爆破。

## 3. 双栏 / 多栏错序

判定：`reading_order_uncertain` 列出页码，或某节 `char_count` 异常大（> 全文 25%）且标题缺失。

处置：

- 单页可疑：相关 span 带 `order_uncertain`，关键结论加第二锚点；
- 整篇可疑（多数页）：先看 `source.backend`。若为 `pypdf`（无真实字符框），装上 `PyMuPDF` 或 `pdftotext` 后重跑 `prep`，通常直接解决；仍不行则按节人工核对标题，并在 `run.notes` 记"骨架经视觉核对"。
- 跨栏长公式会切断句子：优先引用不含公式的相邻句。

## 4. 图表缺失 / 只有 caption

判定：`captions_without_figure_objects`。

处置：只记"图 N：caption 原文"，不描述看不见的趋势。数值以正文或表格文字为准；表格若在 PDF 里是图片，则标 `uncertainty.ambiguous`："表 N 为图像，单元格数值未逐格提取"。

## 5. 超长文（> 60 页 / 100k 字符）

判定：`overlong`。

处置：分节出证据包，避免一次塞满上下文。

```bash
python scripts/build_evidence.py --doc work/docmodel.json --out work/ev_sec07.md --section sec:07
```

先交有把握的节（方法、主结果、结论），综述类章节次之；`status=partial` 并列出未覆盖的节。

## 6. 非中文论文

判定：`language != zh`（`non_english_source` 表示中文源）。

处置：引文与 `quote` 保留原文语言（翻译会破坏逐字校验），`value` / `text` 用中文写。需要在笔记里给译文时，放 `translation` 字段并注明"译文，非引文"。

## 7. `case.json` 字段不认识

判定：`result.unmapped_contract_fields` 非空。

处置：按 `contract.md` 的兜底规则填（整份笔记的 markdown 或 JSON），并在 `unmapped` 里保留原名与原描述。**不许**因为不认识就把字段删掉——评审按契约字段打分。

## 8. 材料与任务不匹配

例如 `task.md` 要求"翻译第 3 节"，但 PDF 只有 2 页；或要求回答的问题原文完全没有涉及。

处置：`status=partial`，`uncertainty` 下分别记：

- 材料缺失：`not_reported` 写明"材料中不存在该节"；
- 任务超出材料：`answers[].status=not_reported` + 理由。

不要在缺材料时用常识补写"该领域通常……"。
