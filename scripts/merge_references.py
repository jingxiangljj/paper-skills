#!/usr/bin/env python3
"""
merge_references.py - 合并各章节参考文献 YAML 为统一 reference_registry.yaml

用法:
  python scripts/merge_references.py \
    --input artifacts/writing/chapter_*_references.yaml \
    --outline drafts/outline.json \
    --output sources/reference_registry.yaml \
    --dedupe-by doi,title \
    --start-id 1

退出码: 0=成功, 1=参数错误, 3=前置检查失败（缺少章节文件）

stdout 机器可读状态行（prose workflow 以此为主判断依据，退出码仅作辅助参考）:
  MERGE_RESULT: OK total=N        — 合并成功，N 为去重后总条目数
  MERGE_RESULT: BLOCKED ...       — 合并被阻断（文件缺失/参数错误），prose 必须停止进入 phase 1c
  MERGE_WARNING: FORMAT_MISMATCH  — 某章节 references.yaml 使用了非标准 dict wrapper 格式（已兼容处理但建议修正）
"""
import argparse
import glob
import os
import io
import json
import re
import sys
from pathlib import Path

# 强制 stdout 为 UTF-8，防止 Windows GBK 环境下输出乱码
if hasattr(sys.stdout, 'buffer') and isinstance(sys.stdout, io.TextIOWrapper) and sys.stdout.encoding.lower().replace('-', '') != 'utf8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

try:
    import yaml
except ImportError:
    print("ERROR: pyyaml is required. Install with: pip install pyyaml>=6.0", file=sys.stderr)
    sys.exit(1)


# verified_status 优先级（越高越优先保留）
VERIFIED_PRIORITY = {
    "已核验原文": 3,
    "搜索摘要线索": 2,
    "待核验": 1,
}


def normalize_title(title: str) -> str:
    """去除大小写和标点差异，用于标题去重比较"""
    if not title:
        return ""
    t = title.lower()
    t = re.sub(r'[^\w\s]', '', t)  # 去标点
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def get_verified_priority(record: dict) -> int:
    """获取 verified_status 的优先级数值"""
    status = record.get("verified_status", "待核验")
    return VERIFIED_PRIORITY.get(status, 0)


def pick_better_record(existing: dict, new: dict) -> dict:
    """两条重复记录中保留 verified_status 更高的那条"""
    if get_verified_priority(new) > get_verified_priority(existing):
        return new
    return existing


def completeness_check(outline_path: Path, input_dir: Path, input_pattern: str) -> list:
    """
    前置完整性检查：根据 outline.json 中 phase=1 的章节，
    按 research_mode 判断哪些 chapter 文件必须存在。
    返回缺失文件列表（空列表表示通过）。
    """
    if not outline_path.exists():
        print(f"WARNING: outline file not found: {outline_path}", file=sys.stderr)
        print("  Skipping completeness check, proceeding with available files.", file=sys.stderr)
        return []

    with open(outline_path, 'r', encoding='utf-8') as f:
        outline = json.load(f)

    # outline 可能是 dict 或 list；chapters 可能在顶层或 .chapters 键下
    chapters = []
    if isinstance(outline, list):
        chapters = outline
    elif isinstance(outline, dict):
        chapters = outline.get("chapters", outline.get("sections", []))

    missing = []
    for ch in chapters:
        phase = ch.get("phase")
        if phase != 1:
            continue

        research_mode = ch.get("research_mode", "tool_assisted")
        ch_id = ch.get("id", ch.get("chapter_id", ""))

        if research_mode == "no_search_summary":
            # 不应有参考文献文件，跳过
            continue

        if research_mode == "tool_assisted":
            # 必须存在且非空
            expected_name = f"chapter_{ch_id}_references.yaml"
            expected_path = input_dir / expected_name
            if not expected_path.exists():
                missing.append(str(expected_path))
            elif expected_path.stat().st_size == 0:
                missing.append(f"{expected_path} (empty)")

        # user_data_only: 可选，不报缺失

    return missing


