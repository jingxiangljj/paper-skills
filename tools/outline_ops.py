"""outline_ops.py — outline.json 校验、创建与状态管理。

子命令：
    validate     校验 outline.json 结构与字段合规性
    create       创建空白 outline.json（含基本元信息）
    transition   修改章节的 status 字段（受状态机约束）
    get-chapter  输出指定章节的完整字段（JSON）

统一约定：
- 输出协议：stdout 第一行固定为
        OUTLINE_OPS_RESULT: OK | INVALID | ERROR
  下游 prose / Skill 用前缀匹配判断分支
- exit code：0=OK/INVALID, 1=bad args/ERROR, 2=validation failed (validate 子命令)

用法示例：
    python tools/outline_ops.py validate --path drafts/outline.json
    python tools/outline_ops.py validate --path drafts/outline.json --fix

    python tools/outline_ops.py create --project proj_001 \
        --title "基于深度学习的文本分类研究" --paper_type 论文

    python tools/outline_ops.py transition --path drafts/outline.json \
        --chapter_id 1 --to in_progress

    python tools/outline_ops.py get-chapter --path drafts/outline.json \
        --chapter_id 2
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

# 兜底 UTF-8 输出
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from runtime import loader  # noqa: E402

DEFAULT_PROJECTS_ROOT = Path.home() / ".research-assistant" / "projects"
_SCHEMA_FILE = ROOT / "runtime" / "schema" / "outline_schema.yaml"
_PROPOSAL_RULES_FILE = ROOT / "runtime" / "schema" / "proposal_rules.yaml"
_PROPOSAL_RULES_CACHE: dict[str, Any] | None = None  # lazy


def _load_proposal_rules() -> dict[str, Any]:
    """懒加载 proposal_rules.yaml，仅在 paper_type=开题报告 校验时使用。

    若文件不存在（仓库残缺），返回空 dict，调用方据此 graceful degrade。
    """
    global _PROPOSAL_RULES_CACHE
    if _PROPOSAL_RULES_CACHE is None:
        if not _PROPOSAL_RULES_FILE.exists():
            _PROPOSAL_RULES_CACHE = {}
        else:
            with open(_PROPOSAL_RULES_FILE, encoding="utf-8") as f:
                _PROPOSAL_RULES_CACHE = (yaml.safe_load(f) or {}).get("proposal", {})
    return _PROPOSAL_RULES_CACHE

# ============================================================================
# Schema 加载
# ============================================================================
def _load_outline_schema() -> dict[str, Any]:
    """加载 outline_schema.yaml，返回原始字典。"""
    if not _SCHEMA_FILE.exists():
        raise FileNotFoundError(f"Schema file not found: {_SCHEMA_FILE}")
    with open(_SCHEMA_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


_SCHEMA: dict[str, Any] = _load_outline_schema()


def _get_field_spec(entity_key: str, field_name: str) -> dict[str, Any] | None:
    """从 schema 中查找某实体某字段的 spec。"""
    entity = _SCHEMA.get(entity_key, {})
    for field in entity.get("fields", []):
        if field.get("name") == field_name:
            return field
    return None


def _get_enum(entity_key: str, field_name: str) -> list[Any]:
    """获取字段的 enum 值列表。"""
    spec = _get_field_spec(entity_key, field_name)
    if spec:
        return spec.get("enum", [])
    return []


def _get_subfield_enum(entity_key: str, field_name: str, subfield_name: str) -> list[Any]:
    """获取 object 子字段的 enum 值列表。"""
    spec = _get_field_spec(entity_key, field_name)
    if not spec:
        return []
    for subfield in spec.get("sub_fields", []):
        if subfield.get("name") == subfield_name:
            return subfield.get("enum", [])
    return []


_FIGURE_HINT_DEFAULTS: dict[str, Any] = {
    "needs_figure": False,
    "figure_type_hint": "none",
    "needs_table": False,
}

_PLANTUML_KEYWORDS = ("流程", "架构", "算法", "模型", "示意", "类图")
_ANTV_KEYWORDS = ("实验", "结果", "数据", "统计", "对比", "分布", "性能")
_INFOGRAPHIC_KEYWORDS = ("概览", "综合", "信息图")


def _chapter_multimodal_text(ch: dict[str, Any]) -> str:
    """Collect chapter/subtask text used for multimodal hint inference."""
    parts = [
        str(ch.get("chapter_description") or ""),
        str(ch.get("chapter_title") or ""),
    ]
    subtasks = ch.get("subtasks")
    if isinstance(subtasks, list):
        for st in subtasks:
            if isinstance(st, dict):
                parts.append(str(st.get("description") or ""))
                parts.append(str(st.get("section_title") or ""))
    return " ".join(parts)


def _infer_multimodal_hints(ch: dict[str, Any]) -> dict[str, Any]:
    """Infer multimodal_hints from chapter and subtask keywords."""
    text = _chapter_multimodal_text(ch)
    hints = dict(_FIGURE_HINT_DEFAULTS)
    if any(keyword in text for keyword in _ANTV_KEYWORDS):
        hints["needs_figure"] = True
        hints["figure_type_hint"] = "AntV"
    elif any(keyword in text for keyword in _PLANTUML_KEYWORDS):
        hints["needs_figure"] = True
        hints["figure_type_hint"] = "PlantUML"
    elif any(keyword in text for keyword in _INFOGRAPHIC_KEYWORDS):
        hints["needs_figure"] = True
        hints["figure_type_hint"] = "Infographic"
    return hints


def _fill_missing_multimodal_hints(ch: dict[str, Any]) -> list[str]:
    """Fill missing multimodal_hints fields without overwriting existing values."""
    inferred = _infer_multimodal_hints(ch)
    existing = ch.get("multimodal_hints")
    if not isinstance(existing, dict):
        ch["multimodal_hints"] = dict(inferred)
        return list(inferred.keys())

    filled: list[str] = []
    for key, value in inferred.items():
        if key not in existing:
            existing[key] = value
            filled.append(key)
    return filled


# ============================================================================
# 输出协议
# ============================================================================
def _emit(result: str, lines: list[str] | None = None) -> int:
    """统一输出 + 返回 exit code。

    result: "OK" | "INVALID" | "ERROR"
    """
    print(f"OUTLINE_OPS_RESULT: {result}")
    if lines:
        for line in lines:
            print(line)
    return 0 if result == "OK" else (2 if result == "INVALID" else 1)


# ============================================================================
# 文件读写
# ============================================================================
def _read_outline(path: Path) -> dict[str, Any]:
    """读取 outline.json，返回解析后的字典。"""
    if not path.exists():
        raise FileNotFoundError(f"文件不存在：{path}")
    text = path.read_text(encoding="utf-8")
    return json.loads(text)


def _write_outline(path: Path, data: dict[str, Any]) -> None:
    """写回 outline.json。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


