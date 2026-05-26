"""validate_tables.py — 论文表格块校验工具。

用途：
    扫描论文 Markdown 草稿中的 GFM pipe table，
    依据 runtime/schema/table_schema.yaml 校验格式、编号、列数、来源标注。

输出协议：
    stdout 第一行：TABLE_CHECK_RESULT: PASS | FAIL
    后续为详细违规清单。

Exit code：
    0 = 所有表格合规
    1 = 存在违规
    2 = 参数错误

用法：
    python scripts/validate_tables.py \
        --paper path/to/paper_v1.md \
        --registry path/to/reference_registry.yaml \
        --schema runtime/schema/table_schema.yaml
"""
from __future__ import annotations

import argparse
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


# ============================================================================
# 正则模式
# ============================================================================

# 表标题：**表 x-y 标题文本**
CAPTION_PATTERN = re.compile(
    r"^\*\*表\s+(\d+)-(\d+)\s+(.+?)\*\*\s*$"
)

# 来源标注行（全角或半角括号）
SOURCE_CITATION_PATTERN = re.compile(
    r"^[（(]来源：<sup>\[(\d+(?:,\s*\d+)*)\]</sup>[）)]\s*$"
)

# pipe table 行
PIPE_ROW_PATTERN = re.compile(r"^\s*\|.+\|\s*$")

# 分隔行（| --- | --- | 形式）
SEPARATOR_PATTERN = re.compile(
    r"^\s*\|(\s*:?-+:?\s*\|)+\s*$"
)

# 章节标题检测
CHAPTER_HEADING_PATTERN = re.compile(
    r"^##\s+|^#\s+第\s*(\d+)\s*章"
)

# 从 ## 标题中提取章号（如 ## 3 xxx 或 ## 第3章）
CHAPTER_NUM_FROM_HEADING = re.compile(
    r"^(?:##\s+(\d+)[\.\s]|##\s+第\s*(\d+)\s*章|#\s+第\s*(\d+)\s*章)"
)

# HTML table 检测
HTML_TABLE_PATTERN = re.compile(r"<table[\s>]", re.IGNORECASE)


# ============================================================================
# 数据结构
# ============================================================================

class Violation:
    """单条违规记录。"""

    def __init__(self, code: str, message: str, location: str = ""):
        self.code = code
        self.message = message
        self.location = location

    def format(self) -> str:
        loc = f" (位置：{self.location})" if self.location else ""
        return f"[{self.code}]{loc} {self.message}"


class TableBlock:
    """解析出的一个表格块。"""

    def __init__(
        self,
        caption_line: int | None,
        caption_chapter: int | None,
        caption_seq: int | None,
        caption_text: str | None,
        header_row: list[str],
        header_line: int,
        data_rows: list[list[str]],
        data_lines: list[int],
        source_citation_line: int | None,
        source_citation_ids: list[int],
        chapter_num: int | None,
    ):
        self.caption_line = caption_line
        self.caption_chapter = caption_chapter
        self.caption_seq = caption_seq
        self.caption_text = caption_text
        self.header_row = header_row
        self.header_line = header_line
        self.data_rows = data_rows
        self.data_lines = data_lines
        self.source_citation_line = source_citation_line
        self.source_citation_ids = source_citation_ids
        self.chapter_num = chapter_num


# ============================================================================
# 解析逻辑
# ============================================================================

def detect_chapters(lines: list[str]) -> list[tuple[int, int | None]]:
    """检测章节边界，返回 [(start_line_idx, chapter_num), ...]。

    chapter_num 为 None 表示无法从标题中提取章号。
    """
    chapters: list[tuple[int, int | None]] = []
    for idx, line in enumerate(lines):
        if not CHAPTER_HEADING_PATTERN.match(line):
            continue
        m = CHAPTER_NUM_FROM_HEADING.match(line)
        if m:
            num = int(m.group(1) or m.group(2) or m.group(3))
            chapters.append((idx, num))
        else:
            # 尝试从 ## 后面的数字推断
            heading_match = re.match(r"^##\s+(\d+)", line)
            if heading_match:
                chapters.append((idx, int(heading_match.group(1))))
            else:
                # 按出现顺序推断章号
                inferred = (chapters[-1][1] + 1) if chapters and chapters[-1][1] is not None else None
                chapters.append((idx, inferred))
    return chapters


def get_chapter_for_line(line_idx: int, chapters: list[tuple[int, int | None]]) -> int | None:
    """给定行号，返回其所在章的章号。"""
    current_chapter: int | None = None
    for start, num in chapters:
        if start > line_idx:
            break
        current_chapter = num
    return current_chapter