def deduplicate(records: list, dedupe_fields: list) -> list:
    """
    对记录列表去重。
    先按 doi 去重（如果 dedupe_fields 包含 doi），再按 title 去重。
    重复时保留 verified_status 更高的记录。
    """
    result = {}  # key -> record

    for rec in records:
        merged = False

        # doi 去重
        if "doi" in dedupe_fields:
            doi = (rec.get("doi") or "").strip().lower()
            if doi:
                key = f"doi:{doi}"
                if key in result:
                    result[key] = pick_better_record(result[key], rec)
                    merged = True
                else:
                    result[key] = rec
                    merged = True

        # title 去重
        if not merged and "title" in dedupe_fields:
            norm = normalize_title(rec.get("title", ""))
            if norm:
                key = f"title:{norm}"
                if key in result:
                    result[key] = pick_better_record(result[key], rec)
                    merged = True
                else:
                    result[key] = rec
                    merged = True

        # 如果 doi 已匹配，还需检查 title 是否也有重复条目需要合并
        if merged and "doi" in dedupe_fields and "title" in dedupe_fields:
            doi = (rec.get("doi") or "").strip().lower()
            norm = normalize_title(rec.get("title", ""))
            if doi and norm:
                doi_key = f"doi:{doi}"
                title_key = f"title:{norm}"
                # 如果 title_key 已存在且指向不同记录，合并
                if title_key in result and result.get(title_key) is not result.get(doi_key):
                    better = pick_better_record(result[doi_key], result[title_key])
                    result[doi_key] = better
                    result[title_key] = better

        if not merged:
            # 无 dedupe 字段可用，直接保留（用 id(rec) 做唯一 key）
            result[f"_nk:{id(rec)}"] = rec

    # 去除重复引用（同一对象可能在多个 key 下）
    seen_ids = set()
    unique = []
    for rec in result.values():
        obj_id = id(rec)
        if obj_id not in seen_ids:
            seen_ids.add(obj_id)
            unique.append(rec)

    return unique