# ============================================================================
# 开题报告 (paper_type=开题报告) 专用校验
# ============================================================================
def _validate_forbidden_chapters(data: dict[str, Any], errors: list[str]) -> None:
    """命中 proposal.forbidden_chapters_in_outline 关键词时报错。"""
    rules = _load_proposal_rules()
    if not rules:
        return  # graceful degrade
    forbidden = rules.get("forbidden_chapters_in_outline") or []
    if not forbidden:
        return
    chapters = data.get("chapters") or []
    for i, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            continue
        title = str(ch.get("chapter_title") or "")
        if not title:
            continue
        for entry in forbidden:
            if not isinstance(entry, dict):
                continue
            keyword = entry.get("keyword")
            if not keyword:
                continue
            if keyword in title:
                reason = entry.get("reason", "")
                errors.append(
                    f"chapters[{i}]: chapter_title {title!r} 命中禁止章节关键词 {keyword!r}（{reason}）"
                )


def _validate_proposal_section_map(
    data: dict[str, Any],
    errors: list[str],
    warnings: list[str],
) -> None:
    """proposal_section_map 完整性校验 + 关键词自动推断豁免。"""
    rules = _load_proposal_rules()
    if not rules:
        return  # graceful degrade

    chapters = data.get("chapters") or []
    chapter_id_set: set[str] = set()
    chapter_titles: list[tuple[str, str]] = []
    for ch in chapters:
        if not isinstance(ch, dict):
            continue
        cid = ch.get("chapter_id")
        cid_str = "" if cid is None else str(cid)
        if cid_str:
            chapter_id_set.add(cid_str)
        chapter_titles.append((cid_str, str(ch.get("chapter_title") or "")))

    section_map = data.get("proposal_section_map")
    map_cfg = rules.get("section_mapping") or {}
    map_keys = map_cfg.get("map_keys") or []
    val_rules = map_cfg.get("validation_rules") or {}

    if isinstance(section_map, dict):
        # Case A: 显式声明 map
        if val_rules.get("all_5_keys_required"):
            for k in map_keys:
                if k not in section_map:
                    errors.append(
                        f"proposal_section_map: 缺少 key {k!r}（错误码 E_INCOMPLETE_SECTION_MAP）"
                    )
        for k, cid_list in section_map.items():
            if not isinstance(cid_list, list):
                errors.append(
                    f"proposal_section_map[{k!r}]: 必须是列表，实际为 {type(cid_list).__name__}"
                )
                continue
            if not val_rules.get("empty_list_allowed", True) and len(cid_list) == 0:
                errors.append(
                    f"proposal_section_map[{k!r}]: 章节列表为空（错误码 E_EMPTY_SECTION_MAP）"
                )
            if val_rules.get("chapter_id_must_exist"):
                for cid in cid_list:
                    if str(cid) not in chapter_id_set:
                        errors.append(
                            f"proposal_section_map[{k!r}]: chapter_id {cid!r} 在 outline.chapters 中不存在（错误码 E_INVALID_MAP_REF）"
                        )
        return

    # Case B: 缺失 — 尝试关键词自动推断豁免（v6 P0-1）
    standard_sections = rules.get("standard_sections") or []
    inferred: dict[str, list[str]] = {}
    missing_section_ids: list[str] = []
    for sec in standard_sections:
        if not isinstance(sec, dict):
            continue
        sec_id = sec.get("id")
        if not sec_id:
            continue
        keywords = sec.get("keywords") or []
        matched: list[str] = []
        for cid, title in chapter_titles:
            if any(kw in title for kw in keywords):
                matched.append(cid)
        if matched:
            inferred[sec_id] = matched
        else:
            missing_section_ids.append(sec_id)

    if missing_section_ids:
        errors.append(
            f"proposal_section_map 缺失且关键词自动推断失败：未能定位标准板块 {missing_section_ids}"
            f"（错误码 E_MISSING_SECTION_MAP）。请在 outline.json 顶层显式声明 proposal_section_map。"
        )
    else:
        warnings.append(
            f"WARNING: proposal_section_map 缺失但关键词推断成功（{inferred}）；"
            f"建议在 outline.json 顶层显式声明 proposal_section_map 以避免歧义"
        )