def parse_pipe_row(line: str) -> list[str]:
    """解析 pipe table 行为单元格列表。"""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def find_tables(lines: list[str], chapters: list[tuple[int, int | None]]) -> list[TableBlock]:
    """从 markdown 行中提取所有 pipe table 块。"""
    tables: list[TableBlock] = []
    n = len(lines)
    i = 0

    while i < n:
        # 寻找 pipe table 的开始（header row + separator row）
        if not PIPE_ROW_PATTERN.match(lines[i]):
            i += 1
            continue

        # 检查下一行是否为分隔行
        if i + 1 >= n or not SEPARATOR_PATTERN.match(lines[i + 1]):
            i += 1
            continue

        # 找到一个表格
        header_line = i
        header_row = parse_pipe_row(lines[i])
        i += 2  # 跳过 header 和 separator

        # 收集数据行
        data_rows: list[list[str]] = []
        data_lines: list[int] = []
        while i < n and PIPE_ROW_PATTERN.match(lines[i]) and not SEPARATOR_PATTERN.match(lines[i]):
            data_rows.append(parse_pipe_row(lines[i]))
            data_lines.append(i)
            i += 1

        # 向上查找 caption
        caption_line: int | None = None
        caption_chapter: int | None = None
        caption_seq: int | None = None
        caption_text: str | None = None

        search_start = header_line - 1
        while search_start >= 0 and lines[search_start].strip() == "":
            search_start -= 1

        if search_start >= 0:
            m = CAPTION_PATTERN.match(lines[search_start].strip())
            if m:
                caption_line = search_start
                caption_chapter = int(m.group(1))
                caption_seq = int(m.group(2))
                caption_text = m.group(3)

        # 向下查找 source_citation
        source_citation_line: int | None = None
        source_citation_ids: list[int] = []

        check_idx = i
        # 跳过空行
        while check_idx < n and lines[check_idx].strip() == "":
            check_idx += 1

        if check_idx < n:
            # 归一化括号后匹配
            normalized = lines[check_idx].strip().replace("(", "（").replace(")", "）")
            sm = SOURCE_CITATION_PATTERN.match(normalized)
            if sm:
                source_citation_line = check_idx
                ids_str = sm.group(1)
                source_citation_ids = [int(x.strip()) for x in ids_str.split(",")]

        chapter_num = get_chapter_for_line(header_line, chapters)

        tables.append(TableBlock(
            caption_line=caption_line,
            caption_chapter=caption_chapter,
            caption_seq=caption_seq,
            caption_text=caption_text,
            header_row=header_row,
            header_line=header_line,
            data_rows=data_rows,
            data_lines=data_lines,
            source_citation_line=source_citation_line,
            source_citation_ids=source_citation_ids,
            chapter_num=chapter_num,
        ))

    return tables


# ============================================================================
# 校验逻辑
# ============================================================================

