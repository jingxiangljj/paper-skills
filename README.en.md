# OpenClaw Skills — Spark Science Research Assistant

An academic paper writing assistant built on the OpenClaw Skills specification.

## Overview

An end-to-end research writing assistant covering the full workflow from knowledge base management to paper writing, literature review, research proposals, patents, technical reports, and journal submission.

**Core Skills**:
- **spark-science-research-assistant** - Smart entry router: detects user intent and launches the appropriate workflow
- **spark-science-knowledge-builder** - Knowledge base builder: ingests literature, generates Wiki pages
- **spark-science-extractor** - Extractor: pulls structured knowledge from PDFs / Word docs into the Wiki
- **spark-science-researcher** - Researcher: identifies research opportunities, proposes hypotheses, writes papers/reviews/proposals
- **spark-science-coder** - Engineer: runs data analysis, generates experiment code
- **spark-science-reviewer** - Reviewer: reviews manuscripts, detects AIGC risk
- **spark-science-text-optimizer** - Text optimizer: AIGC detection, de-AIGCing, deduplication

## Project Structure

```
paper_skills/
├── README.md
├── README.en.md
├── skills/                        # Skills directory (auto-loaded by OpenClaw)
│   ├── spark-science-research-assistant/
│   ├── spark-science-knowledge-builder/
│   ├── spark-science-extractor/
│   ├── spark-science-researcher/
│   ├── spark-science-coder/
│   ├── spark-science-reviewer/
│   └── spark-science-text-optimizer/
├── workflows/                     # OpenProse workflows
│   ├── build_kb.prose
│   ├── extract_knowledge.prose
│   ├── research_to_draft.prose
│   └── review_to_submit.prose
├── runtime/                       # Schema loader
├── tools/                         # Validation and migration tools
├── scripts/                       # Helper scripts (cloud SDK, quota probe, finalizers, validators, ...)
└── tests/                         # Test files
```

## Installation

### Prerequisites

- OpenClaw (installed and running)
- Python 3.8+
- OpenProse plugin enabled: `openclaw plugins enable open-prose`

### Install

Sync directories to your OpenClaw workspace:

```bash
SRC="$(pwd)"
DST="$HOME/.openclaw/workspace"

rsync -av --delete "$SRC/skills/"     "$DST/skills/"
rsync -av           "$SRC/scripts/"   "$DST/scripts/"
rsync -av           "$SRC/tools/"     "$DST/tools/"
rsync -av           "$SRC/runtime/"   "$DST/runtime/"
rsync -av           "$SRC/workflows/" "$DST/workflows/"
```

> Run these commands from the project root. If you run them elsewhere, set `SRC` to the cloned/extracted project root. Do not hard-code personal machine paths inside skills.
> **Note**: SKILL.md files must be UTF-8 (no BOM) with Unix line endings (LF).
> All files in this project have been fixed (2026-05-15) and are ready to install.

### Install Dependencies

```bash
pip install -r scripts/requirements.txt
```

### Configure Cloud API Key (Required)

The core capabilities — academic literature search, AIGC detection / reduction, auto chart drawing, paragraph optimization — depend on the paper-agent cloud service. An API key is required.

**1. Apply for a Key**

Register at [https://paper.xfyun.cn](https://paper.xfyun.cn) and obtain a personal API key (`pa_xxx` format). **The key is your identity** — each user gets a dedicated key, and billing is attributed to the key's owner.

**2. Set the Environment Variable**

Linux / macOS:
```bash
export RESEARCH_CLOUD_API_KEY="pa_xxx"
```

Windows PowerShell:
```powershell
$env:RESEARCH_CLOUD_API_KEY = "pa_xxx"
```

For persistence, add to `~/.bashrc` / `~/.zshrc` or Windows system environment variables.

**3. Switch base_url (Optional)**

Defaults to the public production endpoint (`http://paper.xfyun.cn/paper_agent_v2/api/v1`):
```bash
export RESEARCH_CLOUD_BASE_URL="http://paper.xfyun.cn/paper_agent_v2/api/v1"
```

**4. Verify Your Key**

```bash
python scripts/check_quota.py
```

Expected output:
- `{"status": "ok", "balance": <points>, ...}` — Key is valid, ready to use
- `{"status": "no_key", ...}` — Environment variable not set
- `{"status": "invalid_key", ...}` — Key expired or revoked
- `{"status": "low_balance", ...}` — Recharge required
- `{"status": "unreachable", ...}` — Network / DNS failure

**5. Behavior Without a Key**

The following capabilities require a valid key with sufficient balance:
- Academic literature search (`search_papers` / `search_academic_papers`)
- AIGC detection & reduction (`detect_aigc` / `reduce_file_aigc` / `deaigc`)
- Paragraph deduplication (`reduce_repetition`)
- Auto chart drawing (`draw_chart`: AntV / PlantUML / Infographic)
- Summary & keyword generation (`generate_summary_keywords`)

Workflows that rely only on local materials and model reasoning (outline generation, chapter writing, citation validation, etc.) remain available.

### Verify Installation

```bash
openclaw skills list | grep spark-science
```

All 7 skills should show `✓ ready`.

## Quick Start

### Natural Language (Recommended)

Just describe your task — `spark-science-research-assistant` will detect intent and launch the right workflow:

```
# Build knowledge base
"Ingest these papers into my knowledge base"

# Write a paper
"Write a paper on social media and mental health"

# Review & submit
"Review this paper draft for AIGC risk"
```

### Explicit Workflow

```bash
/prose run workflows/build_kb.prose
/prose run workflows/extract_knowledge.prose
/prose run workflows/research_to_draft.prose
/prose run workflows/review_to_submit.prose
```

## Changelog

- **2026-05-15**: Fixed UTF-8 BOM + CRLF line endings in 3 SKILL.md files (`spark-science-coder`, `spark-science-knowledge-builder`, `spark-science-reviewer`) that prevented OpenClaw from parsing frontmatter.

## License

MIT-0 License

## Contributing

1. Fork the repository
2. Create a feature branch (`feat/xxx`)
3. Commit your changes
4. Open a Pull Request
