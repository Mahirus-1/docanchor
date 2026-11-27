---
name: docanchor
description: 把一篇论文 PDF 变成"章节对得上、字段留得住、锚点找得回"的结构化笔记，并输出可复核的 result.json。当任务要求阅读/总结论文、按章节做摘要、抽取研究问题与实验数据、做论文卡片、建知识点清单、回答问题并给出原文依据，或需要核对某条结论出自哪一页哪一段时使用。适用于单篇或多篇 PDF、中英文论文、扫描版与双栏排版。触发词：文献总结、论文笔记、结构化笔记、章节摘要、论文卡片、知识点提取、证据定位、读论文、paper notes、literature summary、section-by-section summary。
---

# docanchor：锚点化论文笔记

## 它解决什么

普通 Agent 读论文，交出来的是一段压缩后的通读摘要：套通用模板、章节对不上、数字记错、出处笼统（"见论文"）。本 Skill 把这件事改成可复核的流程：

1. **章节骨架来自论文自己**——按 PDF 里的标题层级切节，不套 IMRaD 模板。
2. **每个论断必须挂到 span id**——句子级的锚点，`verify_notes.py` 会重新解析该 id，取回页码与原文，再逐字比对引文。模型无法编造一个不存在的引文。
3. **说不清就写说不清**——`not_reported` / `ambiguous` / `conflicting` 是一等公民，不允许拿推测填空。
4. **输出跟着输入契约走**——`case.json` 声明什么字段就交什么字段，未识别的字段显式列在 `unmapped_contract_fields` 里，不静默丢弃。

## 何时用 / 何时不用

用：给了 PDF（或给了论文链接且能拿到 PDF），要求总结、摘要、卡片、知识点、问答、核验、翻译对照。

不用：没有原文只有标题（会变成编造）；要求"评价这篇论文好不好"（那是评审，不是阅读）；PDF 是加密且无密码（按下方失败路径直接说明）。

## 输入与输出

| | 路径 | 说明 |
|---|---|---|
| 输入 | `/input/case.json` | 案例标识、材料路径、`output_contract`（字段随案例变化） |
| 输入 | `/input/task.md` | 任务要求，原样读，不要按标题猜内容 |
| 工作区 | `/app/work` | `docmodel.json`、`evidence.md`、`notes.json`、`brief.md` |
| 输出 | `/app/output/result.json` | `case_id` + 契约字段 + `evidence` + `uncertainty` + `verification` |
| 输出 | `/app/output/notes.md` | 人读版，可直接贴进综述 |

## 路径约定

脚本在 Skill 根目录下（安装后为 `/skills/weekly-skill/scripts/`）。下文命令里的 `scripts/x.py` 均相对 Skill 根目录；当前目录不在 Skill 根时用绝对路径，或先 `cd /skills/weekly-skill`。工作区固定 `/app/work`，交付固定 `/app/output`。

## 最小调用示例（示例，非正式案例答案）

```bash
cd /skills/weekly-skill
python scripts/run_case.py prep --case /input/case.json --work /app/work
# 读 /app/work/brief.md 与 /app/work/evidence.md，照 references/note-schema.md 写 /app/work/notes.json
python scripts/run_case.py finalize --case /input/case.json --work /app/work --out-dir /app/output
```

示意输出（摘自 `assets/example/example_result.json`，同一套脚本在 arXiv:1706.03762 上运行）：

```json
{"case_id":"demo-001",
 "章节摘要":[{"section_id":"sec:06","title":"3.1 Encoder and Decoder Stacks","level":2,
   "purpose":{"text":"定义编码器与解码器的层数与子层结构。","span_ids":["s0048"]},
   "key_points":[{"text":"编码器由 N=6 个相同层堆叠…","span_ids":["s0048","s0050"]}],
   "carries":"给出骨架后，§3.2 展开其中的注意力子层。","status":"reported"}],
 "status":"success",
 "verification":{"status":"pass","anchor_rate":1.0,"section_coverage":1.0}}
```

## 流程（默认 6 次模型调用内完成一篇）

**第 0 步 · 跑脚本，不要自己读 PDF 全文**

```bash
python scripts/run_case.py prep --case /input/case.json --work /app/work
```

产出 `work/brief.md`（案例与契约摘要）、`work/docmodel.json`（页/块/节/句四级锚点）、`work/evidence.md`（按章节分组、带 span id 的候选证据）。看 `brief.md`，不要看 PDF 原件——原件留给抽查。

**第 1 步 · 先对齐骨架**

打开 `evidence.md` 的 `## SECTIONS` 段：这就是论文的章节树，含 `[sec:07]` 这样的 id、页码区间、字符数、role（abstract/body/references/appendix）。
核对三件事，任一不符先修骨架再写笔记：

- 标题是否与论文一致（漏标题 → 该节被上一节吞掉，字符数会异常大）；
- 层级是否正确（`3.2.1` 应为 level 3）；
- `references` 之后的内容是否标成 `appendix`（不写进正文章节笔记）。

修正方式：在 `notes.json` 里给该节填 `section_id` 对应的 `title` 与 `page_range` 时以 PDF 为准，并在 `run.notes` 记一句"骨架经人工/视觉核对"。**不要为了让骨架好看而删节。**

