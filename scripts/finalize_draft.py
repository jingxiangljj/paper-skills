#!/usr/bin/env python3
"""Merge outline, optional abstract, and chapter drafts into full_draft.md."""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List


BODY_START_MARKER = "<!-- BODY_START -->"
ABSTRACT_FAILED_WARNING = "<!-- WARNING: abstract generation failed, please add manually -->"
DEFAULT_BASE = Path.home() / ".research-assistant" / "projects"
TYPE_TO_FILE = {
    "论文": "paper",
    "综述": "review",
    "开题报告": "proposal",
    "专利": "patent",
    "技术报告": "report",
}


def compat_basename_for(paper_type: str) -> str:
    return f"{TYPE_TO_FILE.get(paper_type, 'paper')}_v1"


def load_progress(project_root: Path) -> Dict:
    progress_path = project_root / ".progress.json"
    if not progress_path.exists():
        return {}
    return json.loads(progress_path.read_text(encoding="utf-8"))


def persist_compat_basename(project_root: Path, compat_basename: str) -> None:
    progress_path = project_root / ".progress.json"
    if not progress_path.exists():
        return
    data = json.loads(progress_path.read_text(encoding="utf-8"))
    data["compat_basename"] = compat_basename
    progress_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def chapter_path_for(project_root: Path, chapter: Dict) -> Path:
    chapter_id = chapter.get("chapter_id", chapter.get("id", ""))
    candidates = [
        project_root / "drafts" / "chapters" / f"chapter_{chapter_id}.md",
        project_root / "drafts" / "chapters" / f"chapter_{int(chapter_id):02d}.md"
        if str(chapter_id).isdigit()
        else None,
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return candidate
    raise FileNotFoundError(f"chapter draft not found for chapter_id={chapter_id}")


def build_full_draft(project_root: Path) -> str:
    outline_path = project_root / "drafts" / "outline.json"
    outline = json.loads(outline_path.read_text(encoding="utf-8"))
    progress = load_progress(project_root)

    parts: List[str] = []
    title = outline.get("title", "").strip()
    if not title:
        raise ValueError("outline.title must not be empty; cannot finalize draft")
    parts.append(f"# {title}")

    chapters = outline.get("chapters", [])
    if not chapters:
        raise ValueError("outline.chapters is empty; nothing to merge")

    abstract_path = project_root / "drafts" / "abstract.md"
    if progress.get("abstract_failed"):
        parts.append(ABSTRACT_FAILED_WARNING)
    elif abstract_path.exists() and not progress.get("abstract_skipped"):
        abstract = abstract_path.read_text(encoding="utf-8").strip()
        if abstract:
            parts.append(abstract)

    parts.append(BODY_START_MARKER)
    for chapter in chapters:
        parts.append(chapter_path_for(project_root, chapter).read_text(encoding="utf-8").strip())

    return "\n\n".join(part for part in parts if part)


def check_manifest_gate(project_root: Path) -> list[str]:
    """检查 artifacts/subagent_manifests/ 中是否存在必要的 manifest 文件。

    读取 outline.json 确定每章预期的 subagent labels，
    返回缺失的 manifest 文件名列表（空列表表示全部存在）。

    Raises:
        RuntimeError: outline.json 存在但解析失败（内容非法 JSON 或 I/O 错误）时抛出，
                      前缀为 'MANIFEST_GATE_ERROR:'。调用方应将此视为需要人工介入的
                      意外错误，而非普通的 manifest 缺失（MANIFEST_GATE_BLOCKED）。
    """
    outline_path = project_root / "drafts" / "outline.json"
    if not outline_path.exists():
        return []  # 没有 outline 时不检查（老项目兼容）

    try:
        outline = json.loads(outline_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"MANIFEST_GATE_ERROR: outline.json 解析失败（无法确定预期的 subagent labels）：{e}\n"
            "请修复 outline.json 后重试，或传入 --skip-manifest-gate（仅用于测试/老项目兼容）。"
        ) from e
    except OSError as e:
        raise RuntimeError(
            f"MANIFEST_GATE_ERROR: 读取 outline.json 时发生 I/O 错误：{e}"
        ) from e

    manifest_dir = project_root / "artifacts" / "subagent_manifests"
    missing: list[str] = []
    for ch in outline.get("chapters", []):
        if not isinstance(ch, dict):
            continue
        chapter_id = str(ch.get("chapter_id", "")).strip()
        research_mode = ch.get("research_mode", "tool_assisted")
        roles = ("writer", "verifier") if research_mode == "no_search_summary" else ("search", "writer", "verifier")
        for role in roles:
            label = f"chapter-{chapter_id}-{role}"
            if not (manifest_dir / f"{label}.md").exists():
                missing.append(f"{label}.md")
    return missing


def finalize_draft(project_root: Path, skip_manifest_gate: bool = False) -> str:
    # Manifest gate: 确保每个 chapter subagent 在 spawn 后就已记录。
    # 如需绕过（如测试环境），传入 skip_manifest_gate=True。
    if not skip_manifest_gate:
        missing = check_manifest_gate(project_root)
        if missing:
            raise RuntimeError(
                "MANIFEST_GATE_BLOCKED: 合并前校验失败 —— 以下 subagent manifest 文件缺失：\n"
                + "\n".join(f"  ✗ artifacts/subagent_manifests/{f}" for f in missing)
                + "\n请在 spawn 每个 subagent 后立即调用 progress.py log-manifest 记录。"
            )

    outline = json.loads((project_root / "drafts" / "outline.json").read_text(encoding="utf-8"))
    compat_basename = compat_basename_for(outline.get("paper_type", ""))
    content = build_full_draft(project_root)
    output_path = project_root / "drafts" / "full_draft.md"
    output_path.write_text(content + "\n", encoding="utf-8")
    persist_compat_basename(project_root, compat_basename)
    return compat_basename


def resolve_project_root(project: str | None, project_root: Path | None) -> Path:
    if project_root is not None:
        return project_root.expanduser()
    if project:
        return DEFAULT_BASE / project
    return Path(".")


def main() -> None:
    parser = argparse.ArgumentParser(description="Finalize merged full_draft.md.")
    parser.add_argument("--project", help="project id under ~/.research-assistant/projects")
    parser.add_argument("--project-root", type=Path, default=None)
    parser.add_argument(
        "--skip-manifest-gate",
        action="store_true",
        help="跳过 subagent manifest 存在性检查（仅用于测试或老项目兼容）",
    )
    args = parser.parse_args()

    try:
        compat_basename = finalize_draft(
            resolve_project_root(args.project, args.project_root),
            skip_manifest_gate=args.skip_manifest_gate,
        )
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        sys.exit(4)
    print(f"COMPAT_BASENAME: {compat_basename}")


if __name__ == "__main__":
    main()
