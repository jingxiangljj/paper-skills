"""validate_proposal.py — 开题报告专用校验工具。

用途：
    依据 runtime/schema/proposal_rules.yaml + drafts/outline.json 校验：
      - check-draft 模式：full_draft.md 草稿（章节完整性、必需元素、引用密度、项目化风格等）
      - check-task-plan 模式：chapter_task_plan.md 字段完整性

输出协议：
    stdout 第 1 行：PROPOSAL_CHECK_RESULT: PASS | WARN | FAIL
    stdout 第 2+ 行：错误/警告码清单，格式 `{ERROR_CODE}: {chapter_id} - {message}`
    stderr：完整 JSON 报告（{"violations": [...], "warnings": [...], "summary": {...}}）

Exit code：
    0 = PASS 或 WARN
    1 = FAIL
    2 = 参数错误

用法：
    python scripts/validate_proposal.py --project=proj_001
    python scripts/validate_proposal.py --project=proj_001 --mode=check-task-plan
    python scripts/validate_proposal.py --project=proj_001 \\
        --allow-generated-references-section --user-role=master
"""
from __future__ import annotations

import argparse
import json
import re
import sys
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
DEFAULT_BASE = Path.home() / ".research-assistant"
DEFAULT_RULES = ROOT / "runtime" / "schema" / "proposal_rules.yaml"

CITATION_PATTERN = re.compile(r"<sup>\[(\d+)\]</sup>")
H1_PATTERN = re.compile(r"^#\s+(?!#)(.+?)\s*$")
H2_PATTERN = re.compile(r"^##\s+(?!#)(.+?)\s*$")
H3_PATTERN = re.compile(r"^###\s+(?!#)(.+?)\s*$")
CODE_FENCE_PATTERN = re.compile(r"^```")
YAML_FENCE_OPEN = re.compile(r"^```ya?ml\s*$", re.IGNORECASE)
CHINESE_CHAR_PATTERN = re.compile(r"[一-鿿]")


# ============================================================================
# 输出协议
# ============================================================================
class Issue:
    """单条违规/警告记录。"""

    def __init__(
        self,
        code: str,
        severity: str,
        chapter_id: str,
        message: str,
        line: int | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.code = code
        self.severity = severity  # "FAIL" 或 "WARN"
        self.chapter_id = chapter_id
        self.message = message
        self.line = line
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "chapter_id": self.chapter_id,
            "line": self.line,
            "message": self.message,
            "details": self.details,
        }

    def to_summary_line(self) -> str:
        return f"{self.code}: {self.chapter_id} - {self.message}"


def _emit_result(
    result: str,
    issues: list[Issue],
    summary: dict[str, Any],
) -> int:
    """统一输出 stdout + stderr，返回 exit code。"""
    print(f"PROPOSAL_CHECK_RESULT: {result}")
    for issue in issues:
        print(issue.to_summary_line())

    violations = [i.to_dict() for i in issues if i.severity == "FAIL"]
    warnings = [i.to_dict() for i in issues if i.severity == "WARN"]
    report = {
        "violations": violations,
        "warnings": warnings,
        "summary": summary,
    }
    print(
        json.dumps(report, ensure_ascii=False, indent=2),
        file=sys.stderr,
    )

    if result == "FAIL":
        return 1
    return 0


def _emit_arg_error(message: str) -> int:
    print(f"参数错误：{message}", file=sys.stderr)
    return 2


# ============================================================================
# 路径与文件加载
# ============================================================================
def _resolve_paths(args: argparse.Namespace) -> dict[str, Path]:
    """根据 --project 推断各路径，--xxx 显式参数覆盖。"""
    base = DEFAULT_BASE / "projects" / args.project
    paths = {
        "outline": Path(args.outline) if args.outline else (base / "drafts" / "outline.json"),
        "draft": Path(args.draft) if args.draft else (base / "drafts" / "full_draft.md"),
        "task_plan": Path(args.task_plan) if args.task_plan else (base / "drafts" / "chapter_task_plan.md"),
        "progress": base / ".progress.json",
        "rules": Path(args.rules) if args.rules else DEFAULT_RULES,
    }
    return {k: p.expanduser() for k, p in paths.items()}


