# 锚点格式与粒度

## 为什么用 span id 而不是页码

页码只能定位到"这一页某处"，复核者仍要通读。span id 指向一个**句子**，`docmodel.json` 里存着它的页码、所在 section、所在 block、字符偏移 `char:[start,end]`、原文 `text` 与 `sha1`。`verify_notes.py` 拿 id 回查，取回原文再与笔记里的 `quote` 逐字比对——编造的引文在这里过不去。

## 语法

```
s0007            # 第 7 个句子级 span，全篇唯一
sec:06           # 第 6 个章节（按论文标题切分）
p3b2             # 第 3 页第 2 个 block（段落级，仅在需要块级定位时用）
```

- span id 在**同一份 docmodel** 内唯一，不跨论文复用。
- `page` 从 1 开始，与阅读器一致（封面为第 1 页）。
- `char:[start,end]` 是该句在 block 文本中的字符区间，用于精确到字符级的复核。

## 粒度规则

| 论断类型 | 锚点粒度 | 说明 |
|---|---|---|
| 主结果数字（BLEU、误差、AUC） | 句级 span，且该句必须含该数字 | 数字不在被引句里 → `number_unsupported` |
| 方法设置（层数、超参、数据划分） | 句级；可多条 span 合并支撑 | 超参常散落在相邻两句 |
| 作者主张（"我们认为…"） | 句级，尽量唯一 | 多句拼接易断章取义 |
| 图表结论 | 正文句优先，caption 次之 | caption 常只描述画的是什么，不含结论 |
| 定义/术语 | 句级，取首次定义处 | 后文重述常省略限定条件 |
| 局限 | 句级，若无则 `not_reported` | 不要用"未来工作"顶替 |

## 一论断多锚点

一个论断可以挂多个 span id：`["s0048", "s0050"]`。使用条件：

- 同一句话被 PDF 分成两个块（跨栏、跨页），需要合并才完整；
- 论断由两句共同支撑（前提 + 结论）；
- 一句数字、一句口径（"41.0 BLEU（newstest2014）"）。

不要为了显得有据而堆 id。`verify` 只要求**至少一个**能解析；堆无关 id 会在人工复核时被识别为注水。

## 不确定页

`docmodel.quality.issues` 出现 `reading_order_uncertain` 时，该页所有 span 带 `order_uncertain: true`。含义：该页可能是双栏，切分不稳定，句子可能被跨栏拼接。

处置：

1. 可以用，但**不作为关键结论的唯一锚点**；
2. 关键结论优先找同页之外的第二个锚点（摘要、结论、表格正文）；
3. 无法回避时，在 `uncertainty.ambiguous` 里写明"该结论仅见于第 9 页，版面切分不确定"。

`verify` 对此给 `anchor_on_uncertain` warning（不阻断交付，但会被记录）。

## 反例

| 写法 | 问题 |
|---|---|
| `"span_ids": ["p3"]` | 页码不是 span，无法逐字校验 |
| `"quote": "作者认为该方法更好"` | 中文转述当引文，`quote_mismatch` |
| 引文含 `...` 省略 | 不是逐字；要省略就分开引两段 |
| 用 `sec:06` 支撑具体数字 | 节级锚点粒度过粗，退回"笼统出处" |

## 复核一条锚点只需三行

```bash
python - <<'EOF'
import json; d=json.load(open('work/docmodel.json'))
m={s['id']:s for s in d['spans']}
s=m['s0048']; print(s['page'], s['section'], s['text'])
EOF
```

输出应与笔记里的 `quote` 完全一致（空白归一后）。
