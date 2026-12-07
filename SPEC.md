# 具身智能与灵巧手每日文献精读与交互阅读系统规范（SPEC）

本规范定义「具身智能与灵巧手每日文献精读与交互阅读系统」（仓库 `https://github.com/Skylarkkkk/paper_daily`，静态前端 `https://skylarkkkk.github.io/paper_daily/`）的调度机制、数据源、选文范围与配额、周末特别版、全文精读与评分标准、7 大必填模块 JSON Schema 以及三重去重规则。

---

## 1. 调度与数据源

### 1.1 每日调度时间与防重入
- **调度时间**：每日北京时间 **`09:30`（`Asia/Shanghai`）** 自动触发一次（Windows Task Scheduler / 本地定时任务或 Bridge API 手动触发）。
- **文件锁防重入**：执行前获取独占文件锁（默认 `cache/daily_digest.lock`），防止定时任务与手动触发并发写入同一天的 JSON 与账本；若锁已被占用，直接退出或通过 Bridge API 返回 `409 Conflict`。
- **自动发布**：生成当日 `data/digests/YYYY-MM-DD.json`、更新 `data/index.json` 与 `data/pushed_papers.json` 后，按 `config.yaml` 中 `digest.auto_git_push` 配置执行 commit & push 至 `main` 分支，驱动 GitHub Pages 自动部署。

### 1.2 主数据源与补充数据源
- **主数据源**：
  - **arXiv** 最新论文，核心分类：`cs.RO`（Robotics）、`cs.LG`（Machine Learning）、`cs.AI`（Artificial Intelligence）、`cs.CV`（Computer Vision）。
- **补充数据源**：
  - **Hugging Face Daily Papers**（高热度 AI / 具身 / RL 论文发现）
  - **alphaXiv**（社区讨论热度与关键论文发现）
  - **顶级实验室博客与 GitHub 开源仓库**（如 Physical Intelligence, DeepMind Robotics, NVIDIA GEAR / Isaac, Stanford IRIS / REAL, Berkeley RAIL, CMU Robotics, Tsinghua / Peking / SJTU / Galbot 等，用于周末特辑与真机/代码核验）

---

## 2. 严格双板块范围与配额

每日精读内容严格划分为两个板块：`dexterous_hands` 与 `expanded_embodied`。

### 2.1 板块一：`dexterous_hands`（灵巧手全覆盖）
- **覆盖方向**：所有与多指灵巧手（Dexterous Hand / Anthropomorphic Hand / Multi-fingered Manipulation）直接相关的研究，包括：
  - Reinforcement Learning（RL）灵巧操作与在手重定向（In-hand Manipulation）
  - Imitation Learning（IL）/ VLA / Diffusion Policy / Teleoperation（遥操作与重定向 Retargeting）
  - Agent / VLM 规划驱动的灵巧手技能编排
  - 灵巧手 Dataset、Benchmark、开源抓取/操作管线
- **每日配额**：
  - **当日新作全覆盖**：`0–5` 篇（宁缺毋滥，但当日符合条件的高质量灵巧手新作尽量全收，上限默认 `max_dexterous: 5`）。
  - **工作日 0 篇兜底策略**：若工作日当日无符合条件的新作，从近 7 天尚未推送的高价值灵巧手论文中补录 `1–2` 篇（标记 `is_backfill: true`），或在 `section_notes.dexterous_hands` 中明确注明当日暂无新增灵巧手新作。

### 2.2 板块二：`expanded_embodied`（拓展领域精选）
- **每日配额**：Top **`3–5` 篇/日**（`min_expanded: 3`, `max_expanded: 5`）。
- **严格限定 4 类方向**：
  1. **具身推理与 LLM/VLM 驱动机器人**（Embodied Reasoning, Task & Motion Planning, Vision-Language Planning）
  2. **面向机器人与连续控制的 RL 算法改进**（Sample-efficient RL, Offline-to-Online RL, Sim-to-Real RL, Safe/Residual RL）
  3. **通用操作与 VLA 基础模型**（Generalist Manipulation Policies, Vision-Language-Action Foundation Models, Cross-embodiment Policies）
  4. **通用 RL / LLM Post-training 算法突破**（可迁移至机器人策略优化的 RLHF / GRPO / PPO / DPO / Test-time Scaling / Reward Modeling 算法突破）
- **明确排除范围**：
  - 纯触觉硬件传感器设计/材料论文
  - 纯世界模型视频生成论文
  - 纯物理仿真器工具/引擎工程论文
  - *例外*：仅当上述工作与灵巧手操作或 RL/VLA 策略训练强绑定、且提供了可复用的策略/控制方法论时方可入选。
- **筛选优先级**：
  1. **真机验证（Real-world Validation）** >
  2. **开源代码与模型权重（Open-source Code & Weights）** >
  3. **顶级实验室 / 顶会背书（Top Labs / Venues）** >
  4. **对灵巧手与具身任务的直接迁移价值（Transferability）**

