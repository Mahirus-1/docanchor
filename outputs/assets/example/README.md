# 示例（非正式案例答案）

本目录是一次**真实运行**留下的输入与输出，用于说明接口和字段形状。

- 论文：`arXiv:1706.03762`（Attention Is All You Need，15 页，26 节），公开可获取。
- `example_case.json`：模拟的 case 输入，`output_contract` 用中文字段名，用来演示绑定。
- `example_notes.json`：示意的 `notes.json`（含锚点、章节笔记、知识点、问答、冲突记录）。
- `example_result.json`：`finalize` 的实际产物（契约字段已绑定）。
- `example_notes.md`：人读版。
- `baseline_notes.json`：同条件下的基线笔记（通用模板、无锚点），仅用于跑对照指标。

复现：

```bash
python scripts/run_case.py prep --case assets/example/example_case.json --work /tmp/work
cp assets/example/example_notes.json /tmp/work/notes.json
python scripts/run_case.py finalize --case assets/example/example_case.json --work /tmp/work --out-dir /tmp/out
python scripts/verify_notes.py --doc /tmp/work/docmodel.json --notes assets/example/baseline_notes.json
```

注意：`example_case.json` 指向的 `paper.pdf` 未随包分发（版权与体积），复现前把同篇论文放到该路径，或用任意 PDF 替换 `materials[].path`。
**示例输出不用于冒充任何正式案例的结果。**
