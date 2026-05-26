"""Schema loader — 读取 runtime/schema/entities.yaml 并暴露校验 API。

提供给下游工具使用：
- tools/citation_check.py
- tools/migrate_registry.py
- tools/wiki_ops.py

设计原则：
- YAML 是单一真相源；本模块不做语义判断，只暴露 schema 内容
- 字段类型 / required / required_when / const / enum / pattern / default 都由 YAML 声明
- 状态机也由 YAML 声明（lifecycle.transitions）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_SCHEMA_DIR = Path(__file__).parent / "schema"
_ENTITIES_FILE = _SCHEMA_DIR / "entities.yaml"


class SchemaError(Exception):
    """Schema 本身有问题（如 YAML 加载失败、未知实体名）"""


def _load_schema() -> dict[str, Any]:
    if not _ENTITIES_FILE.exists():
        raise SchemaError(f"Schema file not found: {_ENTITIES_FILE}")
    with open(_ENTITIES_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


_SCHEMA: dict[str, Any] = _load_schema()


# ============================================================================
# 元信息查询
# ============================================================================
def list_entities() -> list[str]:
    """列出所有已定义的实体类型。"""
    return list(_SCHEMA.keys())


def get_entity(kind: str) -> dict[str, Any]:
    """返回某个实体的完整 schema。"""
    if kind not in _SCHEMA:
        raise SchemaError(
            f"Unknown entity kind: {kind!r}. Known: {list(_SCHEMA.keys())}"
        )
    return _SCHEMA[kind]


def get_fields(kind: str) -> dict[str, Any]:
    """返回实体的字段定义字典（不论是 frontmatter 还是 fields 结构）。"""
    entity = get_entity(kind)
    return entity.get("fields") or entity.get("frontmatter") or {}


def get_required_fields(kind: str) -> list[str]:
    """返回某实体的必填字段列表（不含 required_when 条件必填）。"""
    return [name for name, spec in get_fields(kind).items() if spec.get("required")]


def get_enum_values(kind: str, field: str) -> list[Any]:
    """返回某字段允许的枚举值。无枚举时返回空列表。"""
    spec = get_fields(kind).get(field, {})
    return list(spec.get("enum", []))


def get_default(kind: str, field: str) -> Any:
    """返回字段的默认值。无默认时返回 None。"""
    return get_fields(kind).get(field, {}).get("default")


def get_pattern(kind: str, field: str) -> str | None:
    """返回字段的正则模式。无模式时返回 None。"""
    return get_fields(kind).get(field, {}).get("pattern")


def get_const(kind: str, field: str) -> Any:
    """返回字段的 const 约束（固定值）。无 const 时返回 None。"""
    return get_fields(kind).get(field, {}).get("const")


def get_body_sections(kind: str) -> list[str]:
    """返回 markdown_with_frontmatter 实体的章节顺序。无 body_sections 时返回空列表。"""
    return list(get_entity(kind).get("body_sections", []))


# ============================================================================
# 状态机
# ============================================================================
def get_lifecycle(kind: str) -> dict[str, Any]:
    """返回实体的 lifecycle 配置。无 lifecycle 时返回空字典。"""
    return dict(get_entity(kind).get("lifecycle", {}))


def get_initial_status(kind: str) -> str | None:
    """返回实体的初始状态。无 lifecycle 时返回 None。"""
    return get_lifecycle(kind).get("initial")


def can_transition(kind: str, from_status: str, to_status: str) -> bool:
    """检查从 from_status 到 to_status 的状态转移是否合法。

    实体无 lifecycle 时返回 False。
    """
    transitions = get_lifecycle(kind).get("transitions") or {}
    allowed = transitions.get(from_status, [])
    return to_status in allowed


def get_allowed_transitions(kind: str, from_status: str) -> list[str]:
    """返回某状态的所有合法转移目标。无定义时返回空列表。"""
    transitions = get_lifecycle(kind).get("transitions") or {}
    return list(transitions.get(from_status, []))


# ============================================================================
# 字段校验
# ============================================================================
def is_required(kind: str, field: str, record: dict[str, Any]) -> bool:
    """判断字段在当前 record 上下文中是否必填。

    支持：
    - 无条件必填：spec.required = true
    - 条件必填：  spec.required_when = { other_field: [value1, value2, ...] }
                  当 record[other_field] 在指定值列表中时必填
    """
    spec = get_fields(kind).get(field, {})
    if spec.get("required"):
        return True
    required_when = spec.get("required_when")
    if not isinstance(required_when, dict):
        return False
    for cond_field, cond_values in required_when.items():
        actual = record.get(cond_field)
        if not isinstance(cond_values, list):
            cond_values = [cond_values]
        if actual in cond_values:
            return True
    return False


def validate_value(kind: str, field: str, value: Any) -> list[str]:
    """校验单个字段值，返回错误信息列表（空列表表示通过）。

    检查：required（基础）、const、enum、pattern、type。
    不检查 required_when（需要上下文，由 validate_record 处理）。
    """
    fields = get_fields(kind)
    if field not in fields:
        return [f"unknown field '{field}' for entity '{kind}'"]

    spec = fields[field]
    errors: list[str] = []

    # required（无条件）
    is_missing = value is None or (isinstance(value, str) and not value.strip())
    if spec.get("required") and is_missing:
        errors.append(f"字段 '{field}' 是必填项")
        return errors

    if is_missing:
        return errors

    # const 固定值
    if "const" in spec and value != spec["const"]:
        errors.append(
            f"字段 '{field}' 应为固定值 {spec['const']!r}，实际为 {value!r}"
        )

    # enum
    enum_values = spec.get("enum")
    if enum_values and value not in enum_values:
        errors.append(
            f"字段 '{field}' 的值 {value!r} 不在允许范围内：{enum_values}"
        )

    # pattern
    pattern = spec.get("pattern")
    if pattern and isinstance(value, str) and not re.match(pattern, value):
        errors.append(f"字段 '{field}' 的值 {value!r} 不符合格式 {pattern!r}")

    # type（基本类型，宽松校验，注意 bool 是 int 的子类）
    type_name = spec.get("type")
    if type_name == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        errors.append(f"字段 '{field}' 应为整数，实际为 {type(value).__name__}")
    elif type_name == "string" and not isinstance(value, str):
        errors.append(f"字段 '{field}' 应为字符串，实际为 {type(value).__name__}")
    elif type_name == "list_str":
        if not isinstance(value, list):
            errors.append(f"字段 '{field}' 应为列表，实际为 {type(value).__name__}")
        elif not all(isinstance(x, str) for x in value):
            errors.append(f"字段 '{field}' 的列表元素必须全部为字符串")

    return errors


def validate_record(kind: str, record: dict[str, Any]) -> list[str]:
    """校验一条完整记录，返回错误信息列表。

    检查：
    - 必填字段缺失（含 required_when 条件必填）
    - 已有字段的合法性
    - 未知字段
    """
    errors: list[str] = []
    fields = get_fields(kind)

    # 1. 必填字段（含条件必填）缺失检测
    for name, spec in fields.items():
        if name in record:
            continue
        if is_required(kind, name, record):
            # 区分无条件必填和条件必填的提示
            if spec.get("required"):
                errors.append(f"缺少必填字段 '{name}'")
            else:
                # 找出触发条件，给更明确的提示
                rw = spec.get("required_when") or {}
                cond_desc = ", ".join(
                    f"{k}={record.get(k)!r}" for k in rw
                )
                errors.append(
                    f"缺少条件必填字段 '{name}'（触发条件：{cond_desc}）"
                )

    # 2. 已有字段的合法性
    for name, value in record.items():
        if name not in fields:
            errors.append(f"未知字段 '{name}'")
            continue
        errors.extend(validate_value(kind, name, value))

    return errors