---

## 3. 周末特别版规则

因 arXiv 周六、周日通常不发布新公告，周末采用差异化编排：
- **周六版（`edition_type: "saturday"`）**：
  - 聚焦高热开源仓库、顶级实验室工程博客与技术报告；
  - 叠加从近 7 天漏选池中补录 **`3–5` 篇** 高价值未推送论文（标记 `is_backfill: true`）。
- **周日版（`edition_type: "sunday"`）**：
  - 必须生成 **`weekly_spotlight`**（本周专题综述）：
    - `comparison_table`：横向主题对比表（按技术路线、代表论文、真机进展、开源状态、核心启发汇总本周关键趋势）；
    - `top_reproduce_projects`：**Top 3 最值得复现项目**（给出排名、代码链接、硬件门槛、推荐复现理由）；
  - 同时补录 **`1–3` 篇** 近 7 天未推送的高价值论文。

---

## 4. 全文精读、语言格式与评分标准

### 4.1 全文抓取与零幻觉原则
- **强制全文精读**：每篇入选论文必须优先抓取 `https://arxiv.org/html/<canonical_id>` 进行正文解析（涵盖引言、方法、公式、实验表格、消融与局限性），并将 `metadata.source_type` 设为 `"arxiv_html"`。
- **回退机制**：仅当 arXiv HTML 返回 404 或提取正文不足 500 字符时，回退至 `https://arxiv.org/abs/<canonical_id>` 结合项目主页 / GitHub README（此时 `metadata.source_type` 设为 `"arxiv_abs"` 或对应来源），并在说明中诚实标注信息边界。
- **严禁编造**：严禁编造不存在的实验数字、基线名称、作者单位、GitHub / Hugging Face / 项目主页链接；未找到的链接字段必须为 `null`。

### 4.2 语言与展示约定
- **中文精读 + 英文术语保留**：正文全部使用高密度中文学术表达，关键专业术语、模型名、数据集名、算法名保留英文原文（如 *Sim-to-Real*, *Diffusion Policy*, *Proprioception*, *GRPO*, *Shadow Hand*）。
- **双语标题**：同时提供 `title_en`（原始英文标题）与 `title_zh`（准确中文译名）。
- **英文原摘要（Verbatim）**：`limitations_and_takeaways.abstract_en` 必须完整保留论文原始英文摘要（供前端折叠展开对照），不得改写或删节。

### 4.3 严格 1–5★ 评分标准
| 星级 | 档位定义 | 评判标准 |
| :---: | :--- | :--- |
| **5★** | 必读里程碑 / 强推荐复现 | 核心范式突破或极强真机灵巧操作结果，理论/方法清晰，开源代码或权重完整，对灵巧手与具身策略具有直接高迁移价值 |
| **4★** | 强烈推荐精读 | 明确解决关键痛点，实验扎实（含真机或强基准显著提升），方法论可复用性高 |
| **3★** | 值得关注参考 | 增量改进清晰、方向贴合，但在真机验证、开源完整度或通用性上存在一定局限 |
| **2★** | 一般了解 | 思路偏常规或仅限特定仿真设定，迁移参考价值有限 |
| **1★** | 边缘参考 | 仅作背景收录，创新性与实用性均较弱（日常精选原则上不入选） |

---

## 5. 7 大必填模块与完整 JSON Schema

每篇论文条目（`PaperDigestEntry`）必须完整包含以下 **7 大必填模块**：
1. **`tldr_and_rating`**：一句话总结、1–5★ 评分与一句话定性评分理由（不重复罗列局限）
2. **`metadata`**：双语标题、作者、机构、发布日期、来源类型、链接集合与开源状态
3. **`motivation`**：现有痛点（`pain_points`）、核心洞察（`core_insight`）与作者原图（`key_figures`）
4. **`methodology`**：方法总览、输入输出规格、训练机制、数据与评估指标
5. **`formulas_and_algorithm`**：关键公式（LaTeX + 物理/优化含义）与奖励/损失函数设计（不再输出伪代码）
6. **`experiments`**：仿真器、真机平台、灵巧手型号、核心指标对比表（含基线对比）与消融发现
7. **`limitations_and_takeaways`**：局限性、对灵巧手研究的直接启发、Verbatim 英文原摘要

