#!/usr/bin/env python3
"""
dispatch_chapter_writer.py — chapter-writer subagent 任务 prompt 生成器

从 outline.json 读取指定章节的完整信息（含 multimodal_hints），
生成标准化的 subagent 任务描述并写入 artifacts/subagent_manifests/。

主控调用此脚本拿到 prompt 文件路径，再用文件内容发起 sessions_spawn，
不再手写 prompt，消除绘图指令遗漏的人为随意性。

用法：
    python scripts/dispatch_chapter_writer.py \\
        --project proj_xxx \\
        --chapter 3 \\
        [--registry ~/.research-assistant/projects/proj_xxx/sources/reference_registry.yaml] \\
        [--search-summary ~/.research-assistant/projects/proj_xxx/artifacts/writing/ch3_search_summary.md]

输出：
    stdout 第一行：DISPATCH_OK <manifest_path>
    或：DISPATCH_ERROR <reason>

Exit code：
    0 = 成功，manifest 文件已写入
    1 = 失败
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROJECTS_ROOT = Path.home() / ".research-assistant" / "projects"

# chart_type 推荐映射（与 outline_schema.yaml 保持一致）
_CHART_TYPE_GUIDANCE = {
    "AntV":       "统计图（折线/柱状/雷达/热力图）",
    "PlantUML":   "流程图、时序图、架构图",
    "Infographic": "模块关系图、信息图、SWOT图",
}


def _load_outline(project_root: Path) -> dict:
    path = project_root / "drafts" / "outline.json"
    if not path.exists():
        raise FileNotFoundError(f"outline.json 不存在：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _find_chapter(outline: dict, chapter_id: str) -> dict | None:
    for ch in outline.get("chapters", []):
        cid = str(ch.get("chapter_id", ch.get("id", "")))
        if cid == chapter_id:
            return ch
    return None



def _build_proposal_block(ch: dict, outline: dict) -> str:
    """当 paper_type=开题报告 时，生成开题报告专用写作约束块注入 prompt。"""
    if outline.get("paper_type") != "开题报告":
        return ""

    lines = ["## 开题报告专用写作约束（强制执行）\n"]
    lines.append("- **本文档类型为开题报告**，禁止引入“参考文献/致谢/附录”章节标题")

    sec_id = ch.get("proposal_section_id", "")
    if sec_id:
        lines.append(f"- **板块归属**：`{sec_id}`（对应 proposal_rules.yaml 标准板块）")

    req_elems = ch.get("required_elements", [])
    if req_elems:
        lines.append(f"- **必须覆盖以下要素**（逐一检查，缺失则补写）：")
        for e in req_elems:
            if isinstance(e, dict):
                kw = e.get("keyword", "")
                syns = e.get("synonyms", [])
                lines.append(f"  - `{kw}`（同义词：{', '.join(syns[:3])}{'...' if len(syns)>3 else ''}）")
            else:
                lines.append(f"  - `{e}`")

    min_ratio = ch.get("min_word_ratio")
    if min_ratio:
        lines.append(f"- **本章字数下限**：占全文 ≥ {int(min_ratio*100)}%（写作时不得过于精简）")

    forbidden = ch.get("forbidden_headings", [])
    if forbidden:
        lines.append(f"- **禁止使用的标题关键词**：{', '.join(forbidden)}")

    disc = ch.get("discipline_emphasis", "")
    if disc:
        lines.append(f"- **学科写作风格**：{disc}")

    student = ch.get("student_level", "")
    period = ch.get("research_period_months", "")
    if student:
        lines.append(f"- **用户身份**：{student}（写作深度和成果期望据此调整）")
    if period:
        lines.append(f"- **研究周期**：{period} 个月")

    cite_density = ch.get("citation_density_target", "")
    if cite_density:
        lines.append(f"- **引用密度要求**：{cite_density}")

    prop_sec_type = ch.get("proposal_section_type", "")
    if prop_sec_type:
        lines.append(f"- **章节类型**：`{prop_sec_type}`")

    if len(lines) == 1:
        return ""  # 没有有效内容则不注入

    lines.append("")
    return "\n".join(lines)


def _build_figure_block(ch: dict) -> str:
    hints = ch.get("multimodal_hints") or {}
    needs_figure = hints.get("needs_figure", False)
    figure_type = hints.get("figure_type_hint", "none")
    needs_table = hints.get("needs_table", False)

    if not needs_figure and not needs_table:
        return "本章不需要图表（outline 标注 needs_figure=false, needs_table=false）。"

    lines = ["## 图表生成要求（强制执行）\n"]

    if needs_figure:
        guidance = _CHART_TYPE_GUIDANCE.get(figure_type, "见 draw_chart 文档")
        lines.append(f"- **本章必须包含至少一张图**（outline 标注 needs_figure=true）")
        lines.append(f"- 推荐 chart_type：`{figure_type}`（{guidance}）")
        lines.append("")
        lines.append("**执行步骤（不得跳过）：**")
        lines.append("1. 写作开始时立即调用：")
        lines.append("   ```bash")
        lines.append(f"   python scripts/cloud_sdk.py draw_chart \\")
        lines.append(f"     --chart-type={figure_type} \\")
        lines.append(f"     --user-input='<图表描述>' \\")
        lines.append(f"     --request-id=ch{ch.get('chapter_id', ch.get('id', 'N'))}_chart_001")
        lines.append("   ```")
        lines.append("2. 成功拿到 image_url 后立即落盘：")
        lines.append("   ```bash")
        lines.append("   python scripts/download_charts.py \\")
        lines.append("     --project=<project_id> \\")
        lines.append("     --image-url='<image_url>' \\")
        lines.append(f"     --chart-id=ch{ch.get('chapter_id', ch.get('id', 'N'))}_chart_001 \\")
        lines.append(f"     --chart-type={figure_type} \\")
        lines.append("     --figure-description='<描述>'")
        lines.append("   ```")
        lines.append("3. 在正文中嵌入（必须紧跟图注）：")
        lines.append("   ```markdown")
        lines.append("   ![<alt文本>](artifacts/charts/<落盘后的文件名>)")
        lines.append("")
        lines.append("   **图 X-Y 标题文本**")
        lines.append("   ```")
        lines.append("4. 若 draw_chart 多次失败：整块剔除，**禁止留占位符**（如 `[图占位]`）。")
        lines.append("")

    if needs_table:
        lines.append("- **本章需要包含对比表格**（outline 标注 needs_table=true）")
        lines.append("  使用标准 Markdown 表格语法，章内表格统一编号 **表 X-Y 标题**。")

    return "\n".join(lines)


def _build_prompt(
    ch: dict,
    outline: dict,
    project_root: Path,
    registry_path: Path | None,
    search_summary_path: Path | None,
) -> str:
    ch_id = str(ch.get("chapter_id", ch.get("id", "?")))
    ch_title = ch.get("chapter_title", ch.get("title", ""))
    ch_desc = ch.get("chapter_description", ch.get("notes", ""))
    target_words = ch.get("target_words", ch.get("target_word_count", 1500))
    research_mode = ch.get("research_mode", "tool_assisted")
    phase = ch.get("phase", 1)

    subtasks_text = ""
    for st in ch.get("subtasks", []):
        sid = st.get("section_id", "")
        stitle = st.get("section_title", "")
        sdesc = st.get("description", "")
        add_mat = st.get("additional_materials", "")
        subtasks_text += f"\n- **{sid} {stitle}**：{sdesc}"
        if add_mat:
            subtasks_text += f"（{add_mat}）"

    registry_line = f"- `{registry_path}`" if registry_path and registry_path.exists() else "- （未提供，请在 sources/reference_registry.yaml 查找）"
    summary_line = f"- `{search_summary_path}`" if search_summary_path and search_summary_path.exists() else "- （未提供搜索摘要，根据已有知识写作）"

    figure_block = _build_figure_block(ch)
    proposal_block = _build_proposal_block(ch, outline)

    prompt = f"""你是 chapter-writer subagent，负责撰写以下论文章节。

