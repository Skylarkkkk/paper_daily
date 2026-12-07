# Embodied Paper Hub — 具身智能与灵巧手每日文献精读与交互阅读系统

每日自动追踪 arXiv 与 Hugging Face Daily Papers 上**灵巧手操作（Dexterous Hands）**与**具身智能 / 机器人学习 / VLA / 触觉与仿真（Expanded Embodied AI）**领域最新论文，自动抓取全文并生成结构化中文 7 大模块精读，发布至 GitHub Pages 静态阅读站，同时支持通过本机 Bridge 服务在浏览器内对任意论文进行 AI 追问与深度对话。

- **在线阅读站**：<https://skylarkkkk.github.io/paper_daily/>
- **代码仓库**：<https://github.com/Skylarkkkk/paper_daily>

---

## 系统架构

```text
+-------------------------------------------------------------------+
|  本机定时/手动管线 (scripts/daily_digest.py)                       |
|  1. arXiv Atom API + HF Daily Papers 抓取候选 & 台账三重去重        |
|  2. Agy CLI 双板块筛选 + arxiv.org/html 全文缓存抓取                |
|  3. Agy CLI 生成 7 大模块中文精读 + 事实锚定 + validate_digest 校验 |
|  4. 落盘 data/digests/YYYY-MM-DD.json, data/index.json,           |
|     data/pushed_papers.json, archive/YYYY-MM-DD.md                |
|  5. git commit & push origin main                                 |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|  GitHub Actions (.github/workflows/deploy.yml)                    |
|  web/ 下 npm ci && npm run build -> 部署至 GitHub Pages            |
|  https://skylarkkkk.github.io/paper_daily/                        |
+---------------------------------+---------------------------------+
                                  |
                  浏览器阅读 + 可选本机 AI 追问 (SSE)
                                  |
                                  v
+-------------------------------------------------------------------+
|  本机 Bridge 服务 (127.0.0.1:8765, backend/bridge_server.py)       |
|  校验 X-Bridge-Token -> 加载缓存全文 -> 调用本机 Agy CLI 流式回答   |
+-------------------------------------------------------------------+
```

---

## 快速开始

### 1. 环境准备

确保本机已完成：
- Python 虚拟环境位于 `.venv/`（依赖见 `requirements.txt`）
- 本机已安装并登录 `agy` CLI
- （可选）将 `config.example.yaml` 复制为 `config.yaml` 以覆盖模型、默认参数或开关

### 2. 一键启动本机 Bridge 服务与配置 `BRIDGE_TOKEN`

在浏览器中使用「AI 追问 / 论文深聊」功能前，先在本机启动 Bridge 服务：

- **Windows（推荐双击或命令行运行）**：
  ```cmd
  scripts\start_bridge.cmd
  ```
  或 PowerShell：
  ```powershell
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\start_bridge.ps1
  ```

- **配置 `BRIDGE_TOKEN`**：
  1. 首次启动 Bridge 服务时，后端会自动在项目根目录的 `.env` 文件中生成随机 `BRIDGE_TOKEN`（`.env` 已被 `.gitignore` 忽略，不会上传到 GitHub）。
  2. 打开项目根目录 `.env`，复制 `BRIDGE_TOKEN=` 后的密钥。
  3. 在网页右上角打开**设置抽屉（Settings）**，将 Bridge 地址设为 `http://127.0.0.1:8765` 并填入 `BRIDGE_TOKEN` 保存，即可在阅读站内直接流式追问。

---

## 每日定时任务与日志查看

### Windows（任务计划程序）

以当前用户注册每天 `09:30` 自动执行每日调研管线（自动绕过默认 PowerShell ExecutionPolicy）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Time "09:30"
```

如需同时注册「开机/登录后自动在后台启动 Bridge 服务」：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Time "09:30" -EnableBridgeAtLogon
```

卸载定时任务：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\install_schedule_win.ps1 -Uninstall
```

### macOS / Linux

```bash
chmod +x scripts/install_schedule_unix.sh
./scripts/install_schedule_unix.sh --time 09:30
# 卸载：
./scripts/install_schedule_unix.sh --uninstall
```

### 日志查看

定时任务运行日志默认追加写入 `cache/logs/daily_digest.log`：

```powershell
Get-Content cache\logs\daily_digest.log -Tail 100 -Wait
```

---

## 手动补跑与 Dry-Run 命令

- **本地 Dry-Run（完整拉取、精读、校验并落盘，但不执行 `git commit/push`）**：
  ```powershell
  .venv\Scripts\python.exe scripts\daily_digest.py --date 2026-04-12 --dry-run
  ```
- **仅校验不落盘（`--no-write`）**：
  ```powershell
  .venv\Scripts\python.exe scripts\daily_digest.py --date 2026-04-12 --no-write
  ```
- **手动覆盖当天日报或指定版本/篇数**：
  ```powershell
  .venv\Scripts\python.exe scripts\daily_digest.py --date 2026-04-12 --edition sunday --max-papers 6 --force --dry-run
  ```
- **独立校验已生成的日报 JSON**：
  ```powershell
  .venv\Scripts\python.exe scripts\validate_digest.py data\digests\2026-04-12.json
  ```

---

## GitHub Pages 首次启用步骤

1. 将仓库推送至 `https://github.com/Skylarkkkk/paper_daily` 的 `main` 分支。
2. 在 GitHub 仓库页面进入 **Settings → Pages**。
3. 在 **Build and deployment → Source** 中选择 **GitHub Actions**。
4. 触发一次 `push` 到 `main` 或在 **Actions** 页面手动点击 **Run workflow** 执行 `Deploy Embodied Paper Hub to GitHub Pages`。
5. 部署完成后访问：<https://skylarkkkk.github.io/paper_daily/>
