# 基线失败分析：从真实 PDF 上的具体错法出发

下面 5 类失败都在构建本 Skill 时**实际出现过**，不是在设想中出现的。每条给出可复现的触发条件、错误表现、对应机制、以及机器可判的差值。

对照条件（必须冻结）：同一 PDF、同一 `docmodel.json`、同一 `task.md`、同一 `verify_notes.py`。换抽取器或换论文后的对比不成立。

## F1 · 双栏文本被按行交错，生成"不存在的句子"

**触发**：`pypdf` 这类没有真实字符框的后端，直接按 y 坐标拼行。CVPR 式双栏排版左右两栏基线对齐。

**实际表现**：`1512.03385`（ResNet）第 3 页抽出的行是
`way networks have not demonstrated accuracy gains with ReLU … extremely increased depth ( e.g ., over 100 layers). tations`
——"representations" 被切成 "rep" + "tations" 分落两栏，模型据此写出的句子在原文里不存在。

**机制**：先按 band 聚行，再检测"在同一 x 处反复出现的宽跳距"作为栏间缝；判定不稳时**不交错**，改为按 y 顺序并把该页标记 `reading_order_uncertain`，其 span 全部带 `order_uncertain`，`verify` 对以单页为唯一依据的论断给 warning。

**差值**：基线 0 个 warning、0 个锚点；本 Skill 在该页产出的句子逐字可核，warning 明确列出"第 9 页需第二锚点"。

## F2 · 数字被 PDF 拆开，模型"顺手"圆整成另一个数

**触发**：`41 . 0`、`0 . 1`、`2 . 3 · 10`——PDF 抽取在数字与小数点之间插空格。

**实际表现**：基线把 `41 . 0` 读成 41.0 尚可，但把表 2 里的 `2.3·10^8` 报价成 "2.3×10" 之类；更常见的是把摘要的 41.8 与 §6.1 的 41.0 合并成 41.8。

**机制**：`norm_digits()` 归一空格后再比对；`number_support_rate` 逐条检查数字是否出现在被引 span 或其节内；自算值必须标 `derived`。本论文摘要 41.8 与 §6.1 41.0 的真实冲突被写进 `uncertainty.conflicts` 而不是被抹平。

**差值**：`number_support_rate` 基线 0.00 → 本 Skill 1.00（17/17）。

## F3 · 套通用 IMRaD 模板，章节对不上

**触发**：提示词里"用摘要-引言-方法-结果-结论总结"，而论文实际是 `3.1 / 3.2.1 / 3.2.2 / 3.2.3` 四层结构，且 §4 是"为什么用自注意力"这种论证章节。

**实际表现**：基线输出的 4 个"章节"里有 2 个在原文不存在（把 3.2 的三个子节压成一段"模型细节"）；`section_coverage` 3/12。

**机制**：标题层级由字号 + 编号正则 + 上下文（后句是否小写续写、是否紧跟 caption、是否左对齐）打分判定；章节树来自论文自身；`carries` 字段强制写出章节间的承接关系。

**差值**：`section_coverage` 基线 0.25 → 本 Skill 1.00。

## F4 · 出处笼统，无法复核

**触发**：模型只能给"见论文第 3 节"或"见原文"。

**实际表现**：基线 7 条论断中 0 条可定位；`anchor_rate` 0.00。

**机制**：span id 是唯一的引用单位，`verify` 回查 `docmodel` 取回页码、block、字符区间与 sha1，再逐字比对 `quote`。编造的 id 直接 `anchor_unresolved`。

**差值**：`anchor_rate` 0.00 → 1.00；`quote_exact_rate` 无 → 1.00（3/3）。

## F5 · 没有局限就"造"一条局限

**触发**：模板要求"局限"字段，而论文没有独立局限性章节（很多会议论文如此）。

**实际表现**：基线写"未来可扩展到其他任务"并标为已报告；这不是局限，是作者的计划。

**机制**：`status` 枚举里 `not_reported` 是一等公民；`not_reported` 与 `span_ids` 并存会报 `field_contradiction`；schema 文档明确"不要用未来工作顶替局限"。

**差值**：`field_contradiction` 0（本 Skill 的 limitations 走 `not_reported` 且写明依据）。

## 复现命令

```bash
# 1) 同一份 docmodel
python scripts/run_case.py prep --case case.json --work work

# 2) 基线笔记（不给 Skill，只让模型"总结这篇论文"，按同格式落盘）
#    work/baseline_notes.json

# 3) 两个笔记用同一个校验器评
python scripts/verify_notes.py --doc work/docmodel.json --notes work/baseline_notes.json
python scripts/verify_notes.py --doc work/docmodel.json --notes work/notes.json
```

在 `arXiv:1706.03762`（15 页，26 节）上的实测：

| 指标 | 基线 | 本 Skill |
|---|---|---|
| `anchor_rate` | 0.00 | 1.00 |
| `quote_exact_rate` | — | 1.00 |
| `number_support_rate` | 0.00 | 1.00 |
| `section_coverage` | 0.25（3/12） | 1.00（12/12） |
| 总体 | `fail` | `pass` |

这些数字由 `verify_notes.py` 输出，不是自评；基线文件在 `assets/example/baseline_notes.json`，可自行重跑。

## 边界：这套机制不解决的

- **语义正确性**：锚点保证"这句话确实在原文"，不保证"你理解对了"。摘要是否抓准主干仍需人判。
- **表格逐格数值**：PDF 表格若是图片，单元格值不可靠；此时应标 `ambiguous` 而非硬填。
- **公式推导**：公式被抽取成符号流，无法锚定语义；涉及推导的论断应引用其文字说明句。
- **跨论文综合**：本 Skill 只做单篇卡片化；多篇并排比较需要上层聚合，字段可比性由 `paper_card` 统一保证，但结论合并仍需人写。