### 5.1 顶层结构（`DailyDigest`）
```json
{
  "date": "2026-05-01",
  "timezone": "Asia/Shanghai",
  "edition_type": "weekday | saturday | sunday",
  "generated_at": "2026-05-01T09:35:00+08:00",
  "trend_summary": "当日核心趋势总结",
  "section_notes": {
    "dexterous_hands": "板块一说明",
    "expanded_embodied": "板块二说明"
  },
  "weekly_spotlight": {
    "week_range": "2026-04-25 ~ 2026-05-01",
    "overview": "本周专题综述",
    "comparison_table": [
      {
        "theme": "主题名称",
        "representative_papers": ["Paper A", "Paper B"],
        "core_route": "核心技术路线",
        "real_robot_status": "真机验证情况",
        "open_source_status": "开源状态",
        "key_takeaway": "核心启发"
      }
    ],
    "top_reproduce_projects": [
      {
        "rank": 1,
        "title": "项目/论文标题",
        "arxiv_id": "2604.12345",
        "code_url": "https://github.com/...",
        "hardware_requirement": "硬件需求",
        "reproduce_reason": "推荐复现理由"
      }
    ]
  },
  "papers": [
    {
      "paper_uid": "2026-05-01-01-2604.12345",
      "index_in_day": 1,
      "arxiv_id": "2604.12345",
      "section": "dexterous_hands | expanded_embodied",
      "sub_category": "RL / IL-VLA / Teleop / Embodied Reasoning / ...",
      "tags": ["Shadow Hand", "Sim-to-Real", "RL"],
      "is_backfill": false,
      "tldr_and_rating": {
        "tldr": "一句话核心总结",
        "stars": 5,
        "rating_reason": "评分理由"
      },
      "metadata": {
        "title_en": "Original English Title",
        "title_zh": "中文标题",
        "authors": ["Author A", "Author B"],
        "affiliations": ["Lab / University"],
        "published_date": "2026-04-30",
        "source_type": "arxiv_html",
        "links": {
          "arxiv_abs": "https://arxiv.org/abs/2604.12345",
          "arxiv_html": "https://arxiv.org/html/2604.12345",
          "arxiv_pdf": "https://arxiv.org/pdf/2604.12345",
          "project": null,
          "code": null,
          "weights": null
        },
        "open_source": {
          "has_code": false,
          "has_weights": false,
          "has_project": false,
          "status_note": "暂未开源"
        }
      },
      "motivation": {
        "pain_points": ["痛点1", "痛点2"],
        "core_insight": "核心洞察"
      },
      "methodology": {
        "overview": "整体框架与流程",
        "io_spec": "状态/观测输入与动作输出维度定义",
        "training_mechanism": "训练范式、阶段与关键技巧",
        "data_and_metrics": "训练数据规模与评估指标"
      },
      "formulas_and_algorithm": {
        "key_formulas": [
          {
            "name": "核心目标函数",
            "latex": "\\mathcal{L}(\\theta) = ...",
            "explanation": "符号含义与作用"
          }
        ],
        "reward_or_loss_design": "奖励或损失设计细节",
        "pseudocode": ""
      },
      "experiments": {
        "simulators": ["Isaac Gym", "MuJoCo"],
        "real_world_platforms": ["UR5e + LEAP Hand"],
        "hand_models": ["LEAP Hand"],
        "baselines_comparison": [],
        "key_quantitative_results": "核心定量对比表（含基线对比）与精炼结论",
        "ablation_findings": ["消融发现1"]
      },
      "limitations_and_takeaways": {
        "limitations": ["局限性1"],
        "dexterous_hand_takeaways": ["对灵巧手研究的启发1"],
        "abstract_en": "Verbatim English abstract..."
      }
    }
  ]
}
```

### 5.2 索引、收藏与去重账本 Schema
- **`data/index.json`**（`DigestIndex`）：记录 `updated_at`、`total_days`、`total_papers` 与按日期倒序的 `dates: list[DigestIndexItem]`。
- **`data/favorites.json`**（`FavoritesCollection`）：记录跨端永久保留的收藏论文及写过本地笔记的自动归档论文（豁免 30 天滚动清理，关联本地原图迁入 `data/figures/favorites/`；私人笔记正文仅存本机 SQLite，不写入仓库）。
- **`data/pushed_papers.json`**（`PushedPapersLedger`）：持久化所有已推送论文的 `arxiv_id`、`normalized_url`、`normalized_title`、`title_en`、`pushed_date`（保留 365 天防重复推送）。

---

## 6. 三重去重规则

所有候选论文在进入精读与写入当日 JSON 前，必须与 `PushedPapersLedger` 执行 **三重去重**（任一维度命中即判定为重复，禁止重复推送）：
1. **标准化 arXiv ID（`normalize_arxiv_id`）**：
   - 去除前缀 `arXiv:`（不区分大小写）以及 `arxiv.org/(abs|html|pdf)/` URL 前缀；
   - 去除 `.pdf` 后缀及末尾版本号 `v\d+`（例如 `https://arxiv.org/pdf/2501.12345v2.pdf` -> `2501.12345`）。
2. **规范化 URL（`normalize_url`）**：
   - 统一协议为 `https`，域名转小写，移除 query 参数、fragment 与末尾斜杠；
   - 任意 `arxiv.org/(abs|html|pdf)/<id>(v\d+)?` 均统一映射为 `https://arxiv.org/abs/<canonical_id>`。
3. **标准化英文标题（`normalize_title_en`）**：
   - 去除首尾空白、转小写并移除全部空白字符：`re.sub(r"\s+", "", title_en.strip().lower())`。
