# 星火科研助手 OpenClaw Skills

基于 OpenClaw Skills 规范的学术论文写作助手。

## 概述

这是一个端到端的科研写作助手，支持从用户级知识库整理到论文、综述、开题报告、专利、技术报告写作和论文投稿的完整工作流。

**核心 Skills**：
- **spark-science-research-assistant** - 智能入口路由：识别用户意图，自动启动对应工作流
- **spark-science-knowledge-builder** - 知识库构建者：摄入文献、生成 Wiki 页面
- **spark-science-extractor** - 抽取器：从 PDF/Word 等文档中抽取结构化知识到 Wiki
- **spark-science-researcher** - 研究员：识别研究机会、提出假设、撰写论文/综述/开题报告等研究文档
- **spark-science-coder** - 工程师：执行数据分析、生成实验代码
- **spark-science-reviewer** - 审稿人：审阅论文、检测 AIGC 风险
- **spark-science-text-optimizer** - 文本优化器：AIGC 检测、降 AIGC、去重

## 目录结构

```
paper_skills/
├── README.md
├── README.en.md
├── skills/                        # Skills 目录（OpenClaw 自动加载）
│   ├── spark-science-research-assistant/
│   │   └── SKILL.md
│   ├── spark-science-knowledge-builder/
│   │   ├── SKILL.md
│   │   └── references/
│   ├── spark-science-extractor/
│   │   └── SKILL.md
│   ├── spark-science-researcher/
│   │   ├── SKILL.md
│   │   └── templates/
│   ├── spark-science-coder/
│   │   ├── SKILL.md
│   │   ├── examples/
│   │   ├── scripts/
│   │   └── templates/
│   ├── spark-science-reviewer/
│   │   └── SKILL.md
│   └── spark-science-text-optimizer/
│       ├── SKILL.md
│       └── evals/
├── workflows/                     # OpenProse 工作流
│   ├── build_kb.prose             # 知识库构建工作流
│   ├── extract_knowledge.prose    # 文档知识抽取工作流
│   ├── research_to_draft.prose    # 研究到初稿工作流
│   └── review_to_submit.prose     # 审稿到投稿工作流
├── runtime/                       # Schema 加载器
│   ├── schema/                    # 实体字段定义（单一真相源）
│   ├── config/                    # 运行时配置（如 CDN 白名单）
│   └── loader.py                  # 读取 YAML 并暴露校验 API
├── tools/                         # 校验与迁移工具
│   ├── citation_check.py          # 引用完整性校验
│   ├── migrate_registry.py        # Markdown registry → YAML 迁移工具
│   ├── outline_ops.py             # 大纲校验/创建/状态推进
│   ├── extract_ops.py             # 知识抽取产物操作
│   ├── wiki_ops.py                # Wiki 页面（hypothesis/experiment）操作
│   └── field_mapping.yaml         # 列名归属声明
├── scripts/                       # 辅助脚本（详见 scripts/ 目录）
│   ├── progress.py                # 进度管理（带跨进程文件锁）
│   ├── cloud_sdk.py               # paper-agent 云端 SDK
│   ├── cloud_common.py            # SDK / quota 共享常量
│   ├── check_quota.py             # API key + 余额探针
│   ├── ingest_batch.py            # 批量文献摄入
│   ├── finalize_draft.py          # 章节合并为 full_draft.md
│   ├── finalize_references.py     # 生成 display_seq 最终稿 + 编号映射
│   ├── merge_references.py        # 章节 references 聚合 → registry
│   ├── atomic_copy.py             # 原子复制（合稿后写兼容路径）
│   ├── format_references.py       # 参考文献格式化（GB/T 7714 / APA / IEEE）
│   ├── indent_paragraphs.py       # 段落首行缩进
│   ├── citation_utils.py          # 引用解析公共工具
│   ├── download_charts.py         # draw_chart 图片落盘 + manifest
│   ├── validate_figures.py        # 图块格式校验
│   ├── validate_tables.py         # 表格格式校验
│   ├── validate_proposal.py       # 开题报告专用校验
│   ├── validate_text_optimizer_artifacts.py  # text-optimizer 契约校验
│   ├── clean_paper_images.py      # 合稿后清理失效图块 + 重编号
│   ├── clean_images.py            # 通用图片清理
│   ├── dispatch_chapter_writer.py # 章节 sub-agent 任务派发
│   ├── generate_wiki_html.py      # Wiki HTML 视图生成
│   ├── verify_search_tool.py      # 搜索工具自检
│   ├── install_research_deps.py   # 依赖一键安装
│   └── requirements.txt           # Python 依赖
└── tests/                         # 测试文件
```

## 安装

### 前置条件

- OpenClaw（已安装并运行）
- Python 3.8+
- OpenProse 插件已启用（`openclaw plugins enable open-prose`）

### 安装步骤

将本项目的**运行时目录**覆盖同步到 OpenClaw workspace。**只同步以下 5 个目录**，其余目录（`tests/`、`docs/`、`analsis/`、`out/`、`specs/`、`VersionLog/` 等）为开发专用文件，不应进入 workspace。

**Linux / macOS / Git Bash（WSL）**：

```bash
SRC="$(pwd)"
DST="$HOME/.openclaw/workspace"

rsync -av --delete "$SRC/skills/"     "$DST/skills/"
rsync -av --delete "$SRC/scripts/"    "$DST/scripts/"
rsync -av --delete "$SRC/tools/"      "$DST/tools/"
rsync -av --delete "$SRC/runtime/"    "$DST/runtime/"
rsync -av --delete "$SRC/workflows/"  "$DST/workflows/"
```

**Windows（PowerShell）**：

