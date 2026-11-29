# 发布到 GitHub（5 分附加项）

本目录已是一个干净的 git 仓库（单个提交，含 LICENSE 与 .gitignore），只差远端。

## 1. 建一个空的公开仓库

GitHub 网页 → New repository → 名称建议 `docanchor` → **Public** → 不要勾选 README/LICENSE/.gitignore（本地已有）→ Create。

## 2. 推上去

```bash
cd submission
git remote add origin https://github.com/<你的用户名>/docanchor.git
git push -u origin main
```

首次推送会要求登录：用 Personal Access Token 作为密码（GitHub 已不支持账号密码），或先 `git config --global credential.helper manager` 走浏览器授权。

## 3. 验证（题目要求：未登录窗口能打开）

浏览器开无痕窗口访问 `https://github.com/<你的用户名>/docanchor`，能看到 `SKILL.md` 即合格。

## 4. 回填到提交目录

在 `submission/` 根目录建 `GITHUB_URL.txt`：

```
https://github.com/<你的用户名>/docanchor
SKILL.md
```

第一行是链接，第二行是相对路径（指向本题作品入口）。放好后重新打包再提交：

```bash
python -c "import zipfile,os;z=zipfile.ZipFile('../docanchor-bundle.zip','w',zipfile.ZIP_DEFLATED);[z.write(os.path.join(dp,f),os.path.relpath(os.path.join(dp,f),'.')) for dp,dn,fn in os.walk('.') if '.git' not in dp for f in fn if not f.endswith('.pyc')]"
```

（或直接告诉我链接，我来补文件并重新打包提交。）
