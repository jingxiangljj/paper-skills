"""migrate_registry.py — Markdown 表格 → reference_registry.yaml 迁移工具。

支持 4 类项目：
    A. 标准独立的 sources/reference_registry.md
    B. registry 嵌入在 artifacts/evidence_table.md 等文件中
    C. 不规范表格（字段名变体、顺序不同）
    D. 完全没有 registry 文件 → 跳过，生成空 YAML + 标注

3 种执行模式：
    --dry-run（默认）：扫描 + 输出迁移计划报告，不实际写文件
    --apply：执行实际迁移
    --manual-fallback：对脚本无法处理的项目，输出半结构化 YAML 草稿

字段映射依据：tools/field_mapping.yaml

A.3 调研报告：docs/A3_migration_survey_report.md

用法：
    python tools/migrate_registry.py                   # dry-run 所有项目
    python tools/migrate_registry.py --project proj_001
    python tools/migrate_registry.py --apply --project proj_001
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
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
FIELD_MAPPING_PATH = ROOT / "tools" / "field_mapping.yaml"

# 用于在 B 类情况下识别"看起来像 registry"的源文件
B_CLASS_CANDIDATES = [
    "artifacts/evidence_table.md",
    "artifacts/evidence_table.csv",
]


# ============================================================================
# 数据结构
# ============================================================================
@dataclass
class FieldMapping:
    """field_mapping.yaml 的内存表示"""
    source_to_target: dict[str, str] = field(default_factory=dict)
    evidence_only: set[str] = field(default_factory=set)
    shared: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path = FIELD_MAPPING_PATH) -> "FieldMapping":
        if not path.exists():
            raise FileNotFoundError(f"field_mapping.yaml 不存在：{path}")
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        mapping = cls()
        for item in data.get("registry_fields", []) or []:
            mapping.source_to_target[item["source"]] = item["target"]
        mapping.evidence_only = set(data.get("evidence_only_fields", []) or [])
        mapping.shared = data.get("shared_fields", []) or []
        return mapping

    def classify_column(self, col: str) -> tuple[str, str | None]:
        """返回 (kind, target)。kind 取值：'registry' | 'evidence_only' | 'unknown'"""
        # 精确匹配
        if col in self.source_to_target:
            return "registry", self.source_to_target[col]
        if col in self.evidence_only:
            return "evidence_only", None
        # 大小写不敏感再试一次
        for src, tgt in self.source_to_target.items():
            if src.lower() == col.lower():
                return "registry", tgt
        return "unknown", None


@dataclass
class ProjectPlan:
    """单个项目的迁移计划"""
    project_id: str
    category: str  # "A" | "B" | "C" | "D"
    source_file: Path | None
    target_file: Path
    records: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unknown_columns: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"  项目: {self.project_id}",
            f"  类别: {self.category}",
            f"  源文件: {self.source_file or '(无)'}",
            f"  目标: {self.target_file}",
            f"  迁移条目数: {len(self.records)}",
        ]
        if self.unknown_columns:
            lines.append(f"  未识别列: {self.unknown_columns}")
        if self.warnings:
            lines.append(f"  警告: {len(self.warnings)} 条")
            for w in self.warnings[:5]:
                lines.append(f"    - {w}")
        if self.parse_errors:
            lines.append(f"  解析错误: {len(self.parse_errors)} 条")
            for e in self.parse_errors[:5]:
                lines.append(f"    - {e}")
        return "\n".join(lines)


# ============================================================================
# Markdown 表格解析
# ============================================================================
TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$")
SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")


def _split_row(line: str) -> list[str]:
    """切分一个 Markdown 表格行，去掉首尾 |"""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def parse_markdown_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """从文本中提取所有 Markdown 表格。

    返回 [(headers, rows), ...]。容错：忽略空行、跳过分隔符行。
    """
    tables: list[tuple[list[str], list[list[str]]]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if TABLE_LINE_RE.match(line):
            # 找到表头
            headers = _split_row(line)
            # 下一行应是分隔符
            if i + 1 < len(lines) and SEPARATOR_RE.match(lines[i + 1]):
                rows: list[list[str]] = []
                j = i + 2
                while j < len(lines) and TABLE_LINE_RE.match(lines[j]):
                    row = _split_row(lines[j])
                    # 跳过空行
                    if any(cell for cell in row):
                        # 长度对齐
                        if len(row) < len(headers):
                            row += [""] * (len(headers) - len(row))
                        elif len(row) > len(headers):
                            row = row[: len(headers)]
                        rows.append(row)
                    j += 1
                tables.append((headers, rows))
                i = j
                continue
        i += 1
    return tables


# ============================================================================
# 项目分类与迁移
# ============================================================================
def detect_category(project_root: Path) -> tuple[str, Path | None]:
    """探测项目的 registry 格式类别。返回 (category, source_file)。"""
    registry_md = project_root / "sources" / "reference_registry.md"
    if registry_md.exists():
        return "A", registry_md
    # 探测 B 类候选
    for rel in B_CLASS_CANDIDATES:
        candidate = project_root / rel
        if candidate.exists():
            # 简单嗅探：内容含 Markdown 表格 且 表头匹配 registry 字段
            try:
                text = candidate.read_text(encoding="utf-8")
            except Exception:
                continue
            tables = parse_markdown_tables(text)
            mapping = FieldMapping.load()
            for headers, _ in tables:
                registry_hits = sum(
                    1 for h in headers if mapping.classify_column(h)[0] == "registry"
                )
                # 阈值改为 2：包含任意 2 个 registry 字段即可识别为 B 类，避免最小格式被误判为 D 类
                if registry_hits >= 2:
                    return "B", candidate
    return "D", None


def build_records(
    headers: list[str],
    rows: list[list[str]],
    mapping: FieldMapping,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """把 Markdown 行转成 registry 记录。

    返回 (records, unknown_columns, warnings)。
    - registry 字段写入 record
    - evidence_only 字段跳过
    - unknown 字段以 unknown_field_<原名> 命名写入并记录警告
    """
    # 列分类
    col_classification: list[tuple[str, str, str | None]] = []  # (col, kind, target)
    unknown_columns: list[str] = []
    for col in headers:
        kind, target = mapping.classify_column(col)
        col_classification.append((col, kind, target))
        if kind == "unknown":
            unknown_columns.append(col)

    records: list[dict[str, Any]] = []
    warnings: list[str] = []

    for row_idx, row in enumerate(rows, start=1):
        record: dict[str, Any] = {}
        for (col, kind, target), value in zip(col_classification, row):
            value = value.strip()
            if not value:
                continue
            if kind == "registry":
                record[target] = _normalize_value(target, value)  # type: ignore[arg-type]
            elif kind == "evidence_only":
                continue
            else:
                # unknown
                record[f"unknown_field_{col}"] = value

        if not record:
            continue
        # 校验
        errors = loader.validate_record("reference", _strip_unknown(record))
        if errors:
            warnings.append(f"第 {row_idx} 行（id={record.get('id', '?')}）: {'; '.join(errors)}")
        records.append(record)

    return records, unknown_columns, warnings


def _normalize_value(target: str, value: str) -> Any:
    """根据目标字段做简单归一化。"""
    if target == "id":
        # 把 "[1]" / "1." / "1" 统一成 int
        clean = re.sub(r"[^\d]", "", value)
        if clean.isdigit():
            return int(clean)
        return value  # 让 schema 校验来报错
    if target == "year":
        # 抓 4 位数字
        match = re.search(r"\b(\d{4})\b", value)
        if match:
            return match.group(1)
        return value
    if target == "cited_in":
        # 逗号或顿号分隔
        parts = [p.strip() for p in re.split(r"[,，、]", value) if p.strip()]
        return parts if parts else [value]
    return value


def _strip_unknown(record: dict[str, Any]) -> dict[str, Any]:
    """validate_record 不接受 unknown_field_*，先剥掉再校验。"""
    return {k: v for k, v in record.items() if not k.startswith("unknown_field_")}


def plan_project(
    project_id: str,
    project_root: Path,
    mapping: FieldMapping,
) -> ProjectPlan:
    """对单个项目生成迁移计划，不写盘。"""
    target = project_root / "sources" / "reference_registry.yaml"
    category, source_file = detect_category(project_root)
    plan = ProjectPlan(
        project_id=project_id,
        category=category,
        source_file=source_file,
        target_file=target,
    )

    if category == "D" or source_file is None:
        plan.warnings.append("D 类项目：无 registry 源文件，将生成空 YAML 占位")
        return plan

    try:
        text = source_file.read_text(encoding="utf-8")
    except Exception as e:
        plan.parse_errors.append(f"读取文件失败：{e}")
        return plan

    tables = parse_markdown_tables(text)
    if not tables:
        plan.parse_errors.append("文件中未找到 Markdown 表格")
        return plan

    # B 类可能含多张表，挑 registry 字段最多的那张
    best = None
    best_score = -1
    for headers, rows in tables:
        score = sum(
            1 for h in headers if mapping.classify_column(h)[0] == "registry"
        )
        if score > best_score:
            best_score = score
            best = (headers, rows)
    if best is None or best_score == 0:
        plan.parse_errors.append("没有找到含 registry 字段的表格")
        return plan
    if best_score < len(loader.get_required_fields("reference")):
        # 必填字段没全找到，记为 C 类
        plan.category = "C"

    headers, rows = best
    records, unknown, warnings = build_records(headers, rows, mapping)
    plan.records = records
    plan.unknown_columns = unknown
    plan.warnings.extend(warnings)
    return plan


def apply_plan(plan: ProjectPlan) -> None:
    """实际执行迁移：写 YAML，备份源文件。"""
    plan.target_file.parent.mkdir(parents=True, exist_ok=True)

    # 备份源文件
    if plan.source_file and plan.source_file.exists() and plan.category == "A":
        bak = plan.source_file.with_suffix(plan.source_file.suffix + ".bak")
        bak.write_text(plan.source_file.read_text(encoding="utf-8"), encoding="utf-8")

    # 准备输出内容
    metadata: dict[str, Any] = {}
    if plan.category == "D":
        metadata["migration_status"] = "no_source_found"
    elif plan.category == "B":
        metadata["migrated_from"] = (
            str(plan.source_file.relative_to(plan.target_file.parent.parent.parent))
            if plan.source_file
            else "unknown"
        )
    elif plan.category == "C":
        metadata["migration_status"] = "partial_unknown_fields"
        metadata["unknown_columns"] = plan.unknown_columns

    if metadata:
        # 头部用注释方式记录元信息（供人工阅读）
        header_lines = ["# migration metadata (human-readable)"]
        for k, v in metadata.items():
            header_lines.append(f"# {k}: {v}")
        header = "\n".join(header_lines) + "\n\n"
    else:
        header = ""

    # 将元信息嵌入为结构化的 _meta key（不跳过 yaml.safe_load）
    output_data: Any
    if metadata:
        output_data = {"_meta": metadata, "records": plan.records}
    else:
        output_data = plan.records

    yaml_body = yaml.safe_dump(
        output_data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    plan.target_file.write_text(header + yaml_body, encoding="utf-8")


# ============================================================================
# CLI
# ============================================================================
def find_projects(projects_root: Path, project_id: str | None) -> list[tuple[str, Path]]:
    if project_id:
        path = projects_root / project_id
        if not path.exists():
            print(f"❌ 项目不存在：{path}", file=sys.stderr)
            return []
        return [(project_id, path)]
    if not projects_root.exists():
        return []
    return sorted(
        (p.name, p) for p in projects_root.iterdir() if p.is_dir()
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="reference_registry 迁移工具")
    parser.add_argument(
        "--projects-root",
        type=Path,
        default=DEFAULT_PROJECTS_ROOT,
        help=f"项目根目录（默认 {DEFAULT_PROJECTS_ROOT}）",
    )
    parser.add_argument(
        "--project",
        help="只处理指定项目（不指定则全部扫描）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="执行实际迁移（默认 dry-run）",
    )
    parser.add_argument(
        "--manual-fallback",
        action="store_true",
        help="对 C/D 类项目输出半结构化草稿供人工补全",
    )
    args = parser.parse_args()

    try:
        mapping = FieldMapping.load()
    except FileNotFoundError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1

    projects = find_projects(args.projects_root, args.project)
    if not projects:
        print("# MIGRATION_REPORT")
        print("没有发现可处理的项目")
        return 0

    print("# MIGRATION_REPORT")
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"模式: {mode}")
    print(f"项目数: {len(projects)}")
    print()

    summary: dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0}
    plans: list[ProjectPlan] = []
    for pid, proot in projects:
        plan = plan_project(pid, proot, mapping)
        plans.append(plan)
        summary[plan.category] += 1
        print(plan.summary())
        print()

    print("# 分类汇总")
    for cat, count in summary.items():
        print(f"  {cat} 类: {count}")
    print()

    if args.apply:
        print("# APPLY")
        for plan in plans:
            if plan.category in ("A", "B") or args.manual_fallback:
                apply_plan(plan)
                print(f"  ✅ {plan.project_id} → {plan.target_file}")
            else:
                print(f"  ⏭ {plan.project_id}（{plan.category} 类，未指定 --manual-fallback，跳过）")
    else:
        print("# DRY-RUN 结束")
        print("如果计划符合预期，使用 --apply 执行实际迁移。")
        print("对于 C / D 类项目，加 --manual-fallback 可生成占位草稿。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
