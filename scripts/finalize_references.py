#!/usr/bin/env python3
"""Create display-sequence final draft and citation number map."""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import format_references
from citation_utils import SUP_CITATION_RE, extract_sup_ids, format_ref_wrapper
from finalize_draft import BODY_START_MARKER


DEFAULT_BASE = Path.home() / ".research-assistant" / "projects"
ABSTRACT_FAILED_WARNING_RE = re.compile(
    r"^\s*<!--\s*(?:ABSTRACT_FAILED|abstract_failed|abstract failed warning|WARNING:\s*abstract generation failed).*?-->\s*$\n?",
    re.IGNORECASE | re.MULTILINE,
)
REFERENCE_HEADING_RE = re.compile(r"(?m)^\s*##\s*(?:\u53c2\u8003\u6587\u732e|References)\s*$")


def load_outline(project_root: Path) -> Dict:
    return json.loads((project_root / "drafts" / "outline.json").read_text(encoding="utf-8"))


def load_registry(project_root: Path) -> List[Dict]:
    registry_path = project_root / "sources" / "reference_registry.yaml"
    data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    return data or []


def load_style_config(style_name: str) -> Dict:
    all_styles = format_references.load_citation_styles()
    if style_name not in all_styles:
        raise ValueError(f"unknown citation style: {style_name}")
    return all_styles[style_name]


def remove_abstract_failed_warning(front_matter: str) -> str:
    return ABSTRACT_FAILED_WARNING_RE.sub("", front_matter).strip()


def remap_body_citations(body: str, ordered_ids: List[int]) -> Tuple[str, Dict[int, int]]:
    id_to_seq = {old_id: idx for idx, old_id in enumerate(ordered_ids, start=1)}

    def replace(match: re.Match[str]) -> str:
        old_id = int(match.group(1))
        return f"<sup>[{id_to_seq[old_id]}]</sup>"

    return SUP_CITATION_RE.sub(replace, body), id_to_seq


def build_references_block(ordered_ids: List[int], registry_map: Dict[str, Dict], style_config: Dict) -> str:
    lines = ["## 参考文献"]
    for new_seq, old_id in enumerate(ordered_ids, start=1):
        record = registry_map.get(str(old_id))
        if record is None:
            raise KeyError(f"registry_id={old_id} not found in reference registry")
        lines.append(format_ref_wrapper(new_seq, record, style_config))
    return "\n\n".join(lines)


def build_citation_map(ordered_ids: List[int], registry_map: Dict[str, Dict]) -> Dict:
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_registry": "sources/reference_registry.yaml",
        "total_cited": len(ordered_ids),
        "entries": [
            {
                "display_seq": idx,
                "registry_id": old_id,
                "title": registry_map[str(old_id)].get("title", ""),
            }
            for idx, old_id in enumerate(ordered_ids, start=1)
        ],
    }


def validate_citation_map(map_data: Dict, registry_map: Dict[str, Dict]) -> None:
    entries = map_data.get("entries", [])
    if map_data.get("total_cited") != len(entries):
        raise ValueError("total_cited must match entries length")
    seen_registry_ids: set[int] = set()
    for idx, entry in enumerate(entries):
        if entry.get("display_seq") != idx + 1:
            raise ValueError(f"display_seq is not contiguous at entry {idx}")
        registry_id = entry.get("registry_id")
        if str(registry_id) not in registry_map:
            raise ValueError(f"registry_id={registry_id} is not in registry")
        if registry_id in seen_registry_ids:
            raise ValueError(f"registry_id={registry_id} is duplicated in citation map")
        seen_registry_ids.add(registry_id)
        if not entry.get("title"):
            raise ValueError(f"entry {idx} is missing title")


def finalize_references(project_root: Path) -> Dict:
    full_draft_path = project_root / "drafts" / "full_draft.md"
    content = full_draft_path.read_text(encoding="utf-8")
    if BODY_START_MARKER not in content:
        raise ValueError("full_draft.md is missing BODY_START marker")

    front_matter, body = content.split(BODY_START_MARKER, 1)
    front_matter = remove_abstract_failed_warning(front_matter)
    if SUP_CITATION_RE.search(front_matter):
        raise ValueError("front matter must not contain citations; remove citations from title/abstract")
    if REFERENCE_HEADING_RE.search(body):
        raise ValueError(
            "full_draft.md must not contain an existing reference list; "
            "re-run from the registry-id draft before finalize_references.py"
        )

    ordered_ids = extract_sup_ids(body)
    new_body, _ = remap_body_citations(body, ordered_ids)

    registry = load_registry(project_root)
    registry_map = {str(record["id"]): record for record in registry if "id" in record}
    outline = load_outline(project_root)
    # DEFAULT: must match runtime/schema/outline_schema.yaml.
    style_name = outline.get("citation_style") or "gb_t_7714"
    style_config = load_style_config(style_name)

    references_block = build_references_block(ordered_ids, registry_map, style_config)
    final_content = "\n\n".join(
        part for part in [front_matter.strip(), new_body.strip(), references_block] if part
    )

    output_path = project_root / "drafts" / "full_draft_final.md"
    output_path.write_text(final_content + "\n", encoding="utf-8")

    map_data = build_citation_map(ordered_ids, registry_map)
    validate_citation_map(map_data, registry_map)
    map_path = project_root / "artifacts" / "citation_number_map.yaml"
    map_path.parent.mkdir(parents=True, exist_ok=True)
    map_path.write_text(yaml.safe_dump(map_data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return map_data


def resolve_project_root(project: str | None, project_root: Path | None) -> Path:
    if project_root is not None:
        return project_root.expanduser()
    if project:
        return DEFAULT_BASE / project
    return Path(".")


def main() -> None:
    parser = argparse.ArgumentParser(description="Finalize references for full_draft.md.")
    parser.add_argument("--project", help="project id under ~/.research-assistant/projects")
    parser.add_argument("--project-root", type=Path, default=None)
    args = parser.parse_args()

    finalize_references(resolve_project_root(args.project, args.project_root))


if __name__ == "__main__":
    main()
