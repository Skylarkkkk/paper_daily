# Embodied Paper Hub — 具身智能与灵巧手每日文献精读与交互阅读系统

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

参考 **alphaXiv** 分屏阅读体验打造的每日学术精读与交互式阅读系统：每天自动抓取 arXiv 与 Hugging Face Daily Papers 上**灵巧手操作（Dexterous Hands）**与**具身智能 / 机器人学习 / VLA（Expanded Embodied AI）**领域最新论文，自动解析全文与作者原图，生成结构化中文 7 大模块精读并推送至 GitHub Pages，同时支持通过本机纯 CLI Bridge 服务在浏览器内划词追问与多轮对话。

- **在线示例站点**：https://skylarkkkk.github.io/paper_daily/
- **开源仓库**：https://github.com/Skylarkkkk/paper_daily

---

## 核心特性

1. **alphaXiv 风格分屏学术阅读站（静态托管于 GitHub Pages）**
   - 左侧/顶部日期时间轴、关键词搜索、双板块切换、`4★+`/`5★` 过滤、`仅看已开源` 开关、浅色/暖深色主题切换；
   - 单篇 7 大模块单栏精读（吸顶 01–07 快捷导航、KaTeX 公式渲染、自动分段与锚点加粗、定量结果对比表、可折叠长伪代码与英文原摘要）；
   - **模块 `03` 内嵌作者原图**：优先直链 `arXiv HTML` 高清 Pipeline / Teaser 原图（0 KB 仓库占用），缺图或矢量 PDF 自动用 `PyMuPDF` 裁切为 WebP（~40 KB），支持点击放大灯箱（Lightbox）。
2. **纯本地官方 CLI Side Chat（无任何反代）**
   - 右侧固定 Side Chat 面板（窄屏自动滑出抽屉），支持**划词提问（Highlight-to-Ask）**、5 个高频快捷提问芯片、多轮对话与个人笔记（SQLite + `localStorage`）以及一键导出 Markdown；
   - 本机 Bridge（`127.0.0.1:8765`）仅将拼装好的 Prompt 通过 `stdin -> stdout` 传给本机已登录的官方 **`agy` CLI** 或 **`gemini` CLI**（`shell=False`，严禁反代），完整支持 Chrome PNA 预检头与白名单 Origin 免填 Token 直连；
   - 手机访问或本机未开 Bridge 时自动优雅降级为「本地 7 大模块关键词速查 + 一键复制结构化提问 Prompt」。
3. **每日 09:30 全自动调研、全文解析与 30 天滚动清理**
   - 自动按北京时间识别工作日 / 周六补漏版 / 周日 `Weekly Spotlight` 周报；
   - 优先抓取 `arxiv.org/html/<id>`，检测到 LaTeXML 残缺或 404 时自动回退 `pypdf` 解析完整 PDF；
   - 默认开启 **30 天滚动清理**（自动删除 30 天前的日报 JSON、裁切配图、Markdown 归档与本地原文缓存），同时将轻量的去重台账 `data/pushed_papers.json` 保留 **365 天**，彻底防止旧论文重复推送。

---

## 通用一键安装（Fork / Clone 后 3 步部署自己的学术日报站）

