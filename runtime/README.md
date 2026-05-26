# runtime/ — 实体 Schema 与加载器

本目录是 P0 第一批引入的 **schema 框架层**，负责把"实体的字段规则"从 Skill prompt 里搬出来，交给 YAML 表达 + Python 执行。

## 目录结构

```
runtime/
├── schema/
│   └── entities.yaml      # 实体字段定义（P0 第一批仅含 reference 实体）
├── loader.py              # Python 读取 YAML 的 API，下游工具复用
└── README.md              # 本文件
```

## 设计原则

- **YAML 是单一真相源**：所有字段、类型、required、enum、pattern、default 都在 `entities.yaml` 中声明。
- **Python 只执行规则，不重新表达规则**：`loader.py` 加载 YAML 并暴露校验 API，不内置任何字段规则。
- **下游工具按需调用**：`tools/citation_check.py`、`tools/migrate_registry.py` 通过 `loader.py` 获取 schema，不直接读 YAML。
- **改字段只改 YAML**：新增字段 / 调整 enum / 修改 pattern，都只改 `entities.yaml`，所有下游工具自动跟随。

## 当前覆盖范围

| 实体 | 状态 | 路径 |
|---|---|---|
| `reference` | ✅ P0 第一批已实现 | `sources/reference_registry.yaml`（YAML 数组） |
| `hypothesis` | ⏳ 第二批 backlog | `drafts/hypothesis_*.md`（待规划） |
| `experiment` | ⏳ 第二批 backlog | `artifacts/experiment_*.md`（待规划） |

详见 `docs/P0_implementation_plan.md`。

## loader.py 主要 API

```python
from runtime.loader import (
    list_entities,        # 列出所有实体类型
    get_entity,           # 获取实体完整 schema
    get_fields,           # 获取实体的字段字典
    get_required_fields,  # 获取必填字段列表
    get_enum_values,      # 获取字段的枚举值
    get_default,          # 获取字段默认值
    get_pattern,          # 获取字段正则模式
    validate_value,       # 校验单字段值
    validate_record,      # 校验一条完整记录
)
```

## 改 schema 的标准流程

1. 修改 `runtime/schema/entities.yaml`
2. 运行 `python tests/test_schema_loader.py` 确保不破坏既有规则
3. 如果新增了字段或枚举值，更新依赖此 schema 的下游工具的测试 fixtures
4. **不需要改 Skill prompt**——Skill 的引用规范段落只说"调 tools/citation_check.py 校验"，不复制字段规则

## 不属于本目录的事

- ❌ 不在 `runtime/` 写 Skill prompt（Skill 仍在 `skills/<name>/SKILL.md`）
- ❌ 不在 `runtime/` 写 prose 流程（prose 仍在 `workflows/`）
- ❌ 不在 `runtime/` 写格式后处理脚本（仍在 `scripts/`）
- ❌ 不读写项目级产物（由 `tools/` 工具完成）

`runtime/` 只做一件事：**定义并加载实体的字段规则**。