def read_yaml_file(path: Path) -> list:
    """读取单个 YAML 文件，返回记录列表。
    若检测到非标准 dict wrapper 格式，输出机器可读告警行。
    """
    with open(path, 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    if data is None:
        return []
    if isinstance(data, list):
        return data
    # 如果是 dict，尝试取 references 键（非标准格式，输出告警）
    if isinstance(data, dict) and "references" in data:
        print(f"MERGE_WARNING: FORMAT_MISMATCH {path.name} (dict wrapper 'references:' detected, expected plain list)")
        return data["references"]
    return []


def assign_ids(records: list, start_id: int) -> list:
    """为去重后的记录分配连续 id"""
    for i, rec in enumerate(records):
        rec["id"] = start_id + i
    return records


def write_output(records: list, output_path: Path):
    """写入最终 YAML 文件（修复 Bug 6：改用 yaml.safe_dump 避免双引号转义问题）"""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 固定字段顺序：id 在前，其余按优先级排列
    FIELD_ORDER = [
        "id", "title", "authors", "year",
        "source_type", "verified_status",
        "url", "doi", "venue", "cited_in",
    ]

    # entities.yaml 中定义为 string 的字段（修复 Bug 10：必须强制 str() 防止
    # writer 写入 int/float 时透传到 YAML，被反解析为非 string 类型，
    # 触发 citation_check 的 E_REGISTRY_FIELD 校验失败）
    STRING_FIELDS = {
        "title", "authors", "year",
        "source_type", "verified_status",
        "url", "doi", "venue",
    }

    # source_type 英文→中文映射表（兼容 chapter-search sub-agent 输出英文值的情形）
    SOURCE_TYPE_MAP = {
        "journal":          "论文",
        "journal article":  "论文",
        "conference":       "论文",
        "conference paper": "论文",
        "paper":            "论文",
        "article":          "论文",
        "report":           "报告",
        "technical report": "报告",
        "official":         "官方文件",
        "webpage":          "网页",
        "website":          "网页",
        "web":              "网页",
        "book":             "书籍",
        "thesis":           "学位论文",
        "dissertation":     "学位论文",
        "phd thesis":       "学位论文",
        "master thesis":    "学位论文",
        "patent":           "其他",
        "standard":         "其他",
        "preprint":         "论文",
        "other":            "其他",
    }

    def _ordered(rec: dict) -> dict:
        """按固定字段顺序重建 dict，对 schema 定义为 string 的字段强制 str() 归一化。"""
        ordered = {}
        for key in FIELD_ORDER:
            if key in rec:
                val = rec[key]
                # 修复 Bug 10：年份等字段在 chapter_n_references.yaml 里
                # 常被写成无引号 int（例如 `year: 2024`），yaml.safe_dump 会保留
                # int 类型，但下游 entities.yaml 要求 string + ^[0-9]{4}$ pattern。
                # 在这里显式 str()，恢复旧 f-string 实现的隐式类型转换。
                if key in STRING_FIELDS and val is not None and not isinstance(val, str):
                    val = str(val)
                # 修复 E2E-02：source_type 英文值归一化为 schema 枚举中文值
                if key == "source_type" and isinstance(val, str):
                    val = SOURCE_TYPE_MAP.get(val.lower().strip(), val)
                ordered[key] = val
        # 保留未在 FIELD_ORDER 中的额外字段（不做类型归一，避免破坏已知不在 schema 内的扩展字段）
        for key in rec:
            if key not in ordered:
                ordered[key] = rec[key]
        return ordered

    with open(output_path, 'w', encoding='utf-8') as f:
        for i, rec in enumerate(records):
            if i > 0:
                f.write("\n")
            # 用 yaml.safe_dump 逐条输出，自动处理引号/转义
            yaml.safe_dump(
                [_ordered(rec)], f,
                allow_unicode=True,
                sort_keys=False,
                default_flow_style=False,
            )


def resolve_input_files(input_pattern: str) -> list:
    """
    解析 --input 参数。支持 glob 模式（Python 侧展开，兼容 Windows）。
    支持 `~` 用户目录展开（修复 Bug 1：原本 `~/.../*` 直接传给 glob.glob 时不会展开）。
    返回 Path 列表。
    """
    # 1. 先展开 ~（os.path.expanduser 对含通配符的路径同样安全）
    expanded_pattern = os.path.expanduser(input_pattern)
    # 2. 尝试 glob 展开
    files = glob.glob(expanded_pattern)
    if not files:
        # 可能是已展开的单个文件
        p = Path(expanded_pattern)
        if p.exists():
            return [p]
        return []
    return [Path(f) for f in sorted(files)]


def main():
    parser = argparse.ArgumentParser(
        description="合并各章节参考文献 YAML 为统一 reference_registry.yaml"
    )
    parser.add_argument(
        "--input", required=True,
        help="输入文件 glob 模式，如 artifacts/writing/chapter_*_references.yaml"
    )
    parser.add_argument(
        "--extra-input", default=None,
        help=(
            "额外输入文件路径（单个文件，非 glob），其条目会与 --input 匹配到的章节文件"
            "一起进入合并/去重流程，最终由 --start-id 起重新分配全局 id。"
            "适用于 proposal_reference_candidates.yaml 等单文件场景。"
            "若文件不存在则报错退出（exit=1），不静默跳过。"
        )
    )
    parser.add_argument(
        "--outline", required=False, default=None,
        help="outline.json 路径，用于前置完整性检查"
    )
    parser.add_argument(
        "--output", required=True,
        help="输出文件路径，如 sources/reference_registry.yaml"
    )
    parser.add_argument(
        "--dedupe-by", default="doi,title",
        help="去重字段，逗号分隔（默认: doi,title）"
    )
    parser.add_argument(
        "--start-id", type=int, default=1,
        help="起始编号（默认: 1）"
    )

    args = parser.parse_args()

    # 解析去重字段
    dedupe_fields = [f.strip() for f in args.dedupe_by.split(",") if f.strip()]

    # 解析输入文件
    input_files = resolve_input_files(args.input)
    # input_dir 必须 expanduser，否则 completeness_check 拼接的 expected_path 含 `~` 字面量永远 .exists()=False
    input_dir = Path(os.path.expanduser(args.input)).parent

    # 前置完整性检查
    if args.outline:
        outline_path = Path(os.path.expanduser(str(args.outline)))
        missing = completeness_check(outline_path, input_dir, args.input)
        if missing:
            print("ERROR: 前置完整性检查失败，以下必需文件缺失:")
            for m in missing:
                print(f"  - {m}")
            print(f"MERGE_RESULT: BLOCKED missing_files={len(missing)}")
            sys.exit(3)

    if not input_files:
        print(f"ERROR: 未找到匹配文件: {args.input}")
        print("MERGE_RESULT: BLOCKED missing_files=all")
        sys.exit(3)

    # --extra-input：附加单个文件（如 proposal_reference_candidates.yaml）
    # 不是 glob，且必须存在，否则按 spec exit=1（防 Bug #3：静默跳过会导致下游引用缺失却无告警）
    extra_path = None
    if args.extra_input:
        extra_path = Path(os.path.expanduser(args.extra_input))
        if not extra_path.exists():
            print(f"ERROR: --extra-input 指定的文件不存在: {extra_path}", file=sys.stderr)
            print("MERGE_RESULT: BLOCKED extra_input_missing")  # stdout 供 prose 检测
            sys.exit(1)
        input_files.append(extra_path)

    # 读取所有文件
    all_records = []
    for fpath in input_files:
        records = read_yaml_file(fpath)
        all_records.extend(records)
        print(f"  读取: {fpath} ({len(records)} 条)")

    total_before = len(all_records)
    print(f"\n共读取 {len(input_files)} 个文件, {total_before} 条记录")

    # 去重
    unique_records = deduplicate(all_records, dedupe_fields)
    total_after = len(unique_records)
    print(f"去重后: {total_after} 条 (去除 {total_before - total_after} 条重复)")

    # 分配 id
    assign_ids(unique_records, args.start_id)

    # 写入输出
    output_path = Path(os.path.expanduser(args.output))
    write_output(unique_records, output_path)
    print(f"\n已写入: {output_path}")
    print(f"编号范围: {args.start_id} - {args.start_id + total_after - 1}")
    print(f"MERGE_RESULT: OK total={total_after}")


if __name__ == "__main__":
    main()