## 论文信息
- **标题**：{outline.get('title', '')}
- **引用格式**：{outline.get('citation_style', 'gb_t_7714')}
- **写作语言**：中文学术论文

## 本章任务
- **章节**：第 {ch_id} 章《{ch_title}》
- **目标字数**：{target_words} 字
- **研究模式**：{research_mode}（phase={phase}）
- **章节描述**：{ch_desc}

## 小节结构{subtasks_text if subtasks_text else chr(10) + "（见章节描述）"}

## 参考资料
{registry_line}
{summary_line}

## 引用格式硬规则
- 正文引用**只能**使用 `<sup>[n]</sup>`，n 为 reference_registry.yaml 的全局 id
- **禁止**在章节末尾生成 `## 参考文献` 段（由合稿后统一生成）
- **禁止** `[Rn]`、`[[paper_id]]`、`(Author, Year)` 等其他格式

{figure_block}
{proposal_block}
## 文件写入规则
- 使用 exec + heredoc 分段写入，每段 ≤200行
- 第一段：`cat > {project_root}/drafts/chapters/chapter_{ch_id}.md << 'EOF'`
- 后续段：`cat >> {project_root}/drafts/chapters/chapter_{ch_id}.md << 'EOF'`
- **禁止使用 write 工具写入**
- 写完后执行 `wc -w {project_root}/drafts/chapters/chapter_{ch_id}.md` 确认字数 ≥ {int(target_words * 0.95)}

## 输出要求
文件头格式：
```
# {ch_id} {ch_title}

## {ch_id}.1 ...
```
"""
    return prompt.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 chapter-writer subagent 任务 prompt")
    parser.add_argument("--project", required=True, help="项目 ID")
    parser.add_argument("--chapter", required=True, help="章节 ID（如 3）")
    parser.add_argument("--registry", type=Path, default=None, help="reference_registry.yaml 路径")
    parser.add_argument("--search-summary", type=Path, default=None, help="chN_search_summary.md 路径")
    parser.add_argument("--projects-root", type=Path, default=DEFAULT_PROJECTS_ROOT)
    args = parser.parse_args()

    project_root = args.projects_root / args.project
    if not project_root.exists():
        print(f"DISPATCH_ERROR 项目目录不存在：{project_root}")
        return 1

    # 默认路径推断
    registry = args.registry or (project_root / "sources" / "reference_registry.yaml")
    search_summary = args.search_summary or (
        project_root / "artifacts" / "writing" / f"ch{args.chapter}_search_summary.md"
    )

    try:
        outline = _load_outline(project_root)
    except FileNotFoundError as e:
        print(f"DISPATCH_ERROR {e}")
        return 1

    ch = _find_chapter(outline, args.chapter)
    if ch is None:
        print(f"DISPATCH_ERROR outline.json 中找不到 chapter_id={args.chapter!r}")
        return 1

    prompt = _build_prompt(ch, outline, project_root, registry, search_summary)

    # 写入 manifest
    manifest_dir = project_root / "artifacts" / "subagent_manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest_path = manifest_dir / f"ch{args.chapter}_writer_{ts}.md"
    manifest_path.write_text(prompt, encoding="utf-8")

    print(f"DISPATCH_OK {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