**第 2 步 · 写章节笔记**

每个 `role in (abstract, body)` 且 `level<=2`、`char_count>=max(400, 3% 全文)` 的节都要有一条。字段见 `references/note-schema.md`：

```
purpose（这节要解决什么） + key_points[]（每条：text + span_ids） + carries（它把什么交给下一节） + status
```

`key_points` 优先取：带数字的结论句、主张句（we propose/find/show）、条件句（we assume/under/provided that）、限制句（however/limitation）。**每节 2–5 条**，宁少勿凑。

**第 3 步 · 写论文卡片**

统一字段：`research_question`、`data`、`method`、`main_findings[]`、`limitations`、`preconditions`（让结论成立的前提）。同领域多篇论文靠这组字段并排比较，所以字段名不许自创，取值不许写"多种方法"这类无信息量的话。

**第 4 步 · 提取知识点**

`term / aliases / type(method|concept|variable|metric|dataset) / definition / span_ids`。缩写与全称必须互为 alias（`self-attention` ↔ `intra-attention`），否则检索不到。

**第 5 步 · 回答任务问题**

`task.md` 里的每个问题一条 `answers[]`：`answer` 先给结论再给依据，`span_ids` 必填，`status` 用 `answered / not_reported / ambiguous`。原文没写的，就写"未报告"，并把 `uncertainty.not_reported` 补上。

**第 6 步 · 校验并交付**

```bash
python scripts/run_case.py finalize --case /input/case.json --work /app/work --out-dir /app/output
```

它会跑 `verify_notes.py`、回填 `evidence_index`（每条锚点的页码+原文，机器生成，不经模型手抄）、按契约绑定字段、写 `result.json` 与 `notes.md`。

退出码 0 = 通过（可能有 warning）；1 = 有硬错误，看 `verification.issues.hard` 改完重跑，**不要绕过**。

## 硬规则（违反即重写）

- 引文必须逐字来自被引 span。`quote_mismatch` 是硬错误。
- 数字必须能在被引 span 或其所属章节里找到；若是自己算出来的（求和、比值、百分比），标 `derived: true`，否则 `number_unsupported`。
- `not_reported` 的字段不许带 `span_ids`。
- 不许把图表标题当章节标题；不许把参考文献写进章节笔记。
- 不许输出"本文提出了一种新方法，取得了很好的效果"这类可由标题推出的句子——每句话都要能指向一个 span。

## 异常处理（先判定，再决定交付形态）

| 情况 | 判定信号 | 处置 |
|---|---|---|
| 扫描件 / 无文字层 | `quality.issues` 含 `sparse_text_layer`、`pages_without_text` | 有 OCR 就 OCR 后重跑；没有则在 `result.status=partial`，列出无文字层页码，只对可读页出笔记 |
| 加密 / 损坏 | 脚本退出码 2，`status=unreadable` | 不猜内容；`result.status=failed`，写清 `code`（encrypted/corrupt）与需人工接管的点 |
| 双栏错序 | `reading_order_uncertain` 含该页 | 该页 span 带 `order_uncertain: true`；关键结论另找第二处锚点，`verify` 会给 `anchor_on_uncertain` warning |
| 图表内容缺失 | `captions_without_figure_objects` | 只记 caption 文字与图号，**不描述看不见的曲线**；数值以正文表格文字为准 |
| 超长文（>60 页） | `overlong` | 按章节分批：`--section sec:NN` 逐节出证据包，先交有把握的节，`status=partial` |
| 非中文论文 | `language != zh` | 引文保留原文，笔记字段用中文；不要翻译后再当引文（会破坏逐字校验） |

## 自查（交付前 30 秒）

```bash
python scripts/verify_notes.py --doc work/docmodel.json --notes work/notes.json
```

看四个数：`anchor_rate`（应为 1.0）、`quote_exact_rate`（有 quote 时应为 1.0）、`number_support_rate`（≥0.9）、`section_coverage`（应为 1.0）。低于阈值不是"差一点"，是"这条不能交"。

## 文件

```
scripts/pdf_extract.py    PDF -> docmodel.json（页/块/节/句锚点、版式与质量诊断）
scripts/build_evidence.py docmodel -> evidence.md（按章节分组的候选证据，控 token）
scripts/run_case.py       prep / finalize 两条命令，含契约绑定
scripts/verify_notes.py   锚点、引文、数字、覆盖率的机器校验
references/note-schema.md      字段字典（写笔记时照这个填）
references/anchor-format.md    锚点格式与粒度规则
references/quality-gates.md    机器判定 vs 人工判定、阈值
references/failure-modes.md    异常处置细则
references/contract.md         output_contract 绑定与未识别字段的处理
references/baseline-failure-analysis.md  基线失败案例与本 Skill 的对应机制
assets/example/          示例输入与示意输出（标注为示例，非正式案例答案）
```

依赖：Python 3.9+ 标准库。PDF 解析按 `PyMuPDF → pdfplumber → pdftotext -bbox → pypdf` 顺序自动降级，装了哪个用哪个；都没装时 `pypdf` 仍可跑但几何为估计值，`quality.issues` 会写明。
