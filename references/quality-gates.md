# 质量闸门：哪些能机器判，哪些必须人判

## 机器可判（`verify_notes.py`，可重复、可对照）

| 检查 | 代码 | 阈值 | 含义 |
|---|---|---|---|
| 锚点可解析 | `anchor_unresolved` | 硬错，须为 0 | 引用了不存在的 span |
| 引文逐字一致 | `quote_mismatch` | 硬错，须为 0 | `quote` 不是被引 span 的子串 |
| 章节覆盖 | `section_missing` | 硬错，须为 0 | 顶层正文节缺笔记 |
| 数字可追溯 | `number_unsupported` | ≥0.9 | 数字不在被引 span 及其节内 |
| 派生未标注 | `derived_unmarked` | 须为 0 | 自算数字没标 `derived` |
| 字段状态合法 | `field_incomplete` | 须为 0 | `status` 越界或字段缺失 |
| 未报告却带锚点 | `field_contradiction` | 须为 0 | `not_reported` 与 `span_ids` 并存 |
| 术语冲突 | `alias_collision` | 0 | 同 term 两种定义 |
| 不确定页单锚 | `anchor_on_uncertain` | warning | 页面切分不稳，需第二锚点 |

四项汇总指标（`verification.stats`）就是交付门槛：

```
anchor_rate        = 有可解析锚点的论断 / 全部论断        目标 1.0
quote_exact_rate   = 逐字命中的引文 / 填了 quote 的论断   目标 1.0
number_support_rate= 可追溯数字 / 全部数字                目标 ≥0.9
section_coverage   = 已写节数 / 应写节数                  目标 1.0
```

"应写节数"的口径：`role in (abstract, body)` 且 `level<=2` 且 `char_count >= max(400, 0.03×正文总字符)`，外加 abstract 必写。低于阈值的节属于可选（通常是一两句话的过渡节）。

## 必须人判（脚本给不出，评审看得出）

| 判据 | 怎么快速看 |
|---|---|
| 章节摘要是否"对得上" | 把 `section_notes[].title` 与 PDF 目录并排：顺序、标题、层级三项一致 |
| `key_points` 是否是这一节的主干 | 只读 `purpose` + `carries` 两句，能复述该节在全文中的作用即合格 |
| `main_findings` 是否被夸大 | 数字与原文一致；限定条件（数据集、设置）没有被删掉 |
| 局限是否"替作者补写" | `limitations.status=not_reported` 且 `value` 说明依据，即为正确写法 |
| 知识点是否可用 | 拿一个术语去 `grep`：能否在 3 秒内命中定义与锚点 |

## 自查顺序（30 秒）

```bash
python scripts/verify_notes.py --doc work/docmodel.json --notes work/notes.json
```

1. `status` 是 `pass`？不是就看 `hard` 列表，改到 0——不要靠调低阈值通过。
2. `section_coverage` = 1.0？缺的节要么补，要么确认低于阈值。
3. `number_support_rate` < 0.9？逐条看 `number_unsupported`：多数是数字被 PDF 拆成 `41 . 0`，已在 `norm_digits` 处理；剩下的通常是真错。
4. `warn` 里有 `anchor_on_uncertain`？给关键结论补第二锚点。

## 与基线对照（可复现）

同一篇论文、同一份 `docmodel.json`，让基线（不给 Skill、只给"总结这篇论文"）产出同格式 notes，再跑同一个 `verify_notes.py`。指标差就是可验证的增益，不需要自述。

```bash
# 基线笔记另存 baseline_notes.json，用同一 docmodel 评
python scripts/verify_notes.py --doc work/docmodel.json --notes work/baseline_notes.json
```

对照时必须冻结的变量：同一 PDF、同一 `docmodel`（锚点集合一致）、同一 `task.md`、同一节数口径。换 PDF 或换抽取器后的对比不成立。