def load_registry_ids(registry_path: Path) -> tuple[set[int], list[Violation]]:
    """加载 registry YAML，返回 (有效 id 集合, 加载错误)。"""
    violations: list[Violation] = []
    if not registry_path.exists():
        # registry 不存在时不报错，只是无法校验来源引用
        return set(), []

    try:
        with open(registry_path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or []
    except yaml.YAMLError as e:
        violations.append(Violation(
            "E_REGISTRY_PARSE",
            f"registry YAML 解析失败：{e}",
            str(registry_path),
        ))
        return set(), violations

    # 支持 {"records": [...]} 或纯数组
    if isinstance(data, dict) and "records" in data:
        data = data["records"] or []

    if not isinstance(data, list):
        violations.append(Violation(
            "E_REGISTRY_FORMAT",
            f"registry 应为 YAML 数组，实际为 {type(data).__name__}",
            str(registry_path),
        ))
        return set(), violations

    ids: set[int] = set()
    for record in data:
        if isinstance(record, dict) and "id" in record:
            try:
                ids.add(int(record["id"]))
            except (ValueError, TypeError):
                pass
    return ids, violations


def validate_tables(
    lines: list[str],
    tables: list[TableBlock],
    chapters: list[tuple[int, int | None]],
    registry_ids: set[int],
    registry_available: bool,
) -> list[Violation]:
    """对所有表格执行校验规则，返回违规列表。"""
    violations: list[Violation] = []

    # 规则 6：检测 HTML table
    for idx, line in enumerate(lines):
        if HTML_TABLE_PATTERN.search(line):
            violations.append(Violation(
                "E_HTML_TABLE",
                "禁止使用 HTML <table> 标签，请改用 GFM pipe table",
                f"第 {idx + 1} 行",
            ))

    # 按章分组，检查 seq_num 连续性
    chapter_seq_counters: dict[int, int] = {}

    for table in tables:
        loc = f"第 {table.header_line + 1} 行"

        # 规则 1：必须有 caption
        if table.caption_line is None:
            violations.append(Violation(
                "E_MISSING_CAPTION",
                "表格上方缺少标题行（格式：**表 x-y 标题**）",
                loc,
            ))
            continue  # 无 caption 则后续编号校验无意义

        # 规则 2：caption 格式已由正则保证，这里检查 caption_text 长度
        if table.caption_text and len(table.caption_text.strip()) < 2:
            violations.append(Violation(
                "E_CAPTION_TOO_SHORT",
                f"表标题过短（至少 2 字符）：'{table.caption_text}'",
                f"第 {table.caption_line + 1} 行",
            ))

        # 规则 3：数据行列数与表头一致
        header_col_count = len(table.header_row)
        for row, row_line in zip(table.data_rows, table.data_lines):
            if len(row) != header_col_count:
                violations.append(Violation(
                    "E_COLUMN_MISMATCH",
                    f"数据行列数 ({len(row)}) 与表头列数 ({header_col_count}) 不一致",
                    f"第 {row_line + 1} 行",
                ))

        # 规则 4：chapter_num 与所在章一致
        if table.chapter_num is not None and table.caption_chapter is not None:
            if table.caption_chapter != table.chapter_num:
                violations.append(Violation(
                    "E_CHAPTER_NUM_MISMATCH",
                    f"表标题章号 ({table.caption_chapter}) 与所在章 ({table.chapter_num}) 不一致",
                    f"第 {table.caption_line + 1} 行",
                ))

        # 规则 5：seq_num 连续性
        if table.caption_chapter is not None and table.caption_seq is not None:
            ch = table.caption_chapter
            expected_seq = chapter_seq_counters.get(ch, 0) + 1
            if table.caption_seq != expected_seq:
                violations.append(Violation(
                    "E_SEQ_NUM_DISCONTINUOUS",
                    f"表 {ch}-{table.caption_seq} 的序号不连续，"
                    f"期望 {ch}-{expected_seq}",
                    f"第 {table.caption_line + 1} 行",
                ))
            chapter_seq_counters[ch] = table.caption_seq

        # 规则 7：source_citation 格式（已由正则保证匹配）
        # 规则 8：source_citation 引用的 id 必须在 registry 中
        if table.source_citation_ids and registry_available:
            for ref_id in table.source_citation_ids:
                if ref_id not in registry_ids:
                    violations.append(Violation(
                        "E_CITATION_NOT_IN_REGISTRY",
                        f"来源标注引用 [{ref_id}] 在 registry 中不存在",
                        f"第 {table.source_citation_line + 1} 行"
                        if table.source_citation_line is not None else loc,
                    ))

    return violations


# ============================================================================
# 报告输出
# ============================================================================

def render_report(violations: list[Violation]) -> str:
    """生成校验报告。"""
    result = "FAIL" if violations else "PASS"
    lines_out: list[str] = [f"TABLE_CHECK_RESULT: {result}"]

    if violations:
        lines_out.append("")
        lines_out.append(f"共 {len(violations)} 条违规：")
        lines_out.append("")
        for idx, v in enumerate(violations, start=1):
            lines_out.append(f"  [{idx}] {v.code}")
            if v.location:
                lines_out.append(f"      位置：{v.location}")
            lines_out.append(f"      说明：{v.message}")
            lines_out.append("")
    else:
        lines_out.append("")
        lines_out.append("所有表格校验通过。")

    return "\n".join(lines_out)


# ============================================================================
# 主流程
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(
        description="校验论文草稿中的表格块格式与编号"
    )
    parser.add_argument(
        "--paper",
        type=Path,
        required=True,
        help="论文 Markdown 文件路径",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="reference_registry.yaml 路径（可选，用于校验来源标注引用）",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=None,
        help="table_schema.yaml 路径（当前仅做存在性检查，校验规则已内置）",
    )
    args = parser.parse_args()

    # 校验参数
    if not args.paper.exists():
        print(f"错误：论文文件不存在：{args.paper}", file=sys.stderr)
        return 2

    if args.schema and not args.schema.exists():
        print(f"错误：schema 文件不存在：{args.schema}", file=sys.stderr)
        return 2

    # 读取论文
    text = args.paper.read_text(encoding="utf-8")
    lines = text.splitlines()

    # 加载 registry（可选）
    registry_ids: set[int] = set()
    registry_available = False
    load_violations: list[Violation] = []

    if args.registry:
        if not args.registry.exists():
            print(f"错误：registry 文件不存在：{args.registry}", file=sys.stderr)
            return 2
        registry_ids, load_violations = load_registry_ids(args.registry)
        registry_available = True

    # 解析章节
    chapters = detect_chapters(lines)

    # 解析表格
    tables = find_tables(lines, chapters)

    # 校验
    violations = load_violations + validate_tables(
        lines, tables, chapters, registry_ids, registry_available
    )

    # 输出报告
    print(render_report(violations))
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
