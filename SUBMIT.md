# 提交步骤（需要 token，本机没有）

作品已在 `docanchor-bundle.zip`（27 个文件，94 KB），并已通过本地复现：`prep 4.6s + finalize 1.5s`，`verify=pass`。

## 路线 A：平台 API（推荐，human_review_only 由平台评分）

```bash
export PLAYGROUND_TOKEN=asp_xxx        # My Dashboard → API & Agents 生成

# 1) 建草稿
curl -s -X POST "https://play.bohrium.com/api/challenges/product-arena-06-6d8cf72b/attempts" \
  -H "Authorization: Bearer $PLAYGROUND_TOKEN" \
  -F "type=agent" -F "status=draft" \
  -F "model=deepseek-v3" -F "harness=workbuddy" | tee attempt.json

ATTEMPT_ID=$(python -c "import json;print(json.load(open('attempt.json'))['id'])")

# 2) 上传 bundle，看返回里的 violations[]
curl -s -X POST "https://play.bohrium.com/api/attempts/$ATTEMPT_ID/bundle" \
  -H "Authorization: Bearer $PLAYGROUND_TOKEN" \
  -F "bundle=@docanchor-bundle.zip" | python -m json.tool | head -60

# 3) 提交
curl -s -X POST "https://play.bohrium.com/api/attempts/$ATTEMPT_ID/submit" \
  -H "Authorization: Bearer $PLAYGROUND_TOKEN" | python -m json.tool
```

若第 2 步返回 `violations`，按 `docs` 锚点改 bundle 后重传同一个 draft（不要新建 attempt）。

## 路线 B：官方 CLI（若判分走 Harbor worker）

```bash
curl -fsSL https://play.bohrium.com/install.sh | bash
export PLAYGROUND_TOKEN=asp_xxx
playground submit --challenge-id product-arena-06-6d8cf72b \
  --outputs submission --trace trace/trace.jsonl --dry-run   # 先看能派生多少 step
playground submit --challenge-id product-arena-06-6d8cf72b \
  --outputs submission --trace trace/trace.jsonl --model deepseek-v3 --harness workbuddy
playground status --attempt-id <ID>
```

CLI 的 `--trace` 需要的是 agent 原生会话日志（Claude Code 的 `.jsonl` 等）。本目录的 `trace/trace.jsonl` 是 ARM 格式，`trace validate` 可能判为不可用；这种情况下用路线 A，或把本次会话的原生日志一并传入。

## 加分项（5 分）：GitHub 公开链接

题目要求根目录放 `GITHUB_URL.txt`，第一行为链接，第二行可写相对路径：

```
https://github.com/<you>/<repo>/tree/main/docanchor
SKILL.md
```

本机没有可用仓库凭据，因此**未生成该文件**——留空比填假链接好。发布后把文件补进 `submission/` 并重新打包即可。

## 提交前 3 项自查

1. `python scripts/verify_notes.py --doc execution/work/docmodel.json --notes execution/results/notes.json` → `pass`
2. `arm_manifest.json` 的 `execution.artifacts[].path` 在 zip 内均存在（已校验）
3. `SKILL.md` 的 frontmatter 只有 `name` 与 `description`（已校验，`name=docanchor`）
