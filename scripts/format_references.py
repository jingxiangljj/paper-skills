#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
参考文献格式化脚本（v2，调试/库复用工具）
处理 <sup>[n]</sup> 格式引用，基于 citation_styles.yaml 模板生成参考文献列表。
正式 v1.9 pipeline 使用 finalize_references.py，本脚本不再作为 workflow 后处理步骤调用。

用法:
  python scripts/format_references.py \
    --input path/to/full_draft.md \
    --output path/to/full_draft_debug.md \
    --registry path/to/reference_registry.yaml \
    --style gb_t_7714

  python scripts/format_references.py \
    --input path/to/full_draft.md \
    --output path/to/full_draft_debug.md \
    --registry path/to/reference_registry.yaml \
    --outline path/to/outline.json
"""

import re
import sys
import json
import argparse
from pathlib import Path
from typing import Dict, List, Optional, Set

from citation_utils import extract_sup_ids

try:
    import yaml
except ImportError:
    print("Error: pyyaml is required. Install with: pip install pyyaml", file=sys.stderr)
    sys.exit(1)

# Repo root (scripts/ is one level below)
REPO_ROOT = Path(__file__).resolve().parent.parent
CITATION_STYLES_PATH = REPO_ROOT / "runtime" / "schema" / "citation_styles.yaml"

# source_type → template key mapping
SOURCE_TYPE_MAP = {
    "论文": "journal",
    "书籍": "book",
    "网页": "web",
    "报告": "report",
    "官方文件": "report",
    "学位论文": "thesis",
    "其他": "journal",
}


def contains_cjk(text: str) -> bool:
    """Check if text contains CJK (Chinese/Japanese/Korean) characters."""
    for ch in text:
        cp = ord(ch)
        if (0x4E00 <= cp <= 0x9FFF or
            0x3400 <= cp <= 0x4DBF or
            0xF900 <= cp <= 0xFAFF or
            0x2E80 <= cp <= 0x2EFF or
            0x3000 <= cp <= 0x303F):
            return True
    return False


def load_citation_styles() -> Dict:
    """Load citation_styles.yaml from the repo."""
    if not CITATION_STYLES_PATH.exists():
        print(f"Error: citation_styles.yaml not found at {CITATION_STYLES_PATH}", file=sys.stderr)
        sys.exit(1)
    with open(CITATION_STYLES_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_registry(registry_path: Path) -> List[Dict]:
    """Load reference_registry.yaml and return list of records."""
    if not registry_path.exists():
        print(f"Error: Registry file not found: {registry_path}", file=sys.stderr)
        sys.exit(1)
    with open(registry_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        return []
    if not isinstance(data, list):
        print(f"Error: Registry must be a YAML list, got {type(data).__name__}", file=sys.stderr)
        sys.exit(1)
    return data


def resolve_style(args) -> str:
    """Resolve citation style from --style, --outline, or fallback."""
    # Priority 1: explicit --style flag
    if args.style:
        return args.style
    # Priority 2: citation_style from outline.json
    if args.outline:
        outline_path = Path(args.outline)
        if outline_path.exists():
            try:
                with open(outline_path, "r", encoding="utf-8") as f:
                    outline = json.load(f)
                style = outline.get("citation_style")
                if style:
                    return style
            except (json.JSONDecodeError, OSError) as e:
                print(f"Warning: Failed to read outline: {e}", file=sys.stderr)
    # Priority 3: fallback
    return "gb_t_7714"


def truncate_authors(authors_str: str, style_config: Dict) -> str:
    """Apply author truncation rules based on style config."""
    max_authors = style_config.get("max_authors", 3)
    field_sep = style_config.get("field_separator", ", ")
    author_suffix = style_config.get("author_suffix", ", et al.")
    author_suffix_en = style_config.get("author_suffix_en", author_suffix)

    # Split by the style's field_separator first, then try common separators
    separators = [field_sep, ", ", "、", " and "]
    parts = None
    used_sep = field_sep
    for sep in separators:
        candidate = authors_str.split(sep)
        if len(candidate) > 1:
            parts = candidate
            used_sep = sep
            break
    if parts is None:
        # Single author or unrecognized separator
        return authors_str

    if len(parts) <= max_authors:
        return authors_str

    # Truncate
    kept = parts[:max_authors]
    # Determine suffix based on language
    if contains_cjk(authors_str):
        suffix = author_suffix
    else:
        suffix = author_suffix_en

    return used_sep.join(kept) + suffix


def format_single_reference(record: Dict, ref_id: int, style_config: Dict) -> str:
    """Format a single reference record using the style template."""
    source_type = record.get("source_type", "其他")
    template_key = SOURCE_TYPE_MAP.get(source_type, "journal")
    if source_type == "其他":
        print(f"WARNING: Reference [{ref_id}] has source_type='其他', using journal template",
              file=sys.stderr)

    templates = style_config.get("templates", {})
    template = templates.get(template_key, templates.get("journal", "[{id}] {authors}. {title}. {year}."))

    # Prepare authors with truncation
    authors_raw = record.get("authors", "")
    authors = truncate_authors(authors_raw, style_config)

    # Build field values — missing fields become empty string
    fields = {
        "id": str(ref_id),
        "authors": authors,
        "title": record.get("title", ""),
        "year": record.get("year", ""),
        "venue": record.get("venue", ""),
        "publisher": record.get("publisher", ""),
        "url": record.get("url", ""),
        "doi": record.get("doi", ""),
        "volume": record.get("volume", ""),
        "issue": record.get("issue", ""),
        "pages": record.get("pages", ""),
        "access_date": record.get("access_date", ""),
        "doi_or_url": record.get("doi") or record.get("url", ""),
    }

    # Format template — use safe substitution (missing keys → empty)
    result = template
    for key, val in fields.items():
        result = result.replace("{" + key + "}", str(val) if val else "")

    # Clean up artifacts from empty fields: double spaces, trailing commas, empty parens
    result = re.sub(r"\(\)", "", result)
    result = re.sub(r",\s*,", ",", result)
    result = re.sub(r"\s{2,}", " ", result)
    result = result.strip()

    return result


def remove_existing_references(content: str) -> str:
    """Remove ALL existing '## 参考文献' / '## References' blocks from the paper.

    修复 Bug 4：保留删除位置前的单个换行，避免吞掉前一章末尾与下一章标题之间的空行。
    例如：'内容<sup>[1]</sup>\\n\\n## 参考文献\\n...\\n## 第二章' 删除后应保留 '内容<sup>[1]</sup>\\n\\n## 第二章'。
    同时支持英文标题 '## References'，与 finalize_references.py 中 REFERENCE_HEADING_RE 的覆盖范围保持一致。
    """
    # 1. 匹配并删除 `## 参考文献` 或 `## References` 段：
    #    从标题行到下一个 `## ` 标题或文件末尾；使用非贪婪匹配 + 前瞻不消耗下一个 `## ` 标题
    pattern = r"##\s+(?:参考文献|References)\s*\n(?:(?!^## ).)*"
    content = re.sub(pattern, "", content, flags=re.MULTILINE | re.DOTALL)
    # 2. 把因删除产生的连续 3+ 换行压缩到 2 个换行（保留段落分隔，但不留多余空行）
    content = re.sub(r"\n{3,}", "\n\n", content)
    return content.rstrip()


def generate_references_section(
    ref_ids: List[int],
    registry: List[Dict],
    style_config: Dict,
) -> str:
    """Generate the full ## 参考文献 section."""
    # Build id → record lookup
    registry_map: Dict[int, Dict] = {}
    for rec in registry:
        rec_id = rec.get("id")
        if rec_id is not None:
            registry_map[int(rec_id)] = rec

    lines = ["\n\n## 参考文献\n"]

    if not ref_ids:
        lines.append("\n（正文中未检测到 <sup>[n]</sup> 格式的引用标记）\n")
        return "".join(lines)

    for ref_id in ref_ids:
        record = registry_map.get(ref_id)
        if record is None:
            print(f"WARNING: Reference [{ref_id}] not found in registry", file=sys.stderr)
            lines.append(f"\n[{ref_id}] [未找到引用 {ref_id} 的登记记录]\n")
            continue
        formatted = format_single_reference(record, ref_id, style_config)
        lines.append(f"\n{formatted}\n")

    return "".join(lines)


