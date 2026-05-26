#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
clean_paper_images.py — 检测并移除论文草稿中的无效图片块

与 clean_images.py（简单版）不同，本脚本：
  - 支持 CDN 白名单校验
  - 支持 HTTP HEAD 可达性检查
  - 去重保留最后一次出现
  - 按章节重新编号
  - 生成结构化清理报告

与 validate_figures.py（只读校验）不同，本脚本会 **修改** 论文内容。

Exit codes: 0=success, 1=I/O error, 2=bad args
"""

import re
import sys
import os
import argparse
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
from urllib.parse import urlparse

try:
    import yaml
except ImportError:
    yaml = None


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

# Matches: ![alt](url)
IMAGE_RE = re.compile(r'^(!\[([^\]]*)\]\(([^)]+)\))\s*$')

# Matches caption line: **图 X-Y 标题** or **图X-Y 标题**
CAPTION_RE = re.compile(r'^\*\*图\s*(\d+)-(\d+)\s+(.+?)\*\*\s*$')

# Placeholder indicators in URL
PLACEHOLDER_INDICATORS = ['placeholder', 'example.com', 'todo', '[image]']

# Figure reference in body text: 图 X-Y
FIGURE_REF_RE = re.compile(r'图\s*(\d+)-(\d+)')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_allowlist(path: Path) -> set:
    """Load allowed domains from cdn_allowlist.yaml."""
    if not path.exists():
        print(f"Warning: CDN allowlist not found at {path}, treating all external domains as disallowed", file=sys.stderr)
        return set()
    if yaml is None:
        print("Warning: pyyaml not installed, cannot parse CDN allowlist — treating all external domains as disallowed", file=sys.stderr)
        return set()
    with open(path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    domains = data.get('allowed_domains', []) if data else []
    return set(d.strip().lower() for d in domains if d)


def is_placeholder_url(url: str) -> bool:
    """Check if URL contains placeholder indicators."""
    url_lower = url.lower()
    for indicator in PLACEHOLDER_INDICATORS:
        if indicator in url_lower:
            return True
    return False


def is_local_path(url: str) -> bool:
    """Check if URL is a local relative path (not http/https)."""
    return not url.startswith('http://') and not url.startswith('https://')


def resolve_local_path(url: str, paper_dir: Path, project_root: Path) -> Path:
    """Resolve a local relative path to its absolute filesystem path.

    Path resolution rules:
      - artifacts/charts/...  (new convention) → relative to project_root
      - charts/...            (legacy, backwards-compat) → relative to paper_dir
      - any other local path                  → relative to paper_dir (best-effort)
    """
    if url.startswith('artifacts/charts/'):
        return project_root / url
    # Legacy charts/ prefix and any other local relative path: paper_dir-relative
    return paper_dir / url


def check_http_reachable(url: str, timeout: int = 10) -> tuple:
    """HTTP HEAD check. Returns (reachable: bool, reason: str)."""
    try:
        req = Request(url, method='HEAD')
        req.add_header('User-Agent', 'clean_paper_images/1.0')
        resp = urlopen(req, timeout=timeout)
        code = resp.getcode()
        if code >= 400:
            return False, f"HTTP {code}"
        return True, "OK"
    except HTTPError as e:
        return False, f"HTTP {e.code}"
    except (URLError, OSError, TimeoutError) as e:
        return False, f"unreachable ({type(e).__name__})"
    except Exception as e:
        return False, f"error ({e})"


def domain_of(url: str) -> str:
    """Extract lowercase domain from URL."""
    parsed = urlparse(url)
    return (parsed.hostname or '').lower()


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

class ImageBlock:
    """Represents an image line + optional caption line below it."""
    def __init__(self, line_num: int, image_line: str, alt: str, url: str,
                 caption_line: str = None, caption_line_num: int = None,
                 chapter: int = None, seq: int = None, caption_text: str = None):
        self.line_num = line_num  # 1-based
        self.image_line = image_line
        self.alt = alt
        self.url = url
        self.caption_line = caption_line
        self.caption_line_num = caption_line_num
        self.chapter = chapter
        self.seq = seq
        self.caption_text = caption_text


def parse_image_blocks(lines: list) -> list:
    """Parse all image blocks from lines. Returns list of ImageBlock."""
    blocks = []
    i = 0
    while i < len(lines):
        m = IMAGE_RE.match(lines[i])
        if m:
            full_match, alt, url = m.group(1), m.group(2), m.group(3)
            block = ImageBlock(
                line_num=i + 1,
                image_line=lines[i],
                alt=alt,
                url=url,
            )
            # Check next non-empty line for caption
            j = i + 1
            # Skip blank lines between image and caption (at most 1)
            if j < len(lines) and lines[j].strip() == '':
                j += 1
            if j < len(lines):
                cm = CAPTION_RE.match(lines[j])
                if cm:
                    block.caption_line = lines[j]
                    block.caption_line_num = j + 1
                    block.chapter = int(cm.group(1))
                    block.seq = int(cm.group(2))
                    block.caption_text = cm.group(3)
            blocks.append(block)
        i += 1
    return blocks


def classify_blocks(blocks: list, allowlist: set, paper_dir: Path,
                    project_root: Path, http_check: bool) -> tuple:
    """
    Classify each block into keep/remove categories.
    Returns (keep_list, remove_list) where each item is (block, reason).
    For duplicates: keep LAST occurrence, remove earlier ones.

    Local path resolution:
      - artifacts/charts/... → relative to project_root (new convention)
      - charts/...           → relative to paper_dir (legacy, backwards-compat)
    """
    # Phase 1: classify each block individually
    classified = []  # (block, 'keep'|reason_string)

    for block in blocks:
        url = block.url

        # Rule 1: Placeholder URL
        if is_placeholder_url(url):
            classified.append((block, 'placeholder'))
            continue

        # Rule 2/local: local path check
        if is_local_path(url):
            # Resolve based on prefix convention
            local_file = resolve_local_path(url, paper_dir, project_root)
            if not local_file.exists():
                if http_check:
                    classified.append((block, 'unreachable (local file missing)'))
                else:
                    # Without http check, only remove obvious junk (placeholders)
                    # Local missing files are still flagged
                    classified.append((block, 'unreachable (local file missing)'))
                continue
            # Local file exists — domain allowlist doesn't apply
            classified.append((block, 'keep'))
            continue

        # Rule 3: Domain not whitelisted
        domain = domain_of(url)
        if allowlist and domain not in allowlist:
            classified.append((block, f'domain not whitelisted ({domain})'))
            continue

        # Rule 2: HTTP reachability (only for remote URLs)
        if http_check:
            reachable, reason = check_http_reachable(url)
            if not reachable:
                classified.append((block, f'unreachable ({reason})'))
                continue

        classified.append((block, 'keep'))

    # Phase 2: Duplicate detection (among those marked 'keep')
    # Keep LAST occurrence, remove earlier ones
    url_last_index = {}
    for idx, (block, status) in enumerate(classified):
        if status == 'keep':
            url_last_index[block.url] = idx

    keep_list = []
    remove_list = []

    for idx, (block, status) in enumerate(classified):
        if status == 'keep':
            if url_last_index[block.url] != idx:
                # This is an earlier duplicate
                remove_list.append((block, 'duplicate'))
            else:
                keep_list.append(block)
        else:
            remove_list.append((block, status))

    return keep_list, remove_list


def remove_blocks_from_lines(lines: list, remove_list: list) -> list:
    """Remove image blocks (image line + caption line) from lines list."""
    lines_to_remove = set()
    for block, _reason in remove_list:
        # Remove image line (0-based index)
        lines_to_remove.add(block.line_num - 1)
        # Remove caption line if present
        if block.caption_line_num is not None:
            lines_to_remove.add(block.caption_line_num - 1)
            # Also remove blank line between image and caption if any
            for mid in range(block.line_num, block.caption_line_num - 1):
                if lines[mid].strip() == '':
                    lines_to_remove.add(mid)

    result = []
    for i, line in enumerate(lines):
        if i not in lines_to_remove:
            result.append(line)
    return result


def renumber_captions(lines: list) -> tuple:
    """
    Renumber figure captions sequentially within each chapter.
    Returns (new_lines, renumber_log) where renumber_log is list of
    (chapter, old_seq, new_seq) tuples.
    """
    # First pass: find all caption lines and group by chapter
    chapter_captions = {}  # chapter -> [(line_index, old_seq, caption_text)]
    for i, line in enumerate(lines):
        cm = CAPTION_RE.match(line)
        if cm:
            ch = int(cm.group(1))
            seq = int(cm.group(2))
            text = cm.group(3)
            chapter_captions.setdefault(ch, []).append((i, seq, text))

    renumber_log = []
    new_lines = list(lines)

    for ch in sorted(chapter_captions.keys()):
        entries = chapter_captions[ch]
        for new_seq_0based, (line_idx, old_seq, text) in enumerate(entries):
            new_seq = new_seq_0based + 1
            if old_seq != new_seq:
                renumber_log.append((ch, old_seq, new_seq))
                new_lines[line_idx] = f'**图 {ch}-{new_seq} {text}**\n'

    return new_lines, renumber_log


def generate_report(source_path: str, output_path: str, blocks: list,
                    keep_list: list, remove_list: list,
                    renumber_log: list) -> str:
    """Generate cleanup report markdown."""
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    # Categorize removals
    removed_placeholder = [(b, r) for b, r in remove_list if 'placeholder' in r]
    removed_unreachable = [(b, r) for b, r in remove_list if 'unreachable' in r]
    removed_domain = [(b, r) for b, r in remove_list if 'domain not whitelisted' in r]
    removed_duplicate = [(b, r) for b, r in remove_list if r == 'duplicate']

    lines = []
    lines.append('# Image Cleanup Report\n')
    lines.append(f'**Source**: {source_path}\n')
    lines.append(f'**Output**: {output_path}\n')
    lines.append(f'**Run at**: {now}\n')
    lines.append('\n## Summary\n')
    lines.append(f'- Total images scanned: {len(blocks)}\n')
    lines.append(f'- Kept: {len(keep_list)}\n')
    lines.append(f'- Removed (placeholder): {len(removed_placeholder)}\n')
    lines.append(f'- Removed (unreachable): {len(removed_unreachable)}\n')
    lines.append(f'- Removed (domain not whitelisted): {len(removed_domain)}\n')
    lines.append(f'- Removed (duplicate): {len(removed_duplicate)}\n')
    lines.append(f'- Renumbered: {len(renumber_log)}\n')
    lines.append('\n## Details\n')

    if removed_placeholder:
        lines.append('\n### Removed (placeholder)\n')
        for block, reason in removed_placeholder:
            lines.append(f'- Line {block.line_num}: `{block.image_line.strip()}` — placeholder URL\n')
            if block.caption_line:
                lines.append(f'  Caption: `{block.caption_line.strip()}`\n')

    if removed_unreachable:
        lines.append('\n### Removed (unreachable)\n')
        for block, reason in removed_unreachable:
            lines.append(f'- Line {block.line_num}: `{block.image_line.strip()}` — {reason}\n')
            if block.caption_line:
                lines.append(f'  Caption: `{block.caption_line.strip()}`\n')

    if removed_domain:
        lines.append('\n### Removed (domain not whitelisted)\n')
        for block, reason in removed_domain:
            lines.append(f'- Line {block.line_num}: `{block.image_line.strip()}` — {reason}\n')
            if block.caption_line:
                lines.append(f'  Caption: `{block.caption_line.strip()}`\n')

    if removed_duplicate:
        lines.append('\n### Removed (duplicate)\n')
        for block, reason in removed_duplicate:
            lines.append(f'- Line {block.line_num}: `{block.image_line.strip()}` — earlier duplicate (last occurrence kept)\n')
            if block.caption_line:
                lines.append(f'  Caption: `{block.caption_line.strip()}`\n')

    if renumber_log:
        lines.append('\n### Renumbered\n')
        for ch, old_seq, new_seq in renumber_log:
            lines.append(f'- Chapter {ch}: 图 {ch}-{old_seq} → 图 {ch}-{new_seq}\n')

    if not remove_list and not renumber_log:
        lines.append('\nNo changes were necessary.\n')

    lines.append('\n---\n')
    lines.append('*Note: Cross-references in body text (e.g., "如图 3-2 所示") are NOT updated automatically. Please review manually.*\n')

    return ''.join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description='检测并移除论文草稿中的无效图片块',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('--paper', required=True, help='输入论文文件路径')
    parser.add_argument('--output', required=True, help='输出论文文件路径')
    parser.add_argument('--report', required=True, help='清理报告输出路径')
    parser.add_argument('--cdn-allowlist',
                        default='runtime/config/cdn_allowlist.yaml',
                        help='CDN 域名白名单 YAML (default: runtime/config/cdn_allowlist.yaml)')
    parser.add_argument('--no-http-check', action='store_true',
                        help='跳过 HTTP HEAD 检查，仅移除明显无效项（占位符、非白名单域名）')
    parser.add_argument('--project-root', default=None,
                        help='项目根目录（用于解析 artifacts/charts/ 本地相对路径；'
                             '未传时从 paper 路径推断 paper.parent.parent）')

    args = parser.parse_args()

    paper_path = Path(os.path.expanduser(args.paper))
    output_path = Path(os.path.expanduser(args.output))
    report_path = Path(os.path.expanduser(args.report))
    allowlist_path = Path(os.path.expanduser(args.cdn_allowlist))

    # Resolve project_root: explicit --project-root, else inferred from paper path
    # (drafts/paper.md → project_root = paper.parent.parent)
    if args.project_root:
        project_root = Path(os.path.expanduser(args.project_root))
    else:
        project_root = paper_path.parent.parent

    # Validate args
    if not paper_path.exists():
        print(f"Error: paper file not found: {paper_path}", file=sys.stderr)
        sys.exit(2)

    # Read paper
    try:
        content = paper_path.read_text(encoding='utf-8')
    except Exception as e:
        print(f"Error: failed to read paper: {e}", file=sys.stderr)
        sys.exit(1)

    # Load allowlist
    allowlist = load_allowlist(allowlist_path)

    # Parse
    lines = content.splitlines(keepends=True)
    # Ensure last line has newline for consistent processing
    if lines and not lines[-1].endswith('\n'):
        lines[-1] += '\n'

    blocks = parse_image_blocks(lines)
    paper_dir = paper_path.parent

    http_check = not args.no_http_check

    # Classify
    keep_list, remove_list = classify_blocks(blocks, allowlist, paper_dir, project_root, http_check)

    # Remove
    if remove_list:
        cleaned_lines = remove_blocks_from_lines(lines, remove_list)
    else:
        cleaned_lines = list(lines)

    # Renumber
    cleaned_lines, renumber_log = renumber_captions(cleaned_lines)

    # Generate report
    report_content = generate_report(
        source_path=str(paper_path.name),
        output_path=str(output_path.name),
        blocks=blocks,
        keep_list=keep_list,
        remove_list=remove_list,
        renumber_log=renumber_log,
    )

    # Atomic write: output
    try:
        tmp_output = output_path.with_suffix(output_path.suffix + '.tmp')
        tmp_output.write_text(''.join(cleaned_lines), encoding='utf-8')
        # On Windows, need to remove target first if it exists
        if output_path.exists():
            output_path.unlink()
        tmp_output.rename(output_path)
    except Exception as e:
        print(f"Error: failed to write output: {e}", file=sys.stderr)
        # Clean up tmp if it exists
        if tmp_output.exists():
            tmp_output.unlink()
        sys.exit(1)

    # Write report
    try:
        tmp_report = report_path.with_suffix(report_path.suffix + '.tmp')
        tmp_report.write_text(report_content, encoding='utf-8')
        if report_path.exists():
            report_path.unlink()
        tmp_report.rename(report_path)
    except Exception as e:
        print(f"Error: failed to write report: {e}", file=sys.stderr)
        if tmp_report.exists():
            tmp_report.unlink()
        sys.exit(1)

    # Stdout protocol
    removed_placeholder = len([1 for _, r in remove_list if 'placeholder' in r])
    removed_unreachable = len([1 for _, r in remove_list if 'unreachable' in r])
    removed_domain = len([1 for _, r in remove_list if 'domain not whitelisted' in r])
    removed_duplicate = len([1 for _, r in remove_list if r == 'duplicate'])

    print("CLEAN_RESULT: OK")
    print(f"kept={len(keep_list)}")
    print(f"removed_unreachable={removed_unreachable + removed_domain}")
    print(f"removed_placeholder={removed_placeholder}")
    print(f"removed_duplicate={removed_duplicate}")
    print(f"renumbered={len(renumber_log)}")

    sys.exit(0)


if __name__ == '__main__':
    main()
