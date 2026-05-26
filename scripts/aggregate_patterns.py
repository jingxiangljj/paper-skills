#!/usr/bin/env python3
"""aggregate_patterns.py — 跨项目模式聚合脚本。

用途：
    从多个项目的 review_opinion_atom 中归纳系统性弱点/优势模式，
    生成 effective_strategies 和 prevention_checklist。

输出协议：
    stdout 第一行固定输出
        AGGREGATE_RESULT: OK | INVALID | ERROR

Exit code：
    0 = OK / INVALID
    1 = ERROR

用法：
    python scripts/aggregate_patterns.py --mode=incremental
    python scripts/aggregate_patterns.py --mode=full-rebuild
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

# UTF-8 兜底
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

# 路径设置
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 导入 extract_ops 的纯函数
from tools.extract_ops import (  # noqa: E402
    KB_ATOMS,
    KB_PATTERNS,
    load_all_atoms,
    load_all_patterns,
    check_aggregation_threshold,
    _read_yaml,
    _write_yaml,
)

# ============================================================================
# 输出协议
# ============================================================================

def _emit(result: str, lines: list[str] | None = None) -> int:
    """统一输出 + 返回 exit code"""
    print(f"AGGREGATE_RESULT: {result}")
    if lines:
        print("")
        for line in lines:
            print(line)
    return 1 if result == "ERROR" else 0


def _emit_json(result: str, payload: dict[str, Any]) -> int:
    """JSON 输出版本"""
    print(f"AGGREGATE_RESULT: {result}")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 1 if result == "ERROR" else 0


# ============================================================================
# 聚合逻辑
# ============================================================================

def _next_pattern_id(used_ids: set[str]) -> str:
    """生成下一个未使用的 pattern_id（避免单次运行内冲突）。

    used_ids: 本次运行已分配的 pattern_id 集合
    """
    existing_patterns = load_all_patterns()
    max_id = 0
    for p in existing_patterns:
        pid = p.get("pattern_id", "")
        if pid.startswith("pat_"):
            try:
                num = int(pid.split("_")[1])
                max_id = max(max_id, num)
            except (IndexError, ValueError):
                pass
    # 也考虑本次运行已分配的 ID
    for pid in used_ids:
        if pid.startswith("pat_"):
            try:
                num = int(pid.split("_")[1])
                max_id = max(max_id, num)
            except (IndexError, ValueError):
                pass
    return f"pat_{max_id + 1:03d}"


def aggregate_dimension(
    dimension: str,
    atoms: list[dict[str, Any]],
    mode: str,
    allocated_ids: set[str],
) -> dict[str, Any] | None:
    """对一个维度执行聚合，返回 pattern 数据或 None（未达阈值）。

    mode: "incremental" | "full-rebuild"
    allocated_ids: 本次运行已分配的 pattern_id（避免冲突）
    """
    result = check_aggregation_threshold(atoms, dimension)
    if not result:
        return None

    # 达到阈值，生成 pattern
    atom_ids = result["atom_ids"]
    qualified_atoms = [a for a in atoms if a.get("comment_id") in atom_ids]

    # 生成 pattern_id（考虑磁盘 + 本次运行内已分配）
    new_id = _next_pattern_id(allocated_ids)
    allocated_ids.add(new_id)

    # 收集元数据
    disciplines = list({a.get("discipline") for a in qualified_atoms if a.get("discipline")})
    dimensions = list({a.get("dimension_general") for a in qualified_atoms if a.get("dimension_general")})
    venues = list({a.get("source") for a in qualified_atoms if a.get("source")})

    pattern = {
        "pattern_id": new_id,
        "pattern_type": "weakness",
        "description": f"[待 LLM 归纳] {dimension} 维度的系统性问题",
        "frequency": len(qualified_atoms),
        "disciplines": disciplines,
        "dimensions": dimensions,
        "venues": venues,
        "effective_strategies": [],
        "prevention_checklist": [],
        "source_comments": atom_ids,
        "created_at": date.today().isoformat(),
        "last_aggregated_at": date.today().isoformat(),
        "aggregation_count": 1,
    }

    return pattern


def cmd_aggregate(args: argparse.Namespace) -> int:
    """aggregate --mode=incremental|full-rebuild"""
    mode = args.mode

    # full-rebuild：先清空所有 pattern + 重置所有 atom 的 aggregated_into
    if mode == "full-rebuild":
        cleared_patterns = 0
        if KB_PATTERNS.exists():
            for p in KB_PATTERNS.glob("*.yaml"):
                p.unlink()
                cleared_patterns += 1
        # 重置所有 atom 的 aggregated_into
        reset_atoms = 0
        if KB_ATOMS.exists():
            for p in sorted(KB_ATOMS.glob("*.yaml")):
                atom = _read_yaml(p)
                if atom.get("aggregated_into"):
                    atom["aggregated_into"] = []
                    _write_yaml(p, atom)
                    reset_atoms += 1
        print(f"# full-rebuild 预处理：清空 {cleared_patterns} 个 pattern + 重置 {reset_atoms} 个 atom", file=sys.stderr)

    atoms = load_all_atoms()
    if not atoms:
        return _emit("OK", ["# 无 atom 数据"])

    dimensions = {a.get("dimension_general") for a in atoms if a.get("dimension_general")}
    new_patterns: list[dict[str, Any]] = []
    allocated_ids: set[str] = set()

    for dim in sorted(dimensions):
        pattern = aggregate_dimension(dim, atoms, mode, allocated_ids)
        if pattern:
            new_patterns.append(pattern)

    if not new_patterns:
        return _emit("OK", ["# 无维度达到聚合阈值"])

    # 写入 pattern 文件
    KB_PATTERNS.mkdir(parents=True, exist_ok=True)
    for p in new_patterns:
        pattern_id = p["pattern_id"]
        _write_yaml(KB_PATTERNS / f"{pattern_id}.yaml", p)

    # 更新 atom 的 aggregated_into 字段
    for p in new_patterns:
        pattern_id = p["pattern_id"]
        for cid in p["source_comments"]:
            atom_path = KB_ATOMS / f"{cid}.yaml"
            if atom_path.exists():
                atom = _read_yaml(atom_path)
                aggregated = atom.get("aggregated_into", [])
                if pattern_id not in aggregated:
                    aggregated.append(pattern_id)
                atom["aggregated_into"] = aggregated
                _write_yaml(atom_path, atom)

    summary = {
        "mode": mode,
        "new_patterns": len(new_patterns),
        "pattern_ids": [p["pattern_id"] for p in new_patterns],
        "next_step": "由 prose 中 session 调用 LLM 填充 effective_strategies 和 prevention_checklist",
    }
    return _emit_json("OK", summary)


# ============================================================================
# CLI 入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(description="跨项目模式聚合")
    parser.add_argument("--mode", required=True, choices=["incremental", "full-rebuild"],
                        help="聚合模式")

    args = parser.parse_args()

    try:
        return cmd_aggregate(args)
    except Exception as e:  # noqa: BLE001
        return _emit("ERROR", [f"未捕获异常：{type(e).__name__}: {e}"])


if __name__ == "__main__":
    sys.exit(main())
