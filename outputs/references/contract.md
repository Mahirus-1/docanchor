# output_contract 绑定规则

`case.json` 的 `output_contract` 由组织方定义，字段名、层级、语言都不固定。本 Skill 不假设某一套字段，而是把笔记块**绑定**到契约字段上，并把无法识别的字段显式上报。

## 绑定过程（`run_case.py finalize`）

1. 读契约，归一化字段名：转小写，`空格/下划线/连字符` → `_`，再去掉分隔符得到扁平串。
2. 用同义词表匹配（最长词优先）：

| 笔记块 | 同义词（节选） |
|---|---|
| `paper_card` | paper_card, card, 论文卡片, 文章卡片, 基本信息 |
| `section_notes` | section_summar*, 章节摘要, 章节总结, 分节摘要, 逐节 |
| `knowledge_points` | key_point, concept, 术语, 知识点, 关键概念 |
| `evidence_index` | evidence, anchor, citation, 证据, 出处, 锚点, 引文, 定位 |
| `answers` | answer, qa, question, 问答, 回答, 答案 |
| `summary` | summary, 摘要, 总结, 梗概 |
| `limitations` | limitation, 局限, 不足, 限制 |
| `translation` | translation, 翻译, 译文 |
| `tables` | table, 表格, 图表, figure |

3. 命中 → 填该块（保持笔记里的原始结构，不额外包一层）。
4. 未命中 → 填入整份笔记的 markdown 渲染，并把 `{field, contract}` 写进 `result.unmapped_contract_fields`。

## result.json 的形状

```json
{
  "case_id": "…",
  "章节摘要": [ … ],            // 契约字段，值来自 section_notes
  "论文卡片": { … },            // 契约字段，值来自 paper_card
  "证据定位": [ … ],            // 契约字段，值来自 evidence_index
  "status": "success | partial | failed",
  "sources": {"pdf": {...}, "doc_id": "sha256:…"},
  "evidence": [ {"span_id","page","section_id","quote","sha1"} ],
  "uncertainty": { … },
  "verification": { … },        // verify_notes.py 的完整报告
  "notes_md": "/app/output/notes.md",
  "unmapped_contract_fields": []
}
```

约定：

- `case_id` 永远与 `case.json` 一致，不改写、不加前缀；
- 契约字段与自有字段**平级**，不嵌套在 `result.data` 里（评审按字段名直接取）；
- `evidence` 始终存在，即使契约没要求——它是可核验性的兜底。

## 契约是数组 / 字符串时

- 数组元素是字符串：当作字段名列表，逐个绑定；
- 数组元素是对象：取 `name` / `field` / `key` 作为字段名；
- 契约是自由文本而非结构体：不做猜测，`result` 只保留标准块，并在 `unmapped` 里记原文。

## 多篇论文

`case.json` 里有多份 PDF 时，`prep` 依次产出 `docmodel.json`、`docmodel_1.json`…。此时笔记以论文为键：

```json
{"schema": "docnote/1.0", "case_id": "…",
 "papers": [{"source": {…}, "paper_card": {…}, "section_notes": [ … ]}]}
```

绑定规则不变：契约字段命中 `section_notes` 时，取 `papers[*].section_notes` 的并集，并在每项上加 `paper` 字段标明来源。跨论文比较另存 `comparison` 字段（同一 `paper_card` 字段并排），不要合并成一段综述。