```powershell
$SRC = (Get-Location).Path
$DST = "$HOME\.openclaw\workspace"

$dirs = @("skills", "scripts", "tools", "runtime", "workflows")
foreach ($d in $dirs) {
    robocopy "$SRC\$d" "$DST\$d" /MIR /NFL /NDL
}
```

> 在项目根目录执行以上命令；如果从其他目录执行，请把 `SRC` 改成你克隆/解压后的项目根目录。不要在 skill 中写死个人电脑路径。
> **注意**：
> - `--delete` / `/MIR` 会删除目标中源没有的旧文件，确保彻底覆盖
> - 不要覆盖 workspace 自身的运行时文件：`MEMORY.md`、`SOUL.md`、`AGENTS.md`、`memory/` 等
> - SKILL.md 文件必须为 UTF-8（无 BOM）、Unix 换行符（LF）格式，否则 OpenClaw 无法解析 frontmatter
> - 原项目文件已修复（2026-05-15），安装时无需额外处理

### 安装依赖

```bash
pip install -r scripts/requirements.txt
```

### 配置云端 API Key（重要）

项目核心能力（学术文献检索、AIGC 检测/降重、自动绘图、段落优化）依赖 paper-agent 云端服务，必须配置 API Key 才能使用。

**1. 申请 API Key**

前往 [https://paper.xfyun.cn](https://paper.xfyun.cn) 注册并获取个人 API Key（`pa_xxx` 格式）。**Key 即身份**，每个用户一把独立的 key，扣费按 key 计入对应账户。

**2. 配置环境变量**

Linux / macOS：
```bash
export RESEARCH_CLOUD_API_KEY="pa_xxx"
```

Windows PowerShell：
```powershell
$env:RESEARCH_CLOUD_API_KEY = "pa_xxx"
```

如需持久化，写入 shell profile（`~/.bashrc` / `~/.zshrc`）或 Windows 系统环境变量。

**3. 切换 base_url（可选）**

默认指向公网生产环境：
```bash
export RESEARCH_CLOUD_BASE_URL="http://paper.xfyun.cn/paper_agent_v2/api/v1"
```

**4. 验证 Key 有效性**

```bash
python scripts/check_quota.py
```

预期输出：
- `{"status": "ok", "balance": <积分余额>, ...}` —— Key 有效，可以正常使用
- `{"status": "no_key", ...}` —— 未配置环境变量
- `{"status": "invalid_key", ...}` —— Key 已过期或被吊销
- `{"status": "low_balance", ...}` —— 余额不足，需要充值
- `{"status": "unreachable", ...}` —— 网络/DNS 不可达

**5. 不配置 Key 时的行为**

如果未配置 Key 或余额不足，下列能力将不可用：
- 学术文献检索（`search_papers` / `search_academic_papers`）
- AIGC 率检测与降 AIGC（`detect_aigc` / `reduce_file_aigc` / `deaigc`）
- 段落降重（`reduce_repetition`）
- 自动绘图（`draw_chart`，AntV / PlantUML / Infographic）
- 摘要关键词生成（`generate_summary_keywords`）

其余基于本地资料、模型自身能力的工作流（大纲生成、章节写作、引用校验等）不受影响。

### 验证安装

```bash
openclaw skills list | grep spark-science
```

应看到 7 个 skill 均为 `✓ ready` 状态。

## 快速开始

### 自然语言（推荐）

直接用自然语言描述任务，`spark-science-research-assistant` 会自动识别意图并启动对应工作流：

```
# 构建知识库
帮我导入这些论文到知识库
我有10篇文献需要整理

# 写论文
帮我写一篇关于社交媒体与心理健康的论文
基于现有文献生成研究假设

# 审稿投稿
帮我审阅这篇论文草稿
检测论文的AIGC风险并提供改写建议
```

### 显式调用工作流

```bash
# 知识库构建
/prose run workflows/build_kb.prose

# 文档知识抽取
/prose run workflows/extract_knowledge.prose

# 研究到初稿
/prose run workflows/research_to_draft.prose

# 审稿到投稿
/prose run workflows/review_to_submit.prose
```

## 运行时目录结构

安装并运行后，数据将分布在以下位置：

```
~/.openclaw/workspace/          # OpenClaw 工作空间（安装目标）
├── skills/                     # Skills
├── workflows/                  # Prose 工作流
├── scripts/                    # 辅助脚本
├── tools/                      # 工具
└── runtime/                    # Schema 运行时

~/.research-assistant/          # 运行时自动创建
├── user/wiki/                  # 用户级知识库（跨项目）
└── projects/{project_id}/      # 项目数据
    ├── sources/                # 来源登记
    ├── drafts/                 # 论文草稿
    ├── artifacts/              # 实验产物
    ├── review/                 # 审稿意见
    └── .progress.json          # 进度文件
```

## 进度管理

所有工作流支持断点续跑：

```bash
# 查看进度
python scripts/progress.py read --project=<project_id>

# 更新进度
python scripts/progress.py write --project=<project_id> --stage=<stage> --status=<status>
```

## 架构原则

1. **Skill = Agent 角色**：每个 Skill 代表独特的认知风格，不是任务拆分
2. **Prose 负责编排**：大阶段编排、入口路由、条件分支
3. **工具优先复用**：优先使用 OpenClaw 内置工具（read/write/edit/exec/web_fetch）
4. **.progress.json 是唯一流程状态源**
5. **格式后处理工具化**：确定性操作脚本化，避免依赖 LLM 手工改全文

## 已知问题与修复记录

- **2026-05-15**：修复 3 个 SKILL.md 文件存在 UTF-8 BOM + Windows CRLF 换行符问题（`spark-science-coder`、`spark-science-knowledge-builder`、`spark-science-reviewer`），导致 OpenClaw 无法解析 frontmatter。已统一转换为 UTF-8（无 BOM）+ LF 格式。

## 许可证

MIT-0 License
