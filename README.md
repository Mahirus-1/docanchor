# docanchor

把论文 PDF 变成**可复核**的结构化笔记：章节骨架取自论文自身，每条论断挂到句子级锚点，脚本负责逐字回查。

## 30 秒上手

```bash
# 1. 抽骨架 + 证据包（不读 PDF 全文，只读生成的 evidence.md）
python scripts/run_case.py prep --case /input/case.json --work /app/work

# 2. 照 references/note-schema.md 写 /app/work/notes.json

# 3. 校验 + 绑定契约 + 出 result.json / notes.md
python scripts/run_case.py finalize --case /input/case.json --work /app/work --out-dir /app/output
```

`prep` 会打印一段 JSON 摘要（页数、节数、锚点数、质量问题），随后看 `work/brief.md`。

## 目录

```
SKILL.md                      Agent 入口：流程、硬规则、异常处置
scripts/pdf_extract.py        PDF → docmodel.json（页/块/节/句锚点 + 版式诊断）
scripts/build_evidence.py     docmodel → evidence.md（按节分组、按预算裁剪）
scripts/run_case.py           prep / finalize（含 output_contract 绑定、markdown 渲染）
scripts/verify_notes.py       锚点 / 引文 / 数字 / 覆盖率校验
references/note-schema.md     字段字典
references/anchor-format.md   锚点格式与粒度
references/quality-gates.md   机器判定 vs 人工判定
references/failure-modes.md   扫描件、加密、双栏、超长、非中文
references/contract.md        output_contract 绑定规则
references/baseline-failure-analysis.md  基线失败案例与实测差值
assets/example/               示例输入、示意输出、基线对照（均标注为示例）
```

## 依赖

- Python 3.9+，仅标准库；无第三方硬依赖。
- PDF 解析按 `PyMuPDF(fitz) → pdfplumber → pdftotext -bbox → pypdf` 自动降级。装了哪个用哪个。
  - `PyMuPDF` / `pdfplumber`：有真实字符框，双栏与标题判定最准；
  - `pdftotext`（poppler-utils）：快速、准确；
  - `pypdf`：纯 Python 兜底，字符框为估计值，会在 `quality.issues` 标注 `geometry approximated` 并把可疑页列入 `reading_order_uncertain`。
- OCR（可选）：`ocrmypdf` 或 `tesseract`，仅在扫描件时使用。
- 不联网、不调用外部 API、不读写文档以外的路径。

## 适用 / 不适用

适用：单篇或多篇论文 PDF；中英文；需要章节摘要、论文卡片、知识点、问答、证据定位、核验。

不适用：只有标题没有原文；需要评审论文价值；PDF 加密且无密码（会明确报 `encrypted` 而非编造）。

## 输出

| 文件 | 内容 |
|---|---|
| `/app/output/result.json` | `case_id` + 契约字段 + `evidence` + `uncertainty` + `verification` |
| `/app/output/notes.json` | 完整笔记（含每条锚点的页码与原文） |
| `/app/output/notes.md` | 人读版 |
| `/app/work/docmodel.json` | 锚点底座，可独立复核任意一条笔记 |

## 自查

```bash
python scripts/verify_notes.py --doc work/docmodel.json --notes work/notes.json
```

四个指标：`anchor_rate`、`quote_exact_rate`、`number_support_rate`、`section_coverage`。阈值见 `references/quality-gates.md`。

## 已知限制

1. 语义正确性不在机器判定范围内——锚点保证"引文真实"，不保证"理解正确"。
2. 图片型表格的单元格数值不可靠，此时应标 `ambiguous`。
3. `pypdf` 兜底下双栏页可能交错，已用 `order_uncertain` 显式标注，不会静默出错。
4. 公式被抽取为符号流，涉及推导的论断应引用其文字说明句。

## 维护

- 新增字段：先改 `references/note-schema.md`，再改 `verify_notes.py` 的 `CARD_FIELDS` / 检查项，最后同步 `scripts/run_case.py` 的 `SYNONYMS`。
- 新增版式规则：只改 `pdf_extract.py` 的 `demote_pseudo_headings` / `detect_gutter`，并在 `references/failure-modes.md` 记一条触发条件与处置。
- 版本：`docanchor/1.0`，脚本内 schema 常量（`docanchor/docmodel/1.0`、`docnote/1.0`）与文档同步改。

## 示例

`assets/example/` 内含一次真实运行：`arXiv:1706.03762`（15 页）上的输入、`notes.json`、`result.json`、以及同条件基线的对照结果。**均为示例，用于说明接口，不是任何正式案例的答案。**