### 前置依赖
- **Python 3.11+**（推荐装 [uv](https://docs.astral.sh/uv/) 提速，未装会自动回退 `venv + pip`）
- **Node.js 20+**（用于本地前端预览；线上部署由 GitHub Actions 自动完成）
- **本机官方 CLI 二选一**（纯本地命令行登录，无需任何反代）：
  - **Antigravity CLI (`agy`)**（推荐）：
    - Windows PowerShell：`irm https://antigravity.google/cli/install.ps1 | iex`
    - macOS / Linux：`curl -fsSL https://antigravity.google/cli/install.sh | bash`
    - 安装后运行一次 `agy` 完成首次登录即可。
  - **或 Google Gemini CLI (`gemini`)**：安装登录后在 `config.yaml` 中将 `cli.provider` 设为 `"gemini"`。

### 第 1 步：Fork / Clone 并运行一键初始化脚本

```bash
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>
```

- **Windows（PowerShell）**：
  ```powershell
  # 常规初始化（保留仓库已有样刊）
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\setup_win.ps1

  # 如果你是 Fork 后想清空历史样刊、从零开始自己的日报站，加 -ResetData：
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\setup_win.ps1 -ResetData
  ```
- **macOS / Linux**：
  ```bash
  chmod +x scripts/setup.sh scripts/install_schedule_unix.sh
  ./scripts/setup.sh            # 保留样刊
  # 或 ./scripts/setup.sh --reset-data  # 清空历史样刊从零开始
  ```

脚本会自动创建 `.venv`、安装 Python/前端依赖、生成本地 `config.yaml`（已被 `.gitignore` 忽略，不会上传）并检测本机 CLI。

### 第 2 步：修改本地 `config.yaml` 与开启 GitHub Pages

1. 打开刚生成的本地 `config.yaml`，将 `bridge.allowed_origins` 改为你自己的 GitHub Pages 域名（如 `https://<your-username>.github.io`），并将 `github.repo_url` / `pages_url` 改为你自己的仓库地址。
2. 在你的 GitHub 仓库页面进入 **Settings → Pages → Build and deployment → Source**，选择 **GitHub Actions**。
   > `.github/workflows/deploy.yml` 已通过 `VITE_BASE_PATH: /${{ github.event.repository.name }}/` 自动适配任意仓库名，Fork 后无需改代码即可直接部署到 `https://<your-username>.github.io/<your-repo>/`。

### 第 3 步：跑通首期日报、启动 Side Chat 并注册定时任务

- **手动试跑一期日报（Dry-Run，本地生成并校验，不自动 push）**：
  ```powershell
  # Windows
  .venv\Scripts\python.exe scripts\daily_digest.py --dry-run --max-papers 4
  # macOS / Linux
  .venv/bin/python scripts/daily_digest.py --dry-run --max-papers 4
  ```
- **启动本机 Side Chat Bridge（白名单域名自动免填 Token 直连）**：
  - Windows：双击或运行 `scripts\start_bridge.cmd`
  - macOS / Linux：`.venv/bin/python -m backend.bridge_server`
- **注册每天 `09:30` 自动调研 + 自动推送（Windows 可选同时注册开机自启 Bridge）**：
  ```powershell
  # Windows（每日 09:30 自动出刊 + 登录后后台自启 Bridge）
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Time "09:30" -EnableBridgeAtLogon

  # macOS / Linux
  ./scripts/install_schedule_unix.sh --time 09:30
  ```

---

## 常用运维命令

| 场景 | 命令（Windows 示例，macOS/Linux 将 `.venv\Scripts\python.exe` 换为 `.venv/bin/python`） |
| :--- | :--- |
| 查看定时任务日志 | `Get-Content cache\logs\daily_digest.log -Tail 100 -Wait` |
| 手动补跑某一天 | `.venv\Scripts\python.exe scripts\daily_digest.py --date 2026-12-06 --force` |
| 仅本地校验不落盘 | `.venv\Scripts\python.exe scripts\daily_digest.py --no-write` |
| 独立校验某日 JSON | `.venv\Scripts\python.exe scripts\validate_digest.py data\digests\2026-12-07.json --ignore-ledger` |
| 手动清理 30 天前数据 | `.venv\Scripts\python.exe scripts\daily_digest.py --prune-only --retention-days 30` |
| 卸载 Windows 定时任务 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Uninstall` |
| 运行后端与管线测试 | `.venv\Scripts\python.exe -m pytest -v` |

> **关于隐私与本机安全**：`.env`（随机 `BRIDGE_TOKEN`）、`config.yaml`、`cache/`（含本地 SQLite 笔记与原文缓存）均已加入 `.gitignore`，绝不会被推送至公开仓库。任何外部访问者打开你的 GitHub Pages 时，其浏览器只会探测访问者自己本机的 `127.0.0.1:8765`，无法访问你的本地环境。

---

## License

本项目基于 [MIT License](LICENSE) 开源。
