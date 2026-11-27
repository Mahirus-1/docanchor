# 字段字典（notes.json / result.json 共用）

写笔记时只填这里定义的字段名。字段名是跨论文比较的接口，自创字段等于让下一篇笔记无法与这一篇并排。

## 顶层

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema` | string | 是 | 固定 `docnote/1.0` |
| `case_id` | string | 是 | 原样取自 `case.json`，不许改写 |
| `source` | object | 是 | `{path, doc_id, pages, language, title}`，`doc_id` 用脚本算出的 sha256 前缀 |
| `paper_card` | object | 是 | 见下 |
| `section_notes` | array | 是 | 见下，按论文原顺序 |
| `knowledge_points` | array | 否 | 见下 |
| `answers` | array | 否 | 任务问答；`task.md` 有问题就必须写 |
| `uncertainty` | object | 是 | 见下 |
| `evidence_index` | array | 自动 | 由 `finalize` 生成，不要手写 |
| `run` | object | 是 | `{status, tool, steps[], notes[]}`，异常与人工接管点写这里 |

`run.status` 取 `success / partial / failed`。部分完成必须写清"哪一节/哪一页没做、为什么"。

## paper_card

```json
{
  "title": {"value": "...", "status": "reported", "span_ids": []},
  "research_question": {"value": "...", "status": "reported", "span_ids": ["s0007"]},
  "data": {"value": "...", "status": "reported", "span_ids": ["s0042"]},
  "method": {"value": "...", "status": "reported", "span_ids": ["s0048"]},
  "main_findings": [{"text": "...", "status": "reported", "span_ids": ["s0009"]}],
  "limitations": {"value": "...", "status": "not_reported", "span_ids": []},
  "preconditions": {"value": "...", "status": "reported", "span_ids": ["s0036"]}
}
```

- `value` / `text`：一句话。能写数字就写数字（"28.4 BLEU"），不要写"效果显著"。
- `status`：`reported`（原文明确写了）/ `derived`（由原文数据算出，需 `derived: true`）/ `not_reported`（原文没写）/ `ambiguous`（原文说法含糊）/ `conflicting`（原文前后不一致）。
- `span_ids`：至少 1 个（`not_reported` 除外）。`reported` 无锚点 = 不可核验。
- `preconditions`：让 `main_findings` 成立的前提（数据集、评测设置、假设）。这一项最容易被漏，也是评审最容易扣分的地方。摘要里没有就写 `not_reported`，不要替作者补。

## section_notes

```json
{
  "section_id": "sec:06",
  "title": "3.1 Encoder and Decoder Stacks",
  "level": 2,
  "page_range": [3, 3],
  "purpose": {"text": "...", "span_ids": ["s0048"]},
  "key_points": [{"text": "...", "quote": "...", "span_ids": ["s0048", "s0050"]}],
  "carries": "这一节把什么交给下一节（一句话）",
  "status": "reported"
}
```

- `section_id` / `title` / `page_range` 必须与 `docmodel.sections` 一致；不一致时以 PDF 为准并在 `run.notes` 说明。
- `key_points` 2–5 条。每条一个论断，不要一段多论断。
- `quote` 可选；填了就会被逐字校验。建议对最关键的 5–10 条填，其余靠 `span_ids` 回链。
- `carries` 是章节间的承接关系（"把 X 确立为问题后，下一节转向 Y"），缺了它就退回成互不相干的摘要片段。
- 论文只有 1–2 句的过渡节（如 "6 Results" 下全是子节）：`status: "reported"`，`key_points` 可为空，`purpose` 写"本节为容器，内容见子节 6.1–6.3"。

## knowledge_points

```json
{"id": "kp03", "term": "multi-head attention", "aliases": ["多头注意力"],
 "type": "method", "definition": "...", "section_id": "sec:04", "span_ids": ["s0036"]}
```

`type` 五选一：`method / concept / variable / metric / dataset`。同一 `term` 不允许两条不同 `definition`（`verify` 会报 `alias_collision`）：要么合并，要么在其中一条写明"本文定义与 [x] 不同"。

## answers

```json
{"question_id": "q2", "question": "...", "answer": "...", "span_ids": ["s0254"],
 "confidence": "medium", "status": "not_reported"}
```

`answer` 写法：先结论，后依据（"未报告独立局限性章节；§7 以未来工作表述边界"）。`status=not_reported` 时 `answer` 必须说明"为什么判定为未报告"，不能留空。

## uncertainty

```json
{
  "not_reported": ["limitations（无独立章节）"],
  "ambiguous": ["表 3 的行标签与正文所述配置对应关系未逐行确认"],
  "conflicts": [{"field": "EN-FR BLEU", "detail": "摘要 41.8 与 §6.1 的 41.0 不一致",
                 "span_ids": ["s0010", "s0202"], "resolution": "两处并列保留，按章节标注"}],
  "anchors_on_uncertain_pages": [9]
}
```

冲突不要"择一而从"。保留两处原文、写清未解决，比给一个漂亮但错误的数字有用。

## 常见扣分点

| 症状 | 后果 | 改法 |
|---|---|---|
| `key_points` 里一条塞三个论断 | 部分锚定失效 | 拆成多条 |
| 用图表 caption 支撑数值 | 数字实际在正文表格里 | 找正文首个报告该数的 span |
| `limitations` 抄 §7 未来工作 | 把计划当局限 | 标 `not_reported` 或在 `value` 里写明来源是未来工作 |
| `section_notes` 缺小章节 | 覆盖率 < 1.0 | 补齐，或确认该节 `char_count` 低于阈值 |
| 知识点用长句当 term | 检索不到 | `term` 用名词短语，长解释放 `definition` |