def main():
    parser = argparse.ArgumentParser(description="参考文献格式化脚本（<sup>[n]</sup> 格式）")
    parser.add_argument("--input", required=True, help="输入论文文件路径")
    parser.add_argument("--output", required=True, help="输出论文文件路径")
    parser.add_argument("--registry", required=True, help="reference_registry.yaml 路径")
    parser.add_argument("--style", default=None, help="引用样式 (gb_t_7714 / apa / ieee)")
    parser.add_argument("--outline", default=None, help="outline.json 路径（读取 citation_style 字段）")

    args = parser.parse_args()

    input_file = Path(args.input)
    output_file = Path(args.output)
    registry_path = Path(args.registry)

    # Load citation styles
    all_styles = load_citation_styles()

    # Resolve which style to use
    style_name = resolve_style(args)
    if style_name not in all_styles:
        print(f"Error: Unknown style '{style_name}'. Available: "
              f"{[k for k in all_styles if k != 'source_type_mapping']}",
              file=sys.stderr)
        sys.exit(1)
    style_config = all_styles[style_name]

    # Load registry
    registry = load_registry(registry_path)

    # Read input paper
    try:
        with open(input_file, "r", encoding="utf-8") as f:
            content = f.read()
    except OSError as e:
        print(f"Error: Failed to read input file: {e}", file=sys.stderr)
        sys.exit(1)

    # Extract referenced IDs
    ref_ids = extract_sup_ids(content)
    print(f"Found {len(ref_ids)} unique references in paper", file=sys.stderr)

    # Remove existing reference sections
    content = remove_existing_references(content)

    # Generate new references section
    references_section = generate_references_section(ref_ids, registry, style_config)
    content += references_section

    # Write output
    try:
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(content)
    except OSError as e:
        print(f"Error: Failed to write output file: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Generated {len(ref_ids)} references in {style_name} format", file=sys.stderr)

    # === 引用对账检查 ===
    found_ids: Set[int] = set(ref_ids)
    registry_ids: Set[int] = set()
    for rec in registry:
        rec_id = rec.get("id")
        if rec_id is not None:
            registry_ids.add(int(rec_id))

    missing_in_registry = found_ids - registry_ids
    unused_in_paper = registry_ids - found_ids

    print("=== 引用对账报告 ===", file=sys.stderr)
    print(f"正文引用编号（共 {len(found_ids)} 个）: {sorted(found_ids)}", file=sys.stderr)
    print(f"Registry 编号（共 {len(registry_ids)} 个）: {sorted(registry_ids)}", file=sys.stderr)
    if missing_in_registry:
        print(f"❌ 正文引用但 Registry 无记录（{len(missing_in_registry)} 个）: {sorted(missing_in_registry)}", file=sys.stderr)
    else:
        print("❌ 正文引用但 Registry 无记录（0 个）: 无", file=sys.stderr)
    if unused_in_paper:
        print(f"ℹ️  Registry 有记录但正文未引用（{len(unused_in_paper)} 个）: {sorted(unused_in_paper)}", file=sys.stderr)
    else:
        print("ℹ️  Registry 有记录但正文未引用（0 个）: 无", file=sys.stderr)

    if missing_in_registry:
        print("CITATION_AUDIT_RESULT: MISMATCH")
    else:
        print("CITATION_AUDIT_RESULT: OK")


if __name__ == "__main__":
    main()