def _load_rules(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("proposal", data)


def _load_outline(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _load_progress_user_role(progress_path: Path) -> str | None:
    if not progress_path.exists():
        return None
    try:
        with open(progress_path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    role = data.get("user_role")
    if isinstance(role, str) and role.strip():
        return role.strip()
    context = data.get("context")
    if isinstance(context, dict):
        role = context.get("user_role")
        if isinstance(role, str) and role.strip():
            return role.strip()
    return None


# ============================================================================
# 标题归一化
# ============================================================================
def _normalize_title(title: str, rules: dict[str, Any]) -> str:
    """按 title_normalization 规则归一化。返回归一化后的字符串。"""
    norm_rules = rules.get("title_normalization", {})
    text = title.strip()

    # 剥离"章节"二字（必须在数字前缀剥离前执行）
    if norm_rules.get("strip_section_word", False):
        text = re.sub(r"^章节\s*", "", text)

    # 剥离"第X章"前缀
    for prefix in norm_rules.get("strip_chapter_prefix", []) or []:
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break

    # 剥离数字前缀（"1." / "1、" / "1 "）
    pattern = norm_rules.get("strip_number_prefix_pattern")
    if pattern:
        text = re.sub(pattern, "", text)

    # "Chapter N" 规整为 "N"
    m = re.match(r"^[Cc]hapter[_\s]+(\d+)\s*$", text)
    if m:
        text = m.group(1)
    m = re.match(r"^[Cc]hapter[_\s]+(\d+)\b\s*(.*)$", text)
    if m:
        text = m.group(1) + (" " + m.group(2) if m.group(2) else "")
        text = text.strip()

    # 剥离首尾标点和空格
    if norm_rules.get("strip_punctuation", True):
        text = re.sub(r"^[\s　\.\,，。、：:；;\-—_]+", "", text)
        text = re.sub(r"[\s　\.\,，。、：:；;\-—_]+$", "", text)

    if norm_rules.get("strip_whitespace", True):
        text = text.strip()

    return text


def _extract_chapter_id_from_normalized(text: str) -> str | None:
    """从归一化文本中提取纯数字 chapter_id（首部为数字）。"""
    m = re.match(r"^(\d+)(?:\s|$)", text)
    if m:
        return m.group(1)
    if re.match(r"^\d+$", text):
        return text
    return None


# ============================================================================
# 章节解析
# ============================================================================
class DraftChapter:
    """正文中的一个 ## 章节段。"""

    def __init__(
        self,
        title_raw: str,
        title_normalized: str,
        line: int,
        content_lines: list[tuple[int, str]],
    ):
        self.title_raw = title_raw
        self.title_normalized = title_normalized
        self.line = line
        # content_lines: list[(line_number_1based, line_text)]
        self.content_lines = content_lines
        self.content_text = "\n".join(t for _, t in content_lines)

    def chinese_char_count(self) -> int:
        return len(CHINESE_CHAR_PATTERN.findall(self.content_text))

    def word_count(self) -> int:
        # 中文字符 + 英文单词
        chinese = self.chinese_char_count()
        english_words = len(re.findall(r"[A-Za-z]+", self.content_text))
        return chinese + english_words

    def citation_count(self) -> int:
        return len(CITATION_PATTERN.findall(self.content_text))


def _parse_draft(
    text: str,
    rules: dict[str, Any],
    allow_generated_refs: bool,
) -> tuple[list[DraftChapter], int | None, list[int]]:
    """解析正文，按 ## 切分章节。

    返回：(章节列表, 末尾参考文献段起始行(1-based)或None, 代码块行号集合)
    """
    lines = text.splitlines()
    in_code = False
    code_block_lines: set[int] = set()

    # 标记代码块行
    for idx, line in enumerate(lines):
        if CODE_FENCE_PATTERN.match(line):
            in_code = not in_code
            code_block_lines.add(idx + 1)
            continue
        if in_code:
            code_block_lines.add(idx + 1)

    # 收集 ## 章节起始位置
    h2_positions: list[tuple[int, str]] = []  # (line_idx, raw_title)
    for idx, line in enumerate(lines):
        if (idx + 1) in code_block_lines:
            continue
        m = H2_PATTERN.match(line)
        if m:
            h2_positions.append((idx, m.group(1)))

    # 检测末尾"## 参考文献"段
    refs_section_start_line: int | None = None
    if allow_generated_refs and h2_positions:
        last_idx, last_title = h2_positions[-1]
        normalized = _normalize_title(last_title, rules)
        if "参考文献" in last_title or "参考文献" in normalized:
            # 检查整段都是引用列表（无其他 ##）
            refs_section_start_line = last_idx + 1
            # 排除该段
            h2_positions = h2_positions[:-1]

    chapters: list[DraftChapter] = []
    for i, (start_idx, raw_title) in enumerate(h2_positions):
        end_idx = h2_positions[i + 1][0] if i + 1 < len(h2_positions) else len(lines)
        if refs_section_start_line is not None and end_idx > refs_section_start_line - 1:
            end_idx = refs_section_start_line - 1
        normalized = _normalize_title(raw_title, rules)
        # content_lines 不含标题本身
        content = [(j + 1, lines[j]) for j in range(start_idx + 1, end_idx)]
        chapters.append(DraftChapter(
            title_raw=raw_title,
            title_normalized=normalized,
            line=start_idx + 1,
            content_lines=content,
        ))
    return chapters, refs_section_start_line, sorted(code_block_lines)


# ============================================================================
# proposal_section_map 推断
# ============================================================================
def _infer_section_map(
    outline_chapters: list[dict[str, Any]],
    rules: dict[str, Any],
) -> dict[str, list[str]] | None:
    """从 outline.chapters 自动推断 proposal_section_map。

    成功（5 个 key 都至少匹配 1 个 chapter）返回 map；失败返回 None。
    """
    standard = rules.get("standard_sections", []) or []
    inferred: dict[str, list[str]] = {}
    for section in standard:
        sid = section.get("id")
        if not sid:
            continue
        keywords = section.get("keywords", []) or []
        synonyms_pool: list[str] = []
        for elem in section.get("required_elements", []) or []:
            synonyms_pool.append(elem.get("keyword", ""))
            synonyms_pool.extend(elem.get("synonyms", []) or [])
        all_match_terms = [t for t in keywords + synonyms_pool if t]

        matched: list[str] = []
        for ch in outline_chapters:
            title = str(ch.get("chapter_title", ""))
            cid = str(ch.get("chapter_id", ""))
            if not title or not cid:
                continue
            if any(term in title for term in all_match_terms):
                matched.append(cid)
        if matched:
            inferred[sid] = matched

    required_keys = ["background", "literature", "method", "outcomes", "schedule"]
    if all(k in inferred and inferred[k] for k in required_keys):
        return inferred
    return None


# ============================================================================
# 章节匹配
# ============================================================================
def _match_outline_to_draft(
    outline_chapters: list[dict[str, Any]],
    draft_chapters: list[DraftChapter],
    rules: dict[str, Any],
) -> tuple[dict[str, DraftChapter | None], dict[int, str | None]]:
    """outline.chapter_id → DraftChapter；正文章节索引 → outline.chapter_id。

    匹配优先级：
      1. 归一化标题相等
      2. 正文标题归一化后首部数字 == chapter_id
      3. 正文标题包含 outline 标题（或反之）
    """
    outline_by_id: dict[str, dict[str, Any]] = {}
    outline_normalized: dict[str, str] = {}
    for ch in outline_chapters:
        cid = str(ch.get("chapter_id", ""))
        title = str(ch.get("chapter_title", ""))
        if cid:
            outline_by_id[cid] = ch
            outline_normalized[cid] = _normalize_title(title, rules)

    map_outline_to_draft: dict[str, DraftChapter | None] = {cid: None for cid in outline_by_id}
    map_draft_to_outline: dict[int, str | None] = {}

    used_draft_idx: set[int] = set()

    for cid, ch in outline_by_id.items():
        norm_target = outline_normalized.get(cid, "")
        # 1. 完全相等
        for j, dch in enumerate(draft_chapters):
            if j in used_draft_idx:
                continue
            if dch.title_normalized == norm_target and norm_target:
                map_outline_to_draft[cid] = dch
                map_draft_to_outline[j] = cid
                used_draft_idx.add(j)
                break
        if map_outline_to_draft[cid] is not None:
            continue
        # 2. 正文 chapter_id 反查
        for j, dch in enumerate(draft_chapters):
            if j in used_draft_idx:
                continue
            inferred_cid = _extract_chapter_id_from_normalized(dch.title_normalized)
            if inferred_cid == cid:
                map_outline_to_draft[cid] = dch
                map_draft_to_outline[j] = cid
                used_draft_idx.add(j)
                break
        if map_outline_to_draft[cid] is not None:
            continue
        # 3. 子串匹配
        for j, dch in enumerate(draft_chapters):
            if j in used_draft_idx:
                continue
            if not norm_target:
                continue
            if norm_target in dch.title_normalized or dch.title_normalized in norm_target:
                map_outline_to_draft[cid] = dch
                map_draft_to_outline[j] = cid
                used_draft_idx.add(j)
                break

    # 未匹配的正文章节标记为 None
    for j, _ in enumerate(draft_chapters):
        if j not in map_draft_to_outline:
            map_draft_to_outline[j] = None
    return map_outline_to_draft, map_draft_to_outline


# ============================================================================
# check-draft 模式校验
# ============================================================================
def _check_required_elements(
    section_id: str,
    chapter: DraftChapter,
    rules: dict[str, Any],
) -> list[Issue]:
    """检查章节正文是否覆盖 standard_sections.{section_id}.required_elements 中各 keyword/synonyms。"""
    issues: list[Issue] = []
    standard = rules.get("standard_sections", []) or []
    target = next((s for s in standard if s.get("id") == section_id), None)
    if not target:
        return issues
    required_elements = target.get("required_elements", []) or []
    text = chapter.content_text
    for elem in required_elements:
        keyword = elem.get("keyword", "")
        synonyms = elem.get("synonyms", []) or []
        terms = [t for t in [keyword] + synonyms if t]
        if not terms:
            continue
        if not any(term in text for term in terms):
            issues.append(Issue(
                code="E_MISSING_REQUIRED_ELEMENT",
                severity="FAIL",
                chapter_id=chapter.title_raw or "-",
                message=f"章节'{chapter.title_raw}'缺失必需元素'{keyword}'（同义词：{synonyms}）",
                line=chapter.line,
                details={"section_id": section_id, "missing_element": keyword, "synonyms": synonyms},
            ))
    return issues


def _check_citation_density(
    section_id: str,
    chapter: DraftChapter,
    rules: dict[str, Any],
) -> list[Issue]:
    """检查引用密度。低于阈值发 W_LOW_CITATION_DENSITY。"""
    issues: list[Issue] = []
    density_rules = rules.get("citation_density_rules", {}).get("min_citations_per_500_chars", {})
    if section_id not in density_rules:
        return issues
    threshold = float(density_rules[section_id])
    chinese_chars = chapter.chinese_char_count()
    if chinese_chars == 0:
        return issues
    units = chinese_chars / 500.0
    if units <= 0:
        return issues
    citations = chapter.citation_count()
    actual_density = citations / units
    if actual_density < threshold:
        issues.append(Issue(
            code="W_LOW_CITATION_DENSITY",
            severity="WARN",
            chapter_id=chapter.title_raw or "-",
            message=(
                f"章节'{chapter.title_raw}'引用密度 {actual_density:.2f}/500字"
                f" 低于阈值 {threshold}（共 {citations} 个引用 / {chinese_chars} 个中文字符）"
            ),
            line=chapter.line,
            details={
                "section_id": section_id,
                "threshold": threshold,
                "actual_density": actual_density,
                "citation_count": citations,
                "chinese_char_count": chinese_chars,
            },
        ))
    return issues


def _check_outcomes_structure(
    chapter: DraftChapter,
    user_role: str,
    rules: dict[str, Any],
) -> list[Issue]:
    """检查预期成果章节是否覆盖该 user_role 对应的 expected_outcomes_structure 任一条目。"""
    issues: list[Issue] = []
    structure_map = rules.get("expected_outcomes_structure", {}) or {}
    expected_items = structure_map.get(user_role) or structure_map.get("default", [])
    if not expected_items:
        return issues
    text = chapter.content_text

    # 提取条目中可识别的关键词（非占位符）
    def _extract_key_phrases(item: str) -> list[str]:
        # 移除占位符 {xxx} 和 XX
        cleaned = re.sub(r"\{[^}]+\}", "", item)
        cleaned = re.sub(r"XX", "", cleaned)
        # 提取 4 字以上的中文片段
        phrases = re.findall(r"[一-鿿]{4,}", cleaned)
        return phrases

    matched_count = 0
    matched_items: list[str] = []
    for item in expected_items:
        phrases = _extract_key_phrases(item)
        if any(p in text for p in phrases):
            matched_count += 1
            matched_items.append(item[:30])

    # 至少覆盖 1 项即视为通过
    if matched_count == 0:
        issues.append(Issue(
            code="W_OUTCOMES_STRUCTURE",
            severity="WARN",
            chapter_id=chapter.title_raw or "-",
            message=(
                f"章节'{chapter.title_raw}'未覆盖 user_role={user_role} 对应的预期成果层次结构"
            ),
            line=chapter.line,
            details={"user_role": user_role, "expected_items": expected_items},
        ))
    return issues


def _check_schedule_completeness(
    chapter: DraftChapter,
    rules: dict[str, Any],
) -> list[Issue]:
    """schedule 章节软层次的 W_SCHEDULE_INCOMPLETE。"""
    # 软警告：text 中没有数字 + 月/周/日 类时间表达
    issues: list[Issue] = []
    text = chapter.content_text
    has_time_marker = bool(re.search(r"\d+\s*(?:个月|月|周|日|天|年)", text))
    has_milestone = ("阶段" in text) or ("里程碑" in text)
    if not (has_time_marker and has_milestone):
        issues.append(Issue(
            code="W_SCHEDULE_INCOMPLETE",
            severity="WARN",
            chapter_id=chapter.title_raw or "-",
            message=(
                f"章节'{chapter.title_raw}'未充分体现时间节点或阶段性成果（建议明确数月/周/日 +"
                " 阶段/里程碑表述）"
            ),
            line=chapter.line,
            details={"has_time_marker": has_time_marker, "has_milestone": has_milestone},
        ))
    return issues


def _check_project_report_style(
    text: str,
    chapters: list[DraftChapter],
    rules: dict[str, Any],
) -> list[Issue]:
    """扫描全文，匹配项目化措辞。"""
    issues: list[Issue] = []
    cfg = rules.get("project_report_forbidden_phrases", {}) or {}
    phrases = cfg.get("phrases", []) or []
    if not phrases:
        return issues

    lines = text.splitlines()

    def _locate_chapter(line_no: int) -> str:
        # line_no: 1-based
        for ch in chapters:
            if ch.line <= line_no:
                last = ch.title_raw
                last_line = ch.line
            else:
                break
        else:
            last = None
            last_line = None
        return last or "-"

    for idx, line in enumerate(lines, start=1):
        for phrase in phrases:
            if phrase in line:
                ch_label = _locate_chapter(idx)
                issues.append(Issue(
                    code="W_PROJECT_REPORT_STYLE",
                    severity="WARN",
                    chapter_id=ch_label,
                    message=f"第 {idx} 行命中项目化措辞 '{phrase}'：{line.strip()}",
                    line=idx,
                    details={"phrase": phrase, "line_text": line.strip()},
                ))
    return issues


def _check_proportion(
    section_map: dict[str, list[str]],
    outline_to_draft: dict[str, DraftChapter | None],
    outline_by_id: dict[str, dict[str, Any]],
    rules: dict[str, Any],
) -> list[Issue]:
    """文献综述 + 研究方法 章节字数 / 总字数 < 0.55 → W_PROPORTION_LOW。"""
    issues: list[Issue] = []
    threshold = float(rules.get("chapter_proportion_rules", {}).get("combined_min_ratio", 0.55))

    total = 0
    combined = 0
    for cid, dch in outline_to_draft.items():
        if dch is None:
            continue
        wc = dch.word_count()
        total += wc
    target_section_ids = ("literature", "method")
    target_chapter_ids: list[str] = []
    for sid in target_section_ids:
        target_chapter_ids.extend(section_map.get(sid, []))
    for cid in target_chapter_ids:
        dch = outline_to_draft.get(cid)
        if dch is None:
            continue
        combined += dch.word_count()

    if total <= 0:
        return issues
    ratio = combined / total
    if ratio < threshold:
        issues.append(Issue(
            code="W_PROPORTION_LOW",
            severity="WARN",
            chapter_id="-",
            message=(
                f"文献综述+研究方法占比 {ratio:.2%} 低于阈值 {threshold:.0%}"
                f"（合计 {combined} 字 / 总计 {total} 字）"
            ),
            details={
                "threshold": threshold,
                "actual_ratio": ratio,
                "combined_word_count": combined,
                "total_word_count": total,
                "literature_chapter_ids": section_map.get("literature", []),
                "method_chapter_ids": section_map.get("method", []),
            },
        ))
    return issues


def _check_forbidden_chapters(
    outline_chapters: list[dict[str, Any]],
    rules: dict[str, Any],
) -> list[Issue]:
    """outline.chapters 中是否包含 forbidden_chapters_in_outline 命中。"""
    issues: list[Issue] = []
    forbidden = rules.get("forbidden_chapters_in_outline", []) or []
    for ch in outline_chapters:
        title = str(ch.get("chapter_title", ""))
        cid = str(ch.get("chapter_id", "-"))
        for entry in forbidden:
            kw = entry.get("keyword", "")
            if kw and kw in title:
                issues.append(Issue(
                    code="E_FORBIDDEN_CHAPTER",
                    severity="FAIL",
                    chapter_id=cid,
                    message=(
                        f"outline.chapters 中包含禁止章节 '{title}'（命中关键词 '{kw}'）："
                        f"{entry.get('reason', '不允许在开题报告 outline 中出现')}"
                    ),
                    details={"keyword": kw, "title": title, "reason": entry.get("reason")},
                ))
                break
    return issues


# ============================================================================
# check-task-plan 模式校验
# ============================================================================
def _split_task_plan_chapters(
    text: str,
    rules: dict[str, Any],
) -> list[tuple[str, str]]:
    """按 ### 切分 task_plan 章节。

    返回 [(chapter_id_or_title, chapter_body_text), ...]。
    """
    lines = text.splitlines()
    h3_positions: list[tuple[int, str]] = []
    in_code = False
    for idx, line in enumerate(lines):
        if CODE_FENCE_PATTERN.match(line):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = H3_PATTERN.match(line)
        if m:
            h3_positions.append((idx, m.group(1)))

    chapters: list[tuple[str, str]] = []
    for i, (start, title) in enumerate(h3_positions):
        end = h3_positions[i + 1][0] if i + 1 < len(h3_positions) else len(lines)
        normalized = _normalize_title(title, rules)
        chapter_id = _extract_chapter_id_from_normalized(normalized) or normalized or title
        body = "\n".join(lines[start + 1:end])
        chapters.append((str(chapter_id), body))
    return chapters


def _extract_yaml_block(body: str) -> tuple[dict[str, Any] | None, str | None]:
    """提取章节 body 中的第一个 ```yaml ... ``` 围栏块。返回 (parsed_dict, error_msg)。"""
    lines = body.splitlines()
    start_idx = None
    for i, line in enumerate(lines):
        if YAML_FENCE_OPEN.match(line.strip()):
            start_idx = i
            break
    if start_idx is None:
        return None, "未找到 ```yaml 围栏块"
    end_idx = None
    for j in range(start_idx + 1, len(lines)):
        if lines[j].strip().startswith("```"):
            end_idx = j
            break
    if end_idx is None:
        return None, "yaml 围栏块未闭合"
    content = "\n".join(lines[start_idx + 1:end_idx])
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        return None, f"yaml 解析失败：{e}"
    if not isinstance(data, dict):
        return None, "yaml 块解析结果不是对象"
    return data, None


def _check_task_plan(
    text: str,
    rules: dict[str, Any],
) -> list[Issue]:
    issues: list[Issue] = []
    field_cfg = rules.get("chapter_task_plan_required_fields", {}) or {}
    required_fields = field_cfg.get("per_chapter_required_fields", []) or []
    error_code = field_cfg.get("error_code", "E_TASK_PLAN_FIELD_MISSING")

    chapters = _split_task_plan_chapters(text, rules)
    if not chapters:
        issues.append(Issue(
            code=error_code,
            severity="FAIL",
            chapter_id="-",
            message="chapter_task_plan.md 未找到 '### Chapter N' / '### 章节 N' 章节分隔",
            details={"required_fields": required_fields},
        ))
        return issues

    for cid, body in chapters:
        data, err = _extract_yaml_block(body)
        if err:
            issues.append(Issue(
                code=error_code,
                severity="FAIL",
                chapter_id=cid,
                message=f"章节 {cid}：{err}",
                details={"required_fields": required_fields},
            ))
            continue
        missing: list[str] = []
        for field in required_fields:
            if field not in data:
                missing.append(field)
        if missing:
            issues.append(Issue(
                code=error_code,
                severity="FAIL",
                chapter_id=cid,
                message=f"章节 {cid}：yaml 块缺失字段 {missing}",
                details={"missing_fields": missing, "required_fields": required_fields},
            ))
    return issues


# ============================================================================
# 主流程
# ============================================================================
def _run_check_task_plan(
    paths: dict[str, Path],
    rules: dict[str, Any],
) -> tuple[str, list[Issue], dict[str, Any]]:
    issues: list[Issue] = []

    if not paths["task_plan"].exists():
        issues.append(Issue(
            code="E_TASK_PLAN_FIELD_MISSING",
            severity="FAIL",
            chapter_id="-",
            message=f"task_plan 文件不存在：{paths['task_plan']}",
        ))
        return "FAIL", issues, {"mode": "check-task-plan", "task_plan": str(paths["task_plan"])}

    text = paths["task_plan"].read_text(encoding="utf-8")
    issues.extend(_check_task_plan(text, rules))

    has_fail = any(i.severity == "FAIL" for i in issues)
    has_warn = any(i.severity == "WARN" for i in issues)
    summary = {
        "mode": "check-task-plan",
        "task_plan": str(paths["task_plan"]),
        "fail_count": sum(1 for i in issues if i.severity == "FAIL"),
        "warn_count": sum(1 for i in issues if i.severity == "WARN"),
    }
    if has_fail:
        return "FAIL", issues, summary
    if has_warn:
        return "WARN", issues, summary
    return "PASS", issues, summary


def _run_check_draft(
    paths: dict[str, Path],
    rules: dict[str, Any],
    user_role: str | None,
    role_explicit: bool,
    allow_generated_refs: bool,
) -> tuple[str, list[Issue], dict[str, Any]]:
    issues: list[Issue] = []
    summary: dict[str, Any] = {
        "mode": "check-draft",
        "outline": str(paths["outline"]),
        "draft": str(paths["draft"]),
    }

    # 读 outline.json
    if not paths["outline"].exists():
        issues.append(Issue(
            code="E_MISSING_CHAPTER",
            severity="FAIL",
            chapter_id="-",
            message=f"outline.json 不存在：{paths['outline']}",
        ))
        return "FAIL", issues, summary

    try:
        outline = _load_outline(paths["outline"])
    except json.JSONDecodeError as e:
        issues.append(Issue(
            code="E_MISSING_CHAPTER",
            severity="FAIL",
            chapter_id="-",
            message=f"outline.json 解析失败：{e}",
        ))
        return "FAIL", issues, summary

    paper_type = outline.get("paper_type")
    summary["paper_type"] = paper_type

    # 非开题报告直接 PASS
    if paper_type != "开题报告":
        summary["skipped"] = True
        return "PASS", [], summary

    # 读正文
    if not paths["draft"].exists():
        issues.append(Issue(
            code="E_MISSING_CHAPTER",
            severity="FAIL",
            chapter_id="-",
            message=f"full_draft.md 不存在：{paths['draft']}",
        ))
        return "FAIL", issues, summary

    draft_text = paths["draft"].read_text(encoding="utf-8")

    # 解决 user_role
    effective_role = user_role
    if not role_explicit:
        if effective_role is None:
            effective_role = _load_progress_user_role(paths["progress"])
        if effective_role is None:
            effective_role = "default"
            issues.append(Issue(
                code="W_USER_ROLE_FALLBACK",
                severity="WARN",
                chapter_id="-",
                message="未传 --user-role 也未在 .progress.json 找到 user_role，回退 default",
                details={"resolved_user_role": "default"},
            ))
    summary["user_role"] = effective_role

    outline_chapters = outline.get("chapters", []) or []
    outline_by_id = {str(ch.get("chapter_id", "")): ch for ch in outline_chapters if ch.get("chapter_id") is not None}

    # 1. forbidden chapters 检测（outline 级别）
    issues.extend(_check_forbidden_chapters(outline_chapters, rules))

    # 2. proposal_section_map 解析/推断
    section_map = outline.get("proposal_section_map")
    map_inferred = False
    if not isinstance(section_map, dict) or not section_map:
        # 自动推断
        inferred = _infer_section_map(outline_chapters, rules)
        if inferred is None:
            issues.append(Issue(
                code="E_MISSING_SECTION_MAP",
                severity="FAIL",
                chapter_id="-",
                message=(
                    "outline.json 未提供 proposal_section_map 且无法按关键词自动推断 "
                    "5 个标准板块（background/literature/method/outcomes/schedule）"
                ),
                details={"required_keys": ["background", "literature", "method", "outcomes", "schedule"]},
            ))
            section_map = {}
        else:
            section_map = inferred
            map_inferred = True
    summary["proposal_section_map"] = section_map
    summary["section_map_inferred"] = map_inferred

    # 3. 解析正文
    draft_chapters, refs_line, _ = _parse_draft(draft_text, rules, allow_generated_refs)
    summary["draft_chapter_count"] = len(draft_chapters)
    summary["draft_refs_section_line"] = refs_line

    # 4. 章节匹配
    outline_to_draft, draft_to_outline = _match_outline_to_draft(
        outline_chapters, draft_chapters, rules,
    )

    # 5. E_MISSING_CHAPTER（outline 中存在但正文没有）
    for cid, ch in outline_by_id.items():
        if outline_to_draft.get(cid) is None:
            issues.append(Issue(
                code="E_MISSING_CHAPTER",
                severity="FAIL",
                chapter_id=cid,
                message=f"outline 章节 '{ch.get('chapter_title', cid)}' 在正文中缺失",
                details={"chapter_title": ch.get("chapter_title", "")},
            ))

    # 6. E_EXTRA_CHAPTER（正文有但 outline 中找不到）
    for j, dch in enumerate(draft_chapters):
        if draft_to_outline.get(j) is None:
            issues.append(Issue(
                code="E_EXTRA_CHAPTER",
                severity="FAIL",
                chapter_id="-",
                message=f"正文 ## 标题 '{dch.title_raw}' 在 outline.json 中找不到对应章节",
                line=dch.line,
                details={"draft_title": dch.title_raw, "draft_normalized": dch.title_normalized},
            ))

    # 7. 必需元素 + 引用密度（按 section_map 定位）
    if section_map:
        # outcomes 用 user_role 区分
        for sid, cid_list in section_map.items():
            for cid in cid_list:
                dch = outline_to_draft.get(cid)
                if dch is None:
                    continue
                issues.extend(_check_required_elements(sid, dch, rules))
                issues.extend(_check_citation_density(sid, dch, rules))
                if sid == "outcomes":
                    issues.extend(_check_outcomes_structure(dch, effective_role, rules))
                if sid == "schedule":
                    issues.extend(_check_schedule_completeness(dch, rules))

    # 8. 章节比例
    if section_map:
        issues.extend(_check_proportion(
            section_map, outline_to_draft, outline_by_id, rules,
        ))

    # 9. 项目化风格
    issues.extend(_check_project_report_style(draft_text, draft_chapters, rules))

    has_fail = any(i.severity == "FAIL" for i in issues)
    has_warn = any(i.severity == "WARN" for i in issues)
    summary["fail_count"] = sum(1 for i in issues if i.severity == "FAIL")
    summary["warn_count"] = sum(1 for i in issues if i.severity == "WARN")
    if has_fail:
        return "FAIL", issues, summary
    if has_warn:
        return "WARN", issues, summary
    return "PASS", issues, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="开题报告专用校验工具")
    parser.add_argument("--project", required=True, help="项目 ID")
    parser.add_argument(
        "--mode",
        choices=["check-draft", "check-task-plan"],
        default="check-draft",
        help="校验模式（缺省 check-draft）",
    )
    parser.add_argument("--outline", default=None, help="outline.json 路径（缺省自动定位）")
    parser.add_argument("--draft", default=None, help="full_draft.md 路径（缺省自动定位）")
    parser.add_argument("--task-plan", default=None, help="chapter_task_plan.md 路径（缺省自动定位）")
    parser.add_argument(
        "--user-role",
        choices=["undergraduate", "master", "phd", "default"],
        default=None,
        help="用户职业（缺省从 .progress.json::user_role 读取）",
    )
    parser.add_argument(
        "--rules",
        default=None,
        help=f"proposal_rules.yaml 路径（缺省 {DEFAULT_RULES}）",
    )
    parser.add_argument(
        "--allow-generated-references-section",
        action="store_true",
        help="--mode=check-draft 时跳过文档末尾'## 参考文献'段的 E_EXTRA_CHAPTER/E_FORBIDDEN_CHAPTER 判断",
    )
    args = parser.parse_args(argv)

    paths = _resolve_paths(args)

    if not paths["rules"].exists():
        return _emit_arg_error(f"rules 文件不存在：{paths['rules']}")

    try:
        rules = _load_rules(paths["rules"])
    except yaml.YAMLError as e:
        return _emit_arg_error(f"rules 文件解析失败：{e}")

    role_explicit = args.user_role is not None

    if args.mode == "check-task-plan":
        result, issues, summary = _run_check_task_plan(paths, rules)
    else:
        result, issues, summary = _run_check_draft(
            paths,
            rules,
            user_role=args.user_role,
            role_explicit=role_explicit,
            allow_generated_refs=args.allow_generated_references_section,
        )

    return _emit_result(result, issues, summary)


if __name__ == "__main__":
    sys.exit(main())