# ============================================================================
# validate 子命令
# ============================================================================
def _validate_outline(data: dict[str, Any], fix: bool = False) -> tuple[list[str], list[str], bool]:
    """校验 outline.json，返回 (errors, warnings, was_fixed)。

    errors: 致命错误列表
    warnings: 非致命警告列表
    was_fixed: 是否执行了自动修复
    """
    errors: list[str] = []
    warnings: list[str] = []
    was_fixed = False

    # --- 顶层必填字段 ---
    if not data.get("title"):
        errors.append("缺少必填字段 'title'")
    if not data.get("paper_type"):
        errors.append("缺少必填字段 'paper_type'")
    else:
        allowed_types = _get_enum("outline", "paper_type")
        if allowed_types and data["paper_type"] not in allowed_types:
            errors.append(
                f"paper_type 值 {data['paper_type']!r} 不在允许范围：{allowed_types}"
            )

    # citation_style：缺失时补默认值（不算错误）
    citation_enum = _get_enum("outline", "citation_style")
    if "citation_style" not in data:
        data["citation_style"] = "gb_t_7714"
    elif citation_enum and data["citation_style"] not in citation_enum:
        errors.append(
            f"citation_style 值 {data['citation_style']!r} 不在允许范围：{citation_enum}"
        )

    # language / abstract / keywords：create 不写入；validate --fix 可补齐；
    # freeze-outline 使用 fix=False，因此只校验不回写缺省配置。
    language_enum = _get_enum("outline", "language")
    language = data.get("language")
    if language is None:
        if fix:
            data["language"] = "zh"
            language = "zh"
            was_fixed = True
            warnings.append("WARNING: language 缺失，已自动补为 zh")
        else:
            language = "zh"
    elif language_enum and language not in language_enum:
        errors.append(f"language 值 {language!r} 不在允许范围：{language_enum}")

    default_variants = ["zh", "en"] if language == "zh" else ["en"]
    if "abstract" not in data or data.get("abstract") is None:
        if fix:
            data["abstract"] = {
                "enabled": False,
                "variants": default_variants,
                "word_limit": {"zh": 300, "en": 200},
            }
            was_fixed = True
            warnings.append("WARNING: abstract 缺失，已自动补默认配置")
    elif not isinstance(data.get("abstract"), dict):
        errors.append("abstract 必须是对象")
    else:
        abstract = data["abstract"]
        if fix:
            if "enabled" not in abstract:
                abstract["enabled"] = False
                was_fixed = True
            if "variants" not in abstract:
                abstract["variants"] = default_variants
                was_fixed = True
            if "word_limit" not in abstract:
                abstract["word_limit"] = {"zh": 300, "en": 200}
                was_fixed = True
        if abstract.get("enabled") is True and not abstract.get("variants"):
            errors.append("abstract.enabled=true 时 variants 不能为空")

    if "keywords" not in data or data.get("keywords") is None:
        if fix:
            data["keywords"] = {
                "enabled": False,
                "variants": default_variants,
                "count_limit": 5,
            }
            was_fixed = True
            warnings.append("WARNING: keywords 缺失，已自动补默认配置")
    elif not isinstance(data.get("keywords"), dict):
        errors.append("keywords 必须是对象")
    else:
        keywords = data["keywords"]
        if fix:
            if "enabled" not in keywords:
                keywords["enabled"] = False
                was_fixed = True
            if "variants" not in keywords:
                keywords["variants"] = default_variants
                was_fixed = True
            if "count_limit" not in keywords:
                keywords["count_limit"] = 5
                was_fixed = True
        if keywords.get("enabled") is True and not keywords.get("variants"):
            errors.append("keywords.enabled=true 时 variants 不能为空")

    # --- chapters ---
    chapters = data.get("chapters")
    if not chapters:
        errors.append("缺少必填字段 'chapters' 或 chapters 为空")
        return errors, warnings, was_fixed

    if not isinstance(chapters, list):
        errors.append("'chapters' 必须是列表")
        return errors, warnings, was_fixed

    research_mode_enum = _get_enum("chapter", "research_mode")
    phase_enum = _get_enum("chapter", "phase")
    status_enum = _get_enum("chapter", "status")
    figure_type_enum = _get_subfield_enum("chapter", "multimodal_hints", "figure_type_hint")
    seen_ids: list[str] = []
    fixed_chapters: list[str] = []
    fixed_multimodal: list[str] = []

    for i, ch in enumerate(chapters):
        prefix = f"chapters[{i}]"
        if not isinstance(ch, dict):
            errors.append(f"{prefix}: 章节必须是对象")
            continue

        # 必填字段
        for req_field in ("chapter_id", "chapter_title", "chapter_description", "research_mode"):
            if not ch.get(req_field):
                errors.append(f"{prefix}: 缺少必填字段 '{req_field}'")

        # chapter_id 格式
        cid = ch.get("chapter_id")
        if cid is not None:
            cid_str = str(cid)
            if not re.match(r"^[0-9]+$", cid_str):
                errors.append(f"{prefix}: chapter_id 格式错误，应为纯数字字符串，实际为 {cid_str!r}")
            seen_ids.append(cid_str)

        # research_mode 枚举
        rm = ch.get("research_mode")
        if rm and research_mode_enum and rm not in research_mode_enum:
            errors.append(f"{prefix}: research_mode 值 {rm!r} 不在允许范围：{research_mode_enum}")

        # phase：缺失时可自动推断
        if "phase" not in ch or ch.get("phase") is None:
            if fix and rm:
                inferred = 2 if rm == "no_search_summary" else 1
                ch["phase"] = inferred
                fixed_chapters.append(f"  chapter_id={cid}: phase 自动推断为 {inferred}")
                was_fixed = True
            else:
                errors.append(f"{prefix}: 缺少必填字段 'phase'")
        else:
            phase_val = ch["phase"]
            if phase_enum and phase_val not in phase_enum:
                errors.append(f"{prefix}: phase 值 {phase_val!r} 不在允许范围：{phase_enum}")

        # multimodal_hints: optional, but validate --fix can infer missing fields.
        multimodal = ch.get("multimodal_hints")
        if multimodal is None:
            if fix:
                filled = _fill_missing_multimodal_hints(ch)
                fixed_multimodal.append(
                    f"  chapter_id={cid}: multimodal_hints auto-filled fields={filled}"
                )
                was_fixed = True
            else:
                warnings.append(
                    f"WARNING: chapter_id={cid}: missing optional multimodal_hints; run validate --fix to infer defaults"
                )
        elif not isinstance(multimodal, dict):
            errors.append(f"{prefix}: multimodal_hints must be an object")
        else:
            figure_type = multimodal.get("figure_type_hint")
            if fix and figure_type == "agg_drawing":
                # 删除已弃用枚举值，让后续推断重新填充。
                # 直接改为 'none' 会让 _fill_missing 跳过推断，导致历史项目章节
                # 即便描述里含'实验/统计'这类 AntV 关键词也丢失类型推断。
                multimodal.pop("figure_type_hint", None)
                fixed_multimodal.append(
                    f"  chapter_id={cid}: multimodal_hints.figure_type_hint deprecated value 'agg_drawing' removed; will re-infer"
                )
                was_fixed = True
                figure_type = None
            if figure_type is not None and figure_type not in figure_type_enum:
                errors.append(
                    f"{prefix}: multimodal_hints.figure_type_hint {figure_type!r} not in allowed values: {figure_type_enum}"
                )
            # cross_constraint：figure_type_hint != none 但 needs_figure=false 时
            # fix=False → ERROR（阻塞冻结）
            # fix=True  → WARNING（提示用户，不自动修改显式设置的值）
            _figure_type = multimodal.get("figure_type_hint", "none")
            _needs_figure = multimodal.get("needs_figure", False)
            if _figure_type and _figure_type != "none" and not _needs_figure:
                if fix:
                    warnings.append(
                        f"WARNING: chapter_id={cid}: multimodal_hints.figure_type_hint={_figure_type!r} "
                        f"但 needs_figure=false，建议将 needs_figure 设为 true 或 figure_type_hint 设为 none"
                    )
                else:
                    errors.append(
                        f"  chapter_id={cid}: multimodal_hints.figure_type_hint={_figure_type!r} "
                        f"但 needs_figure=false，逻辑矛盾（请将 needs_figure 设为 true 或 figure_type_hint 设为 none）"
                    )
            if fix:
                filled = _fill_missing_multimodal_hints(ch)
                if filled:
                    fixed_multimodal.append(
                        f"  chapter_id={cid}: multimodal_hints auto-filled fields={filled}"
                    )
                    was_fixed = True

        # status 枚举（可选字段，但如果存在需合法）
        if "status" in ch and ch["status"] is not None:
            if status_enum and ch["status"] not in status_enum:
                errors.append(f"{prefix}: status 值 {ch['status']!r} 不在允许范围：{status_enum}")

        # subtasks 校验
        subtasks = ch.get("subtasks")
        if subtasks and isinstance(subtasks, list):
            for j, st in enumerate(subtasks):
                st_prefix = f"{prefix}.subtasks[{j}]"
                if not isinstance(st, dict):
                    errors.append(f"{st_prefix}: subtask 必须是对象")
                    continue
                # section_id 必填 + 格式
                sid = st.get("section_id")
                if not sid:
                    errors.append(f"{st_prefix}: 缺少必填字段 'section_id'")
                elif not re.match(r"^[0-9]+\.[0-9]+$", str(sid)):
                    errors.append(f"{st_prefix}: section_id 格式错误，应为 'X.Y'，实际为 {sid!r}")
                elif cid and not str(sid).startswith(f"{cid}."):
                    errors.append(
                        f"{st_prefix}: section_id 前缀 {str(sid).split('.')[0]!r} "
                        f"与 chapter_id {cid!r} 不匹配"
                    )
                # section_title, description 必填
                if not st.get("section_title"):
                    errors.append(f"{st_prefix}: 缺少必填字段 'section_title'")
                if not st.get("description"):
                    errors.append(f"{st_prefix}: 缺少必填字段 'description'")

    # chapter_id 唯一性 + 连续性
    numeric_ids = []
    for sid in seen_ids:
        if sid.isdigit():
            numeric_ids.append(int(sid))
    if numeric_ids:
        if len(numeric_ids) != len(set(numeric_ids)):
            errors.append("chapter_id 存在重复")
        expected = list(range(1, len(numeric_ids) + 1))
        if sorted(numeric_ids) != expected:
            errors.append(
                f"chapter_id 不连续，期望 {expected}，实际 {sorted(numeric_ids)}"
            )

    # --- 交叉约束（warnings） ---
    for ch in chapters:
        rm = ch.get("research_mode")
        cid = ch.get("chapter_id")
        subtasks = ch.get("subtasks") or []

        # user_data_only 不应提及搜索/引用
        if rm == "user_data_only":
            for st in subtasks:
                desc = st.get("description", "")
                if re.search(r"搜索文献|引用", desc):
                    warnings.append(
                        f"WARNING: chapter_id={cid} (user_data_only) "
                        f"subtask '{st.get('section_id')}' 描述中包含搜索/引用相关词汇"
                    )

        # no_search_summary 通常是最后一章
        if rm == "no_search_summary" and numeric_ids:
            max_id = max(numeric_ids)
            if cid and cid.isdigit() and int(cid) != max_id:
                warnings.append(
                    f"WARNING: chapter_id={cid} (no_search_summary) "
                    f"通常应为最后一章（当前最大 chapter_id={max_id}）"
                )

    if fixed_chapters:
        warnings.insert(0, "WARNING: 以下章节 phase 字段缺失，已自动推断：")
        warnings[1:1] = fixed_chapters
    if fixed_multimodal:
        warnings.append("WARNING: multimodal_hints fields were auto-filled:")
        warnings.extend(fixed_multimodal)

    # --- paper_type=开题报告 专用校验 ---
    # 严格保持：当 paper_type != "开题报告" 时，行为与原代码字节级一致。
    if data.get("paper_type") == "开题报告":
        _validate_forbidden_chapters(data, errors)
        _validate_proposal_section_map(data, errors, warnings)

    return errors, warnings, was_fixed


