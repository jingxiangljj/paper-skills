#!/usr/bin/env python3
"""Shared citation helpers."""

import re
from typing import Dict, List, Set


SUP_CITATION_RE = re.compile(r"<sup>\[(\d+)\]</sup>")


def extract_sup_ids(content: str) -> List[int]:
    """Extract unique <sup>[n]</sup> ids in first-appearance order."""
    seen: Set[int] = set()
    ordered: List[int] = []
    for match in SUP_CITATION_RE.finditer(content):
        ref_id = int(match.group(1))
        if ref_id not in seen:
            seen.add(ref_id)
            ordered.append(ref_id)
    return ordered


def format_ref_wrapper(seq: int, record: Dict, style_config: Dict) -> str:
    """Call the formatter with the display sequence as the reference id."""
    import format_references

    return format_references.format_single_reference(record, seq, style_config)
