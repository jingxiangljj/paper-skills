"""citation_check.py — 引用完整性校验工具。

用途：
    扫描指定项目的 drafts/chapters/*.md 和 reference_registry.yaml，
    双向校验引用与登记的一致性。

输出协议（强制约束，见 P0_implementation_plan.md 第 6.2 节）：
    stdout 顶部必须输出三行机器友好前缀：
        CITATION_CHECK_RESULT: HARD_ERROR | SOFT_WARNING | PASS
        HARD_ERROR_COUNT: N
        SOFT_WARNING_COUNT: N

    然后是详细错误清单。

Exit code：
    HARD_ERROR → 1
    SOFT_WARNING / PASS → 0

用法：
    # 校验项目（默认从 ~/.research-assistant/projects/{id}/）
    python tools/citation_check.py --project proj_001

    # 直接指定 registry 和章节路径（便于测试）
    python tools/citation_check.py \
        --registry tests/fixtures/good_registry.yaml \
        --chapter  tests/fixtures/sample_chapter.md

    # 新增检查标志
    python tools/citation_check.py --project proj_001 --warn-frequency 5
    python tools/citation_check.py --project proj_001 --check-placeholders
    python tools/citation_check.py --project proj_001 --check-duplicate-sections
    python tools/citation_check.py --project proj_001 \
        --check-research-mode --outline drafts/outline.json --scan-merged
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

# 兜底 UTF-8 输出（Windows PowerShell 默认 codepage 可能不是 65001）
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from runtime import loader  # noqa: E402


CITATION_PATTERN = re.compile(r"<sup>\[(\d+)\]</sup>")
REFERENCE_HEADING_PATTERN = re.compile(r"^##\s+参考文献\s*$", re.MULTILINE)
REFERENCE_ITEM_PATTERN = re.compile(r"^\s*\[(\d+)\]")


# ============================================================================
# 错误模型
# ============================================================================
class Issue:
    def __init__(self, kind: str, code: str, message: str, location: str = ""):
        # kind: "hard" 或 "soft"
        self.kind = kind
        self.code = code
        self.message = message
        self.location = location

    def format(self) -> str:
        loc = f" 位置：{self.location}" if self.location else ""
        return f"[{self.code}]{loc}\n     {self.message}"


# ============================================================================
# 数据加载
# ============================================================================
def load_registry(path: Path) -> tuple[list[dict[str, Any]], list[Issue]]:
    """加载 reference_registry.yaml，返回 (records, issues)。

    YAML 文件本身的解析错误以 hard 报错。
    """
    issues: list[Issue] = []
    if not path.exists():
        issues.append(
            Issue(
                "hard",
                "E_REGISTRY_MISSING",
                f"找不到 registry 文件：{path}",
                str(path),
            )
        )
        return [], issues

    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or []
    except yaml.YAMLError as e:
        issues.append(
            Issue("hard", "E_REGISTRY_YAML_PARSE", f"YAML 解析失败：{e}", str(path))
        )
        return [], issues

    # 支持两种格式：
    # 1. 纯数组（正常格式）
    # 2. migrate_registry.py 为 B/C/D 类项目生成的 {"_meta": ..., "records": [...]} 格式
    if isinstance(data, dict) and "records" in data:
        data = data["records"] or []

    if not isinstance(data, list):
        issues.append(
            Issue(
                "hard",
                "E_REGISTRY_NOT_LIST",
                f"registry 应为 YAML 数组（或含 records 键的字典），实际为 {type(data).__name__}",
                str(path),
            )
        )
        return [], issues

    return data, issues


def collect_chapter_citations(chapter_paths: list[Path]) -> dict[int, list[str]]:
    """扫描章节文件，返回 {id: [出现位置, ...]}。"""
    found: dict[int, list[str]] = {}
    for ch_path in chapter_paths:
        if not ch_path.exists():
            continue
        text = ch_path.read_text(encoding="utf-8")
        for match in CITATION_PATTERN.finditer(text):
            cid = int(match.group(1))
            line_no = text[: match.start()].count("\n") + 1
            found.setdefault(cid, []).append(f"{ch_path.name}:第{line_no}行")
    return found


def collect_ordered_citations(draft_path: Path) -> list[int]:
    """Return unique citation numbers in first-appearance order from one draft."""
    if not draft_path.exists():
        return []
    text = draft_path.read_text(encoding="utf-8")
    ordered: list[int] = []
    seen: set[int] = set()
    for match in CITATION_PATTERN.finditer(text):
        cid = int(match.group(1))
        if cid not in seen:
            seen.add(cid)
            ordered.append(cid)
    return ordered


# ============================================================================
# 校验逻辑
# ============================================================================
def validate_registry_records(
    records: list[dict[str, Any]], registry_path: Path
) -> list[Issue]:
    """对每条 record 做 schema 校验 + 检查 id 重复。"""
    issues: list[Issue] = []

    # 1) 每条记录的 schema 校验
    for idx, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            issues.append(
                Issue(
                    "hard",
                    "E_REGISTRY_ITEM_NOT_DICT",
                    f"第 {idx} 条记录不是字典，实际为 {type(record).__name__}",
                    f"{registry_path}:第{idx}条",
                )
            )
            continue

        # unknown_field_* 是 migrate_registry 迁移中间产物，将其分离为软警告而非硬错误
        unknown_keys = [k for k in record if k.startswith("unknown_field_")]
        clean_record = {k: v for k, v in record.items() if not k.startswith("unknown_field_")}

        errors = loader.validate_record("reference", clean_record)
        for err in errors:
            issues.append(
                Issue(
                    "hard",
                    "E_REGISTRY_FIELD",
                    err,
                    f"{registry_path}:第{idx}条 (id={record.get('id', '?')})",
                )
            )

        for uk in unknown_keys:
            issues.append(
                Issue(
                    "soft",
                    "W_UNKNOWN_FIELD",
                    f"id={record.get('id', '?')} 包含迁移中间字段 '{uk}'，"
                    f"请到 tools/field_mapping.yaml 添加映射或手工删除该字段",
                    f"{registry_path}:第{idx}条",
                )
            )

    # 2) id 重复检测
    ids = [r.get("id") for r in records if isinstance(r, dict) and r.get("id") is not None]
    duplicates = [item for item, count in Counter(ids).items() if count > 1]
    for dup in duplicates:
        issues.append(
            Issue(
                "hard",
                "E_REGISTRY_DUPLICATE_ID",
                f"id={dup} 在 registry 中重复出现",
                str(registry_path),
            )
        )

    return issues


def cross_check(
    records: list[dict[str, Any]], chapter_citations: dict[int, list[str]]
) -> list[Issue]:
    """双向校验：
    - 正文有但 registry 无 → HARD_ERROR (E_ORPHAN_CITATION)
    - registry 有但正文无 → SOFT_WARNING (W_UNUSED_REFERENCE)
    """
    issues: list[Issue] = []
    registry_ids = {r["id"] for r in records if isinstance(r, dict) and "id" in r}
    cited_ids = set(chapter_citations.keys())

    # 孤立引用
    for orphan in sorted(cited_ids - registry_ids):
        locations = ", ".join(chapter_citations[orphan][:3])
        more = "" if len(chapter_citations[orphan]) <= 3 else f"（共 {len(chapter_citations[orphan])} 处）"
        issues.append(
            Issue(
                "hard",
                "E_ORPHAN_CITATION",
                f"正文引用编号 [{orphan}] 在 registry 中不存在；"
                f"建议在 registry 添加 id={orphan} 的条目，或修正正文引用编号",
                f"{locations}{more}",
            )
        )

    # 未使用引用
    for unused in sorted(registry_ids - cited_ids):
        issues.append(
            Issue(
                "soft",
                "W_UNUSED_REFERENCE",
                f"registry 中 id={unused} 的引用未在正文中使用",
            )
        )

    return issues


def check_verified_status(records: list[dict[str, Any]]) -> list[Issue]:
    """所有 verified_status='待核验' 都附软警告。"""
    issues: list[Issue] = []
    for r in records:
        if not isinstance(r, dict):
            continue
        if r.get("verified_status") == "待核验":
            issues.append(
                Issue(
                    "soft",
                    "W_NEEDS_VERIFICATION",
                    f"id={r.get('id', '?')} 的引用 verified_status 为 '待核验'，建议核验原文",
                )
            )
    return issues


# ============================================================================
# 新增校验：--warn-frequency / --check-research-mode / --check-placeholders
#            / --check-duplicate-sections
# ============================================================================

PLACEHOLDER_PATTERNS = [
    re.compile(r"\[参考文献占位\]"),
    re.compile(r"\[待补充\]"),
    re.compile(r"\[citation needed\]", re.IGNORECASE),
    re.compile(r"\[TODO", re.IGNORECASE),
]

NONSTANDARD_CITATION_PATTERNS = [
    re.compile(r"(?<!<sup>)\[R\d+\](?!</sup>)", re.IGNORECASE),
    re.compile(r"\[\[[A-Za-z0-9_-]+\]\]"),
    re.compile(r"<sup>(?:\[[^\]]+\])*\[[A-Za-z]+\d*\](?:\[[^\]]+\])*</sup>", re.IGNORECASE),
]

# 补充引用格式模式：覆盖两种降级写法
# 1. <sup>[补充-N]</sup>  —— 正文中带 sup 标签的降级格式
# 2. [补充-N]            —— 无 sup 标签的裸格式（chapter-writer 极端降级时出现）
# 利用负向后顾 (?<!<sup>) 排除已被第 1 段匹配的 <sup>[补充-N] 部分，
# 避免将 <sup>[补充-1]</sup> 内的 [补充-1] 部分重复报告。
SUPPLEMENTAL_CITATION_PATTERN = re.compile(
    r"<sup>\[补充-\d+\]</sup>|(?<!<sup>)\[补充-\d+\]"
)


def check_citation_frequency(
    chapter_paths: list[Path], threshold: int
) -> list[Issue]:
    """检查单个章节中同一引用编号出现超过 threshold 次的情况。

    返回 SOFT_WARNING（不影响 exit code）。
    """
    issues: list[Issue] = []
    for ch_path in chapter_paths:
        if not ch_path.exists():
            continue
        text = ch_path.read_text(encoding="utf-8")
        counter: Counter[int] = Counter()
        for match in CITATION_PATTERN.finditer(text):
            counter[int(match.group(1))] += 1
        for cid, count in sorted(counter.items()):
            if count > threshold:
                issues.append(
                    Issue(
                        "soft",
                        "W_HIGH_FREQUENCY_CITATION",
                        f"引用 [{cid}] 在 {ch_path.name} 中出现 {count} 次"
                        f"（阈值 {threshold}），可能过度引用",
                        ch_path.name,
                    )
                )
    return issues


def check_placeholders(chapter_paths: list[Path]) -> list[Issue]:
    """扫描占位符和非规范引用格式，任何匹配 → HARD_ERROR。"""
    issues: list[Issue] = []
    for ch_path in chapter_paths:
        if not ch_path.exists():
            continue
        text = ch_path.read_text(encoding="utf-8")
        for pat in PLACEHOLDER_PATTERNS:
            for match in pat.finditer(text):
                line_no = text[: match.start()].count("\n") + 1
                issues.append(
                    Issue(
                        "hard",
                        "E_PLACEHOLDER_FOUND",
                        f"发现占位符 '{match.group()}'，正式稿中不允许占位符",
                        f"{ch_path.name}:第{line_no}行",
                    )
                )
        for pat in NONSTANDARD_CITATION_PATTERNS:
            for match in pat.finditer(text):
                line_no = text[: match.start()].count("\n") + 1
                issues.append(
                    Issue(
                        "hard",
                        "E_NONSTANDARD_CITATION_FORMAT",
                        f"发现非规范引用格式 '{match.group()}'，正文引用必须使用 <sup>[n]</sup>（n 为纯数字）",
                        f"{ch_path.name}:第{line_no}行",
                    )
                )
    return issues


def check_supplemental_citations(chapter_paths: list[Path]) -> list[Issue]:
    """扫描 [补充-N] 格式的非正式引用残留，任何匹配 → HARD_ERROR (E_SUPPLEMENTAL_CITATION_FOUND)。

    [补充-N] 是 chapter-writer 在 registry 缺失时的降级占位写法，
    不是合法的学术引用格式，必须在合稿前消除。
    """
    issues: list[Issue] = []
    for ch_path in chapter_paths:
        if not ch_path.exists():
            continue
        text = ch_path.read_text(encoding="utf-8")
        for match in SUPPLEMENTAL_CITATION_PATTERN.finditer(text):
            line_no = text[: match.start()].count("\n") + 1
            issues.append(
                Issue(
                    "hard",
                    "E_SUPPLEMENTAL_CITATION_FOUND",
                    f"发现非正式补充引用 '{match.group()}'，这是 chapter-writer registry 缺失时的降级占位写法；"
                    f"必须补全对应章节的 references.yaml 并重新 merge，使用正式 <sup>[n]</sup> 格式替换",
                    f"{ch_path.name}:第{line_no}行",
                )
            )
    return issues


def check_manifests(project_root: Path, outline_path: Path) -> list[Issue]:
    """检查 artifacts/subagent_manifests/ 是否存在每章的 manifest 文件。

    所有章节都要检查 writer/verifier manifest；
    tool_assisted 章节额外检查 search manifest；
    no_search_summary 章节（phase=2）不检查 search manifest。
    任何缺失 → HARD_ERROR (E_MANIFEST_MISSING)。
    """
    issues: list[Issue] = []
    manifest_dir = project_root / "artifacts" / "subagent_manifests"

    if not outline_path.exists():
        issues.append(
            Issue(
                "hard",
                "E_MANIFEST_OUTLINE_MISSING",
                f"--check-manifests 需要 outline 文件，但找不到：{outline_path}",
                str(outline_path),
            )
        )
        return issues

    try:
        with open(outline_path, encoding="utf-8-sig") as f:
            outline = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        issues.append(
            Issue("hard", "E_MANIFEST_OUTLINE_PARSE", f"outline.json 解析失败：{e}", str(outline_path))
        )
        return issues

    chapters = outline.get("chapters", [])
    for ch in chapters:
        if not isinstance(ch, dict):
            continue
        chapter_id = str(ch.get("chapter_id", "")).strip()
        research_mode = ch.get("research_mode", "tool_assisted")
        # no_search_summary（phase=2）章节无独立 search 阶段，不检查 search manifest
        roles = ("writer", "verifier") if research_mode == "no_search_summary" else ("search", "writer", "verifier")
        for role in roles:
            label = f"chapter-{chapter_id}-{role}"
            manifest_path = manifest_dir / f"{label}.md"
            if not manifest_path.exists():
                issues.append(
                    Issue(
                        "hard",
                        "E_MANIFEST_MISSING",
                        f"subagent manifest 缺失：{manifest_path.name}"
                        f"（表明 chapter-{chapter_id}-{role} 未记录 spawn 信息）"
                        f"；必须在 spawn {label} 后立即调用 progress.py log-manifest 记录",
                        str(manifest_path),
                    )
                )
    return issues


def check_registry_coverage(
    records: list[dict[str, Any]], chapter_citations: dict[int, list[str]]
) -> list[Issue]:
    """检查 registry 中未被正文引用的条目比例。

    超过 20% 的 registry 条目未被引用 → SOFT_WARNING (W_REGISTRY_COVERAGE_LOW)。
    这通常意味着 registry 由截断脚本生成，或 chapter-search 产出了远多于实际使用的文献。
    """
    issues: list[Issue] = []
    if not records:
        return issues
    registry_ids = {r["id"] for r in records if isinstance(r, dict) and "id" in r}
    cited_ids = set(chapter_citations.keys())
    unused = registry_ids - cited_ids
    ratio = len(unused) / len(registry_ids) if registry_ids else 0
    if ratio > 0.20:
        issues.append(
            Issue(
                "soft",
                "W_REGISTRY_COVERAGE_LOW",
                f"registry 共 {len(registry_ids)} 条，其中 {len(unused)} 条未被正文引用"
                f"（{ratio:.0%}），超过阈值 20%；"
                f"可能由截断脚本生成或存在 chapter-search 超时导致 registry 不完整，"
                f"建议确认 registry 由 merge_references.py 完整生成后再合稿",
            )
        )
    return issues


def check_duplicate_sections(chapter_paths: list[Path]) -> list[Issue]:
    """检查 '## 参考文献' 标题重复出现。"""
    issues: list[Issue] = []
    ref_heading_pattern = re.compile(r"^## 参考文献", re.MULTILINE)
    for ch_path in chapter_paths:
        if not ch_path.exists():
            continue
        text = ch_path.read_text(encoding="utf-8")
        matches = ref_heading_pattern.findall(text)
        if len(matches) > 1:
            issues.append(
                Issue(
                    "hard",
                    "E_DUPLICATE_REFERENCE_SECTION",
                    f"found {len(matches)} duplicate reference sections",
                    ch_path.name,
                )
            )
    return issues


def _split_merged_by_headings(text: str) -> list[tuple[str, str]]:
    """将合并稿按章节级标题拆分为 [(heading, body), ...]。

    修复 Bug 8：支持 `#` 和 `##` 级标题，同时排除小节标题（如 `## 1.1`）。
    章节标题模式：
    - `# 第N章 ...` 或 `## 第N章 ...`（中文格式）
    - `## 引言` / `## 结论` 等纯文字标题（不以 数字.数字 开头）
    - `# N. ...` 或 `## N. ...`（数字格式，但不匹配 `N.M` 小节）

    第一个章节标题之前的内容归入 heading="" 的段。
    """
    parts: list[tuple[str, str]] = []
    # 匹配 #{1,2} 开头的标题，但排除以 "数字.数字" 开头的小节标题
    heading_pattern = re.compile(r"^(#{1,2}\s+(?!\d+\.\d+).+)$", re.MULTILINE)
    splits = heading_pattern.split(text)
    # splits 结构: [前导文本, heading1, body1, heading2, body2, ...]
    if splits[0].strip():
        parts.append(("", splits[0]))
    for i in range(1, len(splits), 2):
        heading = splits[i]
        body = splits[i + 1] if i + 1 < len(splits) else ""
        parts.append((heading, body))
    return parts


def check_research_mode(
    chapter_paths: list[Path],
    outline_path: Path,
    scan_merged: bool,
) -> list[Issue]:
    """根据 outline.json 中的 research_mode 校验引用合规性。

    规则：
    - no_search_summary 章节不得引入 phase=1 章节中未出现的引用 ID。
    - user_data_only 章节：MVP 阶段不做额外检查（放宽模式）。
    """
    issues: list[Issue] = []

    # 加载 outline
    if not outline_path.exists():
        issues.append(
            Issue(
                "hard",
                "E_OUTLINE_MISSING",
                f"--check-research-mode 需要 outline 文件，但找不到：{outline_path}",
                str(outline_path),
            )
        )
        return issues

    try:
        with open(outline_path, encoding="utf-8-sig") as f:
            outline = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        issues.append(
            Issue(
                "hard",
                "E_OUTLINE_PARSE",
                f"outline.json 解析失败：{e}",
                str(outline_path),
            )
        )
        return issues

    # outline 应为 dict with "chapters" key (list)
    chapters_spec = outline.get("chapters", [])
    if not isinstance(chapters_spec, list):
        issues.append(
            Issue(
                "hard",
                "E_OUTLINE_FORMAT",
                "outline.json 中 'chapters' 应为数组",
                str(outline_path),
            )
        )
        return issues

    # 确定每个章节的文本内容
    chapter_texts: list[tuple[dict, str]] = []  # [(spec, text), ...]

    if scan_merged and chapter_paths:
        # 合并稿模式：从 chapter_paths 中按 MERGED_DRAFT_PATTERNS 匹配合并稿
        # 修复 Bug 2：原本写死 chapter_paths[0]，但 find_chapter_files 把章节文件放前、合并稿放后，
        # 导致拿到的是 chapter_1.md 而不是合并稿，整个 --check-research-mode 形同虚设
        import fnmatch
        merged_path = None
        for p in reversed(chapter_paths):
            if p.name == "full_draft.md":
                merged_path = p
                break
        for p in reversed(chapter_paths):
            if merged_path is not None:
                break
            if any(fnmatch.fnmatch(p.name, pat) for pat in MERGED_DRAFT_PATTERNS):
                merged_path = p
                break
        # 如果 chapter_paths 里没有合并稿（例如用户直接传单文件 --chapter），退回 chapter_paths[-1]
        if merged_path is None:
            merged_path = chapter_paths[-1]
        if not merged_path.exists():
            issues.append(
                Issue(
                    "hard",
                    "E_MERGED_FILE_MISSING",
                    f"合并稿文件不存在：{merged_path}",
                    str(merged_path),
                )
            )
            return issues
        text = merged_path.read_text(encoding="utf-8")
        sections = _split_merged_by_headings(text)
        # 修复 Bug 9：原本对所有有标题的段按 enumerate 顺序映射，但 Bug 8 修正后
        # `_split_merged_by_headings` 能识别 `# 摘要` / `## Abstract` / `# 前言`
        # 这些非章节标题，导致 chapter_1.spec ↔ 摘要文本 整体偏移。
        #
        # 修复策略（双轨）：
        #   1. 优先：从 heading 提取数字章号（`# 第N章` / `# N.` / `## N`），
        #      与 outline.chapters[].chapter_id 精确匹配。能匹配到的全部走精确路径。
        #   2. 兜底：如果一个 heading 提取不到章号，再判断是不是"非章节前置标题"
        #      （摘要 / abstract / 前言 / preface / 参考文献 / references / acknowledgement
        #      / 致谢），是则跳过；否则视作章节标题，按顺序参与 enumerate 映射。
        # 这样既修正了 Bug 9（前置标题导致的偏移），又向后兼容只有文字章节名
        # （如 `## 背景` / `## 结论`）的旧测试 fixture。
        chapter_num_pattern = re.compile(
            r"^#{1,2}\s+(?:第\s*(\d+)\s*章|(\d+)\.|(\d+)\s)",
        )
        FRONT_MATTER_KEYWORDS = frozenset({
            "摘要", "abstract", "前言", "preface", "致谢",
            "acknowledgement", "acknowledgment", "参考文献", "references",
            "目录", "contents",
        })
        # 把 heading 还原为去掉 markdown 前缀（# / ##）和首尾空白后的纯文字，
        # 用精确匹配避免 "# 目录系统设计" / "# 文件目录管理" 这种正文章节标题
        # 因子串包含 "目录" 而被误跳过。
        # 兼容 heading 含前导/尾随空白的情况：先 strip，再剥离 markdown 前缀。
        front_matter_strip_pattern = re.compile(r"^#{1,6}\s*")
        section_by_chapter_id: dict[str, str] = {}
        positional_sections: list[str] = []  # 文字标题章节按顺序参与 enumerate
        for heading, body in sections:
            if not heading:
                continue
            m = chapter_num_pattern.match(heading)
            if m:
                num_group = next((g for g in m.groups() if g), None)
                if num_group is not None:
                    ch_id = str(int(num_group))
                    section_by_chapter_id[ch_id] = body
                    continue
            heading_text = front_matter_strip_pattern.sub("", heading.strip()).strip().lower()
            if heading_text in FRONT_MATTER_KEYWORDS:
                # 前置/后置非章节段落，跳过
                continue
            positional_sections.append(body)
        positional_idx = 0  # 修复 Bug 12：独立计数器，精确匹配不消耗 positional 位置
        for spec in chapters_spec:
            ch_id = str(spec.get("chapter_id", "")).strip()
            if ch_id and ch_id in section_by_chapter_id:
                chapter_texts.append((spec, section_by_chapter_id[ch_id]))
            elif positional_idx < len(positional_sections):
                chapter_texts.append((spec, positional_sections[positional_idx]))
                positional_idx += 1
            else:
                chapter_texts.append((spec, ""))
    else:
        # 独立章节文件模式：按文件名中的章号与 outline.chapter_id 匹配
        # 修复风险点 A：原本按 enumerate 顺序映射，文件缺失（如 chapter_2.md 不存在）会导致后续全部错位
        chapter_id_pattern = re.compile(r"chapter_(\d+)\.md$", re.IGNORECASE)
        path_by_id: dict[str, Path] = {}
        for p in chapter_paths:
            m = chapter_id_pattern.search(p.name)
            if m:
                # 去掉前导零："chapter_01.md" → "1" 与 outline.chapter_id "1" 对齐
                path_by_id[str(int(m.group(1)))] = p
        for spec in chapters_spec:
            ch_id = str(spec.get("chapter_id", "")).strip()
            mapped_path = path_by_id.get(ch_id)
            if mapped_path and mapped_path.exists():
                chapter_texts.append(
                    (spec, mapped_path.read_text(encoding="utf-8"))
                )
            else:
                chapter_texts.append((spec, ""))

    # 收集 phase=1 章节的所有引用 ID
    phase1_ids: set[int] = set()
    no_search_chapters: list[tuple[dict, str]] = []

    for spec, text in chapter_texts:
        research_mode = spec.get("research_mode", "")
        cids = {int(m.group(1)) for m in CITATION_PATTERN.finditer(text)}
        if research_mode == "no_search_summary":
            no_search_chapters.append((spec, text))
        else:
            # 所有非 no_search_summary 章节视为 phase=1
            phase1_ids.update(cids)

    # 校验 no_search_summary 章节
    for spec, text in no_search_chapters:
        chapter_title = spec.get("chapter_title", spec.get("title", spec.get("name", "未知章节")))
        cids = {int(m.group(1)) for m in CITATION_PATTERN.finditer(text)}
        new_ids = cids - phase1_ids
        for nid in sorted(new_ids):
            issues.append(
                Issue(
                    "hard",
                    "E_NEW_CITATION_IN_NO_SEARCH",
                    f"no_search_summary 章节 '{chapter_title}' 引入了新引用 [{nid}]，"
                    f"该 ID 未出现在任何 phase=1 章节中",
                    chapter_title,
                )
            )

    return issues


# ============================================================================
# 主流程
# ============================================================================
# 合并稿的文件名模式（合并后的全文草稿可能引入新角标，例如摘要、目录节）
# Legacy merged draft names. drafts/full_draft.md is handled explicitly before
# these compatibility patterns so stale paper_v*.md files cannot take priority.
MERGED_DRAFT_PATTERNS = [
    "paper_v*.md",
    "review_v*.md",
    "proposal_v*.md",
    "patent_v*.md",
    "report_v*.md",
    "final.md",
]


def find_chapter_files(
    project_root: Path,
    custom_chapter: Path | None,
    scan_merged: bool = False,
) -> list[Path]:
    """决定要扫描哪些章节文件。

    scan_merged=True 时额外扫描 drafts/ 下的合并稿（paper_v*.md 等），
    用于合并后的全量校验。
    """
    if custom_chapter:
        return [custom_chapter]
    found: list[Path] = []
    chapters_dir = project_root / "drafts" / "chapters"
    if chapters_dir.exists():
        found.extend(sorted(chapters_dir.glob("chapter_*.md")))
    if scan_merged:
        drafts_dir = project_root / "drafts"
        if drafts_dir.exists():
            full_draft = drafts_dir / "full_draft.md"
            if full_draft.exists():
                found.append(full_draft)
            else:
                for pattern in MERGED_DRAFT_PATTERNS:
                    found.extend(sorted(drafts_dir.glob(pattern)))
    return found


def find_registry(project_root: Path, custom_registry: Path | None) -> Path:
    if custom_registry:
        return custom_registry
    return project_root / "sources" / "reference_registry.yaml"


def run_check(
    *,
    registry_path: Path,
    chapter_paths: list[Path],
) -> tuple[list[Issue], list[Issue]]:
    """执行完整校验，返回 (hard_issues, soft_issues)。"""
    all_issues: list[Issue] = []

    records, load_issues = load_registry(registry_path)
    all_issues.extend(load_issues)

    # check_supplemental_citations 不依赖 registry，必须在 registry 加载判断之前无条件执行
    # （避免 registry YAML 解析失败时将补充引用漏检）
    all_issues.extend(check_supplemental_citations(chapter_paths))  # E_SUPPLEMENTAL_CITATION_FOUND

    if records or not load_issues:
        all_issues.extend(validate_registry_records(records, registry_path))
        chapter_citations = collect_chapter_citations(chapter_paths)
        all_issues.extend(cross_check(records, chapter_citations))
        all_issues.extend(check_verified_status(records))
        # 改进四： registry 覆盖率检查（依赖 records + chapter_citations）
        all_issues.extend(check_registry_coverage(records, chapter_citations))  # W_REGISTRY_COVERAGE_LOW

    hard = [i for i in all_issues if i.kind == "hard"]
    soft = [i for i in all_issues if i.kind == "soft"]
    return hard, soft


def _load_citation_map(map_path: Path) -> tuple[dict[str, Any] | None, list[Issue]]:
    issues: list[Issue] = []
    if not map_path.exists():
        return None, [
            Issue("hard", "E_MAP_MISSING", f"map file not found: {map_path}", str(map_path))
        ]
    try:
        with open(map_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        return None, [
            Issue("hard", "E_MAP_YAML_PARSE", f"map YAML parse failed: {e}", str(map_path))
        ]
    if not isinstance(data, dict):
        issues.append(
            Issue("hard", "E_MAP_FORMAT", "citation map must be a YAML mapping", str(map_path))
        )
        return None, issues
    entries = data.get("entries")
    if not isinstance(entries, list):
        issues.append(
            Issue("hard", "E_MAP_FORMAT", "citation map must contain entries list", str(map_path))
        )
    return data, issues


def _reference_list_numbers(text: str) -> tuple[list[int] | None, bool]:
    matches = list(REFERENCE_HEADING_PATTERN.finditer(text))
    if not matches:
        return None, False
    ref_text = text[matches[-1].end():]
    numbers: list[int] = []
    has_content = False
    for line in ref_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        has_content = True
        match = REFERENCE_ITEM_PATTERN.match(stripped)
        if match:
            numbers.append(int(match.group(1)))
    return numbers, has_content


def _expected_sequence(length: int) -> list[int]:
    return list(range(1, length + 1))


def _registry_id_set(registry_path: Path) -> tuple[set[int], list[Issue]]:
    records, issues = load_registry(registry_path)
    if issues:
        return set(), issues
    ids = {record["id"] for record in records if isinstance(record, dict) and isinstance(record.get("id"), int)}
    return ids, []


def run_final_check(
    draft_path: Path,
    map_path: Path,
    registry_path: Path | None = None,
) -> tuple[list[Issue], list[Issue]]:
    """Validate display-sequence citations in a finalized draft against its map."""
    hard: list[Issue] = []
    soft: list[Issue] = []

    if not draft_path.exists():
        hard.append(
            Issue("hard", "E_DRAFT_MISSING", f"draft file not found: {draft_path}", str(draft_path))
        )
        return hard, soft

    map_data, map_issues = _load_citation_map(map_path)
    hard.extend(map_issues)
    if map_data is None or hard:
        return hard, soft

    registry_ids: set[int] | None = None
    if registry_path is not None:
        registry_ids, registry_issues = _registry_id_set(registry_path)
        hard.extend(registry_issues)
        if registry_issues:
            return hard, soft

    entries = map_data.get("entries", [])
    display_seq: list[int] = []
    seen_registry_ids: set[int] = set()
    for idx, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            hard.append(
                Issue("hard", "E_MAP_FORMAT", f"map entry {idx} must be a mapping", str(map_path))
            )
            continue
        if not isinstance(entry.get("display_seq"), int):
            hard.append(
                Issue(
                    "hard",
                    "E_MAP_FORMAT",
                    f"map entry {idx} must contain integer display_seq",
                    str(map_path),
                )
            )
            continue
        display_seq.append(entry["display_seq"])
        registry_id = entry.get("registry_id")
        if not isinstance(registry_id, int):
            hard.append(
                Issue(
                    "hard",
                    "E_MAP_FORMAT",
                    f"map entry {idx} must contain integer registry_id",
                    str(map_path),
                )
            )
        else:
            if registry_id in seen_registry_ids:
                hard.append(
                    Issue(
                        "hard",
                        "E_MAP_FORMAT",
                        f"map entry {idx} registry_id={registry_id} is duplicated",
                        str(map_path),
                    )
                )
            seen_registry_ids.add(registry_id)
            if registry_ids is not None and registry_id not in registry_ids:
                hard.append(
                    Issue(
                        "hard",
                        "E_MAP_REGISTRY_ID_MISMATCH",
                        f"map entry {idx} registry_id={registry_id} is not present in registry",
                        str(map_path),
                    )
                )
        if not entry.get("title"):
            hard.append(
                Issue("hard", "E_MAP_FORMAT", f"map entry {idx} is missing title", str(map_path))
            )

    expected = _expected_sequence(len(display_seq))
    if display_seq and display_seq[0] != 1:
        hard.append(
            Issue("hard", "E_REF_NOT_START_FROM_1", "map display_seq must start from 1", str(map_path))
        )
    if display_seq != expected:
        hard.append(
            Issue(
                "hard",
                "E_REF_NOT_SEQUENTIAL",
                f"map display_seq must be continuous: expected {expected}, got {display_seq}",
                str(map_path),
            )
        )

    total_cited = map_data.get("total_cited")
    if not isinstance(total_cited, int) or total_cited != len(entries):
        hard.append(
            Issue(
                "hard",
                "E_REFERENCE_LIST_MISMATCH",
                f"map total_cited must equal entries count: total_cited={total_cited}, entries={len(entries)}",
                str(map_path),
            )
        )

    draft_text = draft_path.read_text(encoding="utf-8")
    ordered_citations = collect_ordered_citations(draft_path)
    cited_set = set(ordered_citations)
    map_set = set(display_seq)

    if ordered_citations and ordered_citations[0] != 1:
        hard.append(
            Issue(
                "hard",
                "E_REF_NOT_START_FROM_1",
                f"first citation is [{ordered_citations[0]}], expected [1]",
                str(draft_path),
            )
        )
    if ordered_citations:
        expected_cited = _expected_sequence(max(ordered_citations))
        if sorted(cited_set) != expected_cited:
            hard.append(
                Issue(
                    "hard",
                    "E_REF_NOT_SEQUENTIAL",
                    f"text citations must be continuous: expected {expected_cited}, got {sorted(cited_set)}",
                    str(draft_path),
                )
            )

    for missing in sorted(cited_set - map_set):
        hard.append(
            Issue(
                "hard",
                "E_MAP_MISMATCH",
                f"text citation [{missing}] is not present in citation map",
                str(draft_path),
            )
        )
    for unused in sorted(map_set - cited_set):
        hard.append(
            Issue(
                "hard",
                "E_MAP_ENTRY_NOT_IN_TEXT",
                f"map entry [{unused}] does not appear in finalized draft text",
                str(map_path),
            )
        )

    ref_numbers, ref_list_has_content = _reference_list_numbers(draft_text)
    expected_ref_numbers = display_seq
    if ref_numbers is None:
        hard.append(
            Issue(
                "hard",
                "E_REFERENCE_LIST_MISSING",
                "## 参考文献 section not found in final draft",
                str(draft_path),
            )
        )
    elif ref_numbers == [] and expected_ref_numbers and not ref_list_has_content:
        hard.append(
            Issue(
                "hard",
                "E_REFERENCE_LIST_MISSING",
                "## 参考文献 section is empty in final draft",
                str(draft_path),
            )
        )
    elif ref_numbers == [] and expected_ref_numbers:
        # APA-style references may not carry numeric [n] prefixes. In that case
        # map/text consistency is still enforced, but list order cannot be
        # inferred from the rendered reference strings.
        pass
    elif ref_numbers != expected_ref_numbers:
        hard.append(
            Issue(
                "hard",
                "E_REFERENCE_LIST_MISMATCH",
                f"final reference list must match map order: expected {expected_ref_numbers}, got {ref_numbers}",
                str(draft_path),
            )
        )

    return hard, soft


def render_report(hard: list[Issue], soft: list[Issue]) -> str:
    """生成对 LLM 友好的报告。第一段是机器友好前缀。"""
    if hard:
        result = "HARD_ERROR"
    elif soft:
        result = "SOFT_WARNING"
    else:
        result = "PASS"

    lines: list[str] = [
        f"CITATION_CHECK_RESULT: {result}",
        f"HARD_ERROR_COUNT: {len(hard)}",
        f"SOFT_WARNING_COUNT: {len(soft)}",
        "",
    ]

    if hard:
        lines.append("# 硬错误（必须修复）")
        for idx, issue in enumerate(hard, start=1):
            lines.append(f"[E{idx}] {issue.code}")
            if issue.location:
                lines.append(f"     位置：{issue.location}")
            lines.append(f"     说明：{issue.message}")
            lines.append("")

    if soft:
        lines.append("# 软警告（不阻断）")
        for idx, issue in enumerate(soft, start=1):
            lines.append(f"[W{idx}] {issue.code}：{issue.message}")
        lines.append("")

    if not hard and not soft:
        lines.append("# 校验通过，无问题。")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="校验项目的引用完整性"
    )
    parser.add_argument(
        "--mode",
        choices=("standard", "final"),
        default="standard",
        help="validation mode: standard checks registry ids; final checks display_seq map",
    )
    parser.add_argument(
        "--project",
        help="项目 ID（从 ~/.research-assistant/projects/{id}/ 加载）",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        help="项目根目录的绝对路径（覆盖 --project 的默认推导）",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        help="直接指定 reference_registry.yaml 的路径（测试用）",
    )
    parser.add_argument(
        "--chapter",
        type=Path,
        help="直接指定一个章节 markdown 路径（测试用）",
    )
    parser.add_argument(
        "--draft",
        type=Path,
        help="final mode draft path, typically drafts/full_draft_final.md",
    )
    parser.add_argument(
        "--map",
        type=Path,
        help="final mode citation number map path",
    )
    parser.add_argument(
        "--scan-merged",
        action="store_true",
        help="将 --chapter 视为合并稿，按 ## 标题拆分章节；"
        "也用于项目模式下额外扫描 drafts/ 下的合并稿",
    )
    # --- 新增标志 ---
    parser.add_argument(
        "--warn-frequency",
        type=int,
        default=None,
        metavar="N",
        help="单章节中同一引用出现超过 N 次时输出 SOFT_WARNING（默认禁用）",
    )
    parser.add_argument(
        "--check-research-mode",
        action="store_true",
        help="根据 outline.json 中的 research_mode 校验引用合规性"
        "（需配合 --outline 使用）",
    )
    parser.add_argument(
        "--outline",
        type=Path,
        default=None,
        help="outline.json 路径（--check-research-mode 必需）",
    )
    parser.add_argument(
        "--check-placeholders",
        action="store_true",
        help="扫描占位符模式（[参考文献占位]、[待补充]、[citation needed]、[TODO）",
    )
    parser.add_argument(
        "--check-duplicate-sections",
        action="store_true",
        help="检查 '## 参考文献' 标题是否重复出现",
    )
    parser.add_argument(
        "--check-manifests",
        action="store_true",
        help="检查 artifacts/subagent_manifests/ 中是否存在每章 search/writer/verifier 的 manifest 文件；"
             "需配合 --project 或 --project-root 以及 --outline 使用",
    )
    args = parser.parse_args()

    if args.mode == "final":
        if not args.draft or not args.map:
            print(render_report([
                Issue(
                    "hard",
                    "E_USAGE",
                    "--mode=final requires --draft and --map",
                )
            ], []))
            return 1
        hard, soft = run_final_check(args.draft, args.map, args.registry)
        print(render_report(hard, soft))
        return 1 if hard else 0

    # 校验 --check-research-mode 必须搭配 --outline
    if args.check_research_mode and not args.outline:
        print("CITATION_CHECK_RESULT: HARD_ERROR")
        print("HARD_ERROR_COUNT: 1")
        print("SOFT_WARNING_COUNT: 0")
        print()
        print("# 硬错误")
        print("[E1] E_USAGE")
        print("     说明：--check-research-mode 需要搭配 --outline 参数")
        return 1

    # 确定 project_root
    if args.project_root:
        project_root = args.project_root
    elif args.project:
        project_root = Path.home() / ".research-assistant" / "projects" / args.project
    else:
        project_root = None

    # 确定 registry 路径
    if args.registry:
        registry_path = args.registry
    elif project_root:
        registry_path = find_registry(project_root, None)
    else:
        registry_path = None

    # 确定章节路径
    if args.chapter:
        chapter_paths = [args.chapter]
    elif project_root:
        chapter_paths = find_chapter_files(
            project_root, None, scan_merged=args.scan_merged
        )
    else:
        chapter_paths = []

    # 判断是否需要执行基础引用校验（需要 registry）
    need_base_check = registry_path is not None
    # 判断是否有任何新增标志被激活
    has_addon_flags = (
        args.warn_frequency is not None
        or args.check_research_mode
        or args.check_placeholders
        or args.check_duplicate_sections
    )

    # 如果既没有 registry 也没有新增标志，报错
    has_addon_flags = has_addon_flags or args.check_manifests
    if not need_base_check and not has_addon_flags:
        print("CITATION_CHECK_RESULT: HARD_ERROR")
        print("HARD_ERROR_COUNT: 1")
        print("SOFT_WARNING_COUNT: 0")
        print()
        print("# 硬错误")
        print("[E1] E_USAGE")
        print("     说明：必须指定 --project / --project-root / --registry 之一")
        return 1

    hard: list[Issue] = []
    soft: list[Issue] = []

    # 基础引用校验（原有逻辑）
    if need_base_check:
        h, s = run_check(
            registry_path=registry_path,
            chapter_paths=chapter_paths,
        )
        hard.extend(h)
        soft.extend(s)

    # --- 新增检查 ---

    # --warn-frequency
    if args.warn_frequency is not None and chapter_paths:
        soft.extend(check_citation_frequency(chapter_paths, args.warn_frequency))

    # --check-placeholders
    if args.check_placeholders and chapter_paths:
        hard.extend(check_placeholders(chapter_paths))

    # --check-duplicate-sections
    if args.check_duplicate_sections and chapter_paths:
        hard.extend(check_duplicate_sections(chapter_paths))

    # --check-research-mode
    if args.check_research_mode and args.outline:
        hard.extend(
            check_research_mode(
                chapter_paths=chapter_paths,
                outline_path=args.outline,
                scan_merged=args.scan_merged,
            )
        )

    # --check-manifests
    if args.check_manifests:
        if project_root is None:
            hard.append(Issue(
                "hard", "E_USAGE",
                "--check-manifests 需要 --project 或 --project-root 以确定项目目录"
            ))
        elif args.outline is None:
            hard.append(Issue(
                "hard", "E_USAGE",
                "--check-manifests 需要配合 --outline 使用"
            ))
        else:
            hard.extend(check_manifests(project_root, args.outline))

    print(render_report(hard, soft))
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