def cmd_validate(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    try:
        data = _read_outline(path)
    except FileNotFoundError as e:
        return _emit("ERROR", [str(e)])
    except json.JSONDecodeError as e:
        return _emit("ERROR", [f"JSON 解析失败：{e}"])

    errors, warnings, was_fixed = _validate_outline(data, fix=args.fix)

    if was_fixed:
        _write_outline(path, data)

    output: list[str] = []
    if warnings:
        output.extend(warnings)
    if errors:
        output.insert(0, f"# 校验失败：{len(errors)} 个错误")
        output.extend([f"- {e}" for e in errors])
        return _emit("INVALID", output)

    output.insert(0, f"# {path.name} 校验通过")
    if was_fixed:
        output.append("# 已自动修复缺失字段并写回文件")
    return _emit("OK", output)


# ============================================================================
# create 子命令
# ============================================================================
def cmd_create(args: argparse.Namespace) -> int:
    project = args.project
    title = args.title
    paper_type = args.paper_type
    citation_style = args.citation_style or "gb_t_7714"

    # 校验 paper_type
    allowed_types = _get_enum("outline", "paper_type")
    if allowed_types and paper_type not in allowed_types:
        return _emit("ERROR", [
            f"paper_type 值 {paper_type!r} 不在允许范围：{allowed_types}"
        ])

    # 校验 citation_style
    citation_enum = _get_enum("outline", "citation_style")
    if citation_enum and citation_style not in citation_enum:
        return _emit("ERROR", [
            f"citation_style 值 {citation_style!r} 不在允许范围：{citation_enum}"
        ])

    target_dir = DEFAULT_PROJECTS_ROOT / project / "drafts"
    target_path = target_dir / "outline.json"

    data: dict[str, Any] = {
        "title": title,
        "paper_type": paper_type,
        "citation_style": citation_style,
        "chapters": [],
    }

    _write_outline(target_path, data)
    return _emit("OK", [f"# 已创建：{target_path}"])


# ============================================================================
# transition 子命令
# ============================================================================
_VALID_TRANSITIONS: dict[str, list[str]] = {
    "pending": ["in_progress"],
    "in_progress": ["completed"],
    "completed": [],
}


def cmd_transition(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    chapter_id = str(args.chapter_id)
    to_status = args.to

    # 校验目标状态合法
    status_enum = _get_enum("chapter", "status")
    if status_enum and to_status not in status_enum:
        return _emit("ERROR", [
            f"目标状态 {to_status!r} 不在允许范围：{status_enum}"
        ])

    try:
        data = _read_outline(path)
    except FileNotFoundError as e:
        return _emit("ERROR", [str(e)])
    except json.JSONDecodeError as e:
        return _emit("ERROR", [f"JSON 解析失败：{e}"])

    # 查找目标章节
    chapters = data.get("chapters", [])
    target_ch = None
    for ch in chapters:
        if str(ch.get("chapter_id")) == chapter_id:
            target_ch = ch
            break

    if target_ch is None:
        return _emit("ERROR", [f"未找到 chapter_id={chapter_id!r}"])

    current_status = target_ch.get("status", "pending")

    # 校验转移合法性
    allowed = _VALID_TRANSITIONS.get(current_status, [])
    if to_status not in allowed:
        return _emit("INVALID", [
            f"# 状态转移不合法：{current_status!r} → {to_status!r}",
            f"# 当前允许的目标状态：{allowed}",
        ])

    # 执行转移
    target_ch["status"] = to_status
    _write_outline(path, data)

    return _emit("OK", [
        f"# chapter_id={chapter_id}: {current_status} → {to_status}",
    ])


# ============================================================================
# get-chapter 子命令
# ============================================================================
def cmd_get_chapter(args: argparse.Namespace) -> int:
    path = Path(args.path).expanduser().resolve()
    chapter_id = str(args.chapter_id)

    try:
        data = _read_outline(path)
    except FileNotFoundError as e:
        return _emit("ERROR", [str(e)])
    except json.JSONDecodeError as e:
        return _emit("ERROR", [f"JSON 解析失败：{e}"])

    chapters = data.get("chapters", [])
    for ch in chapters:
        if str(ch.get("chapter_id")) == chapter_id:
            # 输出 OK 后紧跟 JSON
            print("OUTLINE_OPS_RESULT: OK")
            print(json.dumps(ch, ensure_ascii=False, indent=2))
            return 0

    return _emit("ERROR", [f"未找到 chapter_id={chapter_id!r}"])


# ============================================================================
# CLI
# ============================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="outline.json 校验、创建与状态管理")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # validate
    p_validate = sub.add_parser("validate", help="校验 outline.json")
    p_validate.add_argument("--path", required=True, help="outline.json 路径")
    p_validate.add_argument(
        "--fix", action="store_true",
        help="自动推断缺失的 phase 字段并写回",
    )

    # create
    p_create = sub.add_parser("create", help="创建空白 outline.json")
    p_create.add_argument("--project", required=True, help="项目 ID")
    p_create.add_argument("--title", required=True, help="论文标题")
    p_create.add_argument("--paper_type", required=True, help="文档类型")
    p_create.add_argument(
        "--citation_style", default=None,
        help="参考文献格式（默认 gb_t_7714）",
    )

    # transition
    p_trans = sub.add_parser("transition", help="修改章节 status")
    p_trans.add_argument("--path", required=True, help="outline.json 路径")
    p_trans.add_argument("--chapter_id", required=True, help="章节编号")
    p_trans.add_argument("--to", required=True, help="目标状态")

    # get-chapter
    p_get = sub.add_parser("get-chapter", help="输出指定章节的字段")
    p_get.add_argument("--path", required=True, help="outline.json 路径")
    p_get.add_argument("--chapter_id", required=True, help="章节编号")

    args = parser.parse_args()

    try:
        if args.cmd == "validate":
            return cmd_validate(args)
        if args.cmd == "create":
            return cmd_create(args)
        if args.cmd == "transition":
            return cmd_transition(args)
        if args.cmd == "get-chapter":
            return cmd_get_chapter(args)
    except Exception as e:  # noqa: BLE001
        return _emit("ERROR", [f"未捕获异常：{type(e).__name__}: {e}"])

    return _emit("ERROR", ["未知子命令"])


if __name__ == "__main__":
    sys.exit(main())
