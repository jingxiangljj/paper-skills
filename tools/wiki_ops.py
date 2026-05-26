"""wiki_ops.py — hypothesis / experiment 页面创建、校验与状态转移。

支持的实体（来源：runtime/schema/entities.yaml）：
- hypothesis (drafts/hypothesis_*.md)
- experiment (artifacts/experiment_*.md)

子命令：
    create-page  按 schema 生成新页面（frontmatter + body 章节骨架）
    validate-page  校验已有页面的 frontmatter 是否合规
    transition   修改 status 字段（受状态机约束）
                 experiment.status → completed 时，根据 outcome 自动级联更新关联 hypothesis

统一约定：
- 项目根：~/.research-assistant/projects/{project_id}/，可用 --project-root 覆盖
- 输出协议：stdout 第一行固定为
        WIKI_OPS_RESULT: OK | INVALID | ERROR
  下游 prose / Skill 用前缀匹配判断分支
- exit code：OK / INVALID 都返回 0，ERROR 返回 1（INVALID 是预期的业务错，ERROR 是工具异常）

用法示例：
    python tools/wiki_ops.py create-page hypothesis \
        --project proj_001 \
        --field hypothesis_id=hypothesis_001 \
        --field research_question="社交媒体使用时长是否影响抑郁水平？" \
        --field linked_project=proj_001

    python tools/wiki_ops.py validate-page \
        --kind hypothesis \
        --path ~/.research-assistant/projects/proj_001/drafts/hypothesis_001.md

    python tools/wiki_ops.py transition \
        --kind experiment \
        --path .../experiment_001.md \
        --to completed \
        --field outcome=支持假设 \
        --field key_result="r=0.42, p<0.001"
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date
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

# experiment.outcome → hypothesis.status 级联映射
# 见 entities.yaml 末尾"级联规则"注释
OUTCOME_TO_HYPOTHESIS_STATUS = {
    "支持假设": "支持",
    "部分支持": "部分支持",
    "不支持假设": "不支持",
    # 无法判断：不变
}


# ============================================================================
# 通用工具
# ============================================================================
def _emit(result: str, lines: list[str] | None = None) -> int:
    """统一输出 + 返回 exit code。

    result: "OK" | "INVALID" | "ERROR"
    """
    print(f"WIKI_OPS_RESULT: {result}")
    if lines:
        print("")
        for line in lines:
            print(line)
    return 1 if result == "ERROR" else 0


def _parse_field_args(items: list[str] | None) -> dict[str, Any]:
    """解析 --field key=value，支持 list_str 用 JSON 数组语法 [\"a\",\"b\"]。"""
    import json
    result: dict[str, Any] = {}
    for raw in items or []:
        if "=" not in raw:
            raise ValueError(f"无效字段格式 {raw!r}，应为 key=value")
        k, _, v = raw.partition("=")
        k = k.strip()
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            try:
                v = json.loads(v)
            except json.JSONDecodeError:
                pass
        elif v.lstrip("-").isdigit():
            v = int(v)
        result[k] = v
    return result


def _coerce_field_value(kind: str, name: str, value: Any) -> Any:
    """根据 schema 的字段类型做必要的转换（str→int 等）。"""
    spec = loader.get_fields(kind).get(name, {})
    type_name = spec.get("type")
    if type_name == "integer" and isinstance(value, str) and value.lstrip("-").isdigit():
        return int(value)
    if type_name == "list_str" and isinstance(value, str):
        # 容忍逗号/顿号分隔
        return [p.strip() for p in re.split(r"[,，、]", value) if p.strip()]
    return value


def _project_root(project: str | None, project_root: Path | None) -> Path:
    if project_root:
        return Path(project_root)
    if project:
        return DEFAULT_PROJECTS_ROOT / project
    raise ValueError("必须指定 --project 或 --project-root 之一")


# ============================================================================
# Frontmatter 读写
# ============================================================================
@dataclass
class Page:
    frontmatter: dict[str, Any]
    body: str
    raw: str


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


def read_page(path: Path) -> Page:
    """读 markdown 页面，分离 frontmatter 与 body。

    没有 frontmatter 时返回 frontmatter={}, body=完整内容。
    """
    if not path.exists():
        raise FileNotFoundError(path)
    text = path.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return Page(frontmatter={}, body=text, raw=text)
    fm_text = match.group(1)
    body = text[match.end():]
    fm = yaml.safe_load(fm_text) or {}
    if not isinstance(fm, dict):
        raise ValueError(f"frontmatter 不是字典：{path}")
    return Page(frontmatter=fm, body=body, raw=text)


def write_page(path: Path, frontmatter: dict[str, Any], body: str) -> None:
    """写 markdown 页面。frontmatter 在顶部，body 紧跟其后。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fm_text = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    body_text = body.lstrip("\n") if body else ""
    content = f"---\n{fm_text}\n---\n\n{body_text}"
    if not content.endswith("\n"):
        content += "\n"
    path.write_text(content, encoding="utf-8")


def _build_body_skeleton(kind: str) -> str:
    """根据 schema 的 body_sections 构造空白章节骨架。"""
    sections = loader.get_body_sections(kind)
    if not sections:
        return ""
    pieces: list[str] = [f"# {kind.title()}\n"]
    for s in sections:
        pieces.append(f"## {s}\n")
    return "\n".join(pieces)


# ============================================================================
# create-page
# ============================================================================
def _resolve_target_path(kind: str, project_root: Path, fm: dict[str, Any]) -> Path:
    """根据 schema 的 location + file_pattern 推导目标文件名。"""
    entity = loader.get_entity(kind)
    location = entity.get("location", "")
    # location 形如 "projects/{project_id}/drafts/"
    # 我们已经知道 project_root，直接用 location 的相对部分
    rel_dir = location.split("/", 2)[-1] if "/" in location else location
    rel_dir = rel_dir.rstrip("/")
    file_pattern = entity.get("file_pattern", f"{kind}_*.md")
    # 用对应 id 字段填充 *
    id_field = f"{kind}_id"
    eid = fm.get(id_field)
    if not eid:
        raise ValueError(f"缺少 {id_field} 字段，无法推导文件名")
    filename = file_pattern.replace("*", eid.removeprefix(f"{kind}_"))
    # file_pattern 里的 * 应当被替换成 id 的数字部分
    # 但通用的处理：把 hypothesis_001.md 这种形式直接拼出来
    filename = f"{eid}.md"
    return project_root / rel_dir / filename


def cmd_create(args: argparse.Namespace) -> int:
    kind = args.kind
    if kind not in loader.list_entities():
        return _emit("ERROR", [f"未知实体类型：{kind!r}"])

    try:
        project_root = _project_root(args.project, args.project_root)
        fields = _parse_field_args(args.field)
    except ValueError as e:
        return _emit("ERROR", [str(e)])

    # 1) 用 schema 默认值 + const 补齐
    fm: dict[str, Any] = {}
    for name, spec in loader.get_fields(kind).items():
        if "const" in spec:
            fm[name] = spec["const"]
        elif "default" in spec:
            fm[name] = spec["default"]

    # 2) 用户提供的字段覆盖
    for k, v in fields.items():
        fm[k] = _coerce_field_value(kind, k, v)

    # 3) 自动补 created_at（如果 schema 有这个字段且用户没填）
    if "created_at" in loader.get_fields(kind) and "created_at" not in fm:
        fm["created_at"] = str(date.today())

    # 4) 自动补 linked_project 给 hypothesis（如果是用 --project 启动的）
    if kind == "hypothesis" and "linked_project" in loader.get_fields(kind):
        if "linked_project" not in fm and args.project:
            fm["linked_project"] = args.project

    # 5) 校验
    errors = loader.validate_record(kind, fm)
    if errors:
        return _emit(
            "INVALID",
            ["# 创建失败：字段校验未通过"] + [f"- {e}" for e in errors],
        )

    # 6) 写文件
    try:
        target = _resolve_target_path(kind, project_root, fm)
    except ValueError as e:
        return _emit("ERROR", [str(e)])
    if target.exists() and not args.overwrite:
        return _emit(
            "INVALID",
            [f"# 文件已存在：{target}", "# 如需覆盖请加 --overwrite"],
        )

    body = _build_body_skeleton(kind)
    write_page(target, fm, body)

    return _emit(
        "OK",
        [f"# 已创建：{target}", f"# 字段数：{len(fm)}"],
    )


# ============================================================================
# validate-page
# ============================================================================
def cmd_validate(args: argparse.Namespace) -> int:
    kind = args.kind
    path = Path(args.path).expanduser()
    if not path.exists():
        return _emit("ERROR", [f"文件不存在：{path}"])

    try:
        page = read_page(path)
    except (yaml.YAMLError, ValueError) as e:
        return _emit("ERROR", [f"页面解析失败：{e}"])

    errors = loader.validate_record(kind, page.frontmatter)
    if errors:
        return _emit(
            "INVALID",
            [f"# {path.name} 校验未通过"] + [f"- {e}" for e in errors],
        )
    return _emit(
        "OK",
        [f"# {path.name} 校验通过", f"# 字段数：{len(page.frontmatter)}"],
    )


# ============================================================================
# transition（含级联）
# ============================================================================
def _cascade_hypothesis(
    project_root: Path,
    hypothesis_id: str,
    new_status: str,
) -> tuple[bool, list[str]]:
    """同步更新关联 hypothesis 的 status。

    返回 (成功, 信息列表)。如果 hypothesis 文件不存在或转移非法，仍返回 False+理由，
    不抛异常——级联失败应当让用户看到，但不该让主操作失败。
    """
    msg: list[str] = []
    rel_dir = "drafts"
    target = project_root / rel_dir / f"{hypothesis_id}.md"
    if not target.exists():
        msg.append(f"# 级联跳过：未找到关联 hypothesis 文件 {target}")
        return False, msg

    try:
        page = read_page(target)
    except Exception as e:
        msg.append(f"# 级联失败：读取 hypothesis 失败：{e}")
        return False, msg

    current = page.frontmatter.get("status")
    if not loader.can_transition("hypothesis", current, new_status):
        msg.append(
            f"# 级联跳过：hypothesis 当前状态 {current!r} → {new_status!r} 不合法（"
            f"允许：{loader.get_allowed_transitions('hypothesis', current)}）"
        )
        return False, msg

    page.frontmatter["status"] = new_status
    page.frontmatter["updated_at"] = str(date.today())
    write_page(target, page.frontmatter, page.body)
    msg.append(f"# 已级联更新 hypothesis：{hypothesis_id}.status: {current} → {new_status}")

    # 处理风险 2-R6：如果新状态触发了 hypothesis 的条件必填（failure_reason），
    # 级联本身无法凭空填写原因，必须显式警告让用户补齐。
    post_cascade_errors = loader.validate_record("hypothesis", page.frontmatter)
    missing_conditional = [
        e for e in post_cascade_errors if "条件必填字段" in e or "failure_reason" in e
    ]
    if missing_conditional:
        msg.append(
            "# ⚠️ 级联后 hypothesis 缺 failure_reason（或其他条件必填字段），"
            "请立即补字段，否则下次 validate 会 INVALID。"
            "用同一状态做 --to 可仅补字段而不改状态："
        )
        msg.append(
            f"#   python tools/wiki_ops.py transition --kind=hypothesis "
            f"--path={target} --to={new_status} --field failure_reason='<原因>'"
        )
        for e in missing_conditional:
            msg.append(f"#   - {e}")
    return True, msg


def cmd_transition(args: argparse.Namespace) -> int:
    kind = args.kind
    path = Path(args.path).expanduser()
    new_status = args.to

    if not path.exists():
        return _emit("ERROR", [f"文件不存在：{path}"])

    try:
        page = read_page(path)
    except (yaml.YAMLError, ValueError) as e:
        return _emit("ERROR", [f"页面解析失败：{e}"])

    current = page.frontmatter.get("status")
    same_status = current == new_status

    if not same_status and not loader.can_transition(kind, current, new_status):
        allowed = loader.get_allowed_transitions(kind, current)
        return _emit(
            "INVALID",
            [
                f"# 状态转移不合法：{current!r} → {new_status!r}",
                f"# 当前允许的目标状态：{allowed}",
                f"# 提示：如果只需补充字段而不改变状态，使用 --to {current!r}（当前状态）即可仅更新字段",
            ],
        )

    # 应用新状态 + 用户补充字段
    try:
        extra_fields = _parse_field_args(args.field)
    except ValueError as e:
        return _emit("ERROR", [str(e)])

    new_fm = dict(page.frontmatter)
    new_fm["status"] = new_status
    new_fm["updated_at"] = str(date.today())
    for k, v in extra_fields.items():
        new_fm[k] = _coerce_field_value(kind, k, v)

    # 校验新状态下的合规性（含 required_when）
    errors = loader.validate_record(kind, new_fm)
    if errors:
        return _emit(
            "INVALID",
            [
                f"# 状态转移到 {new_status!r} 后字段校验失败",
                "# 请用 --field 补齐必填字段，例如：",
                "#   --field outcome=支持假设 --field key_result=...",
            ]
            + [f"- {e}" for e in errors],
        )

    # 写回
    write_page(path, new_fm, page.body)

    if same_status:
        info: list[str] = [
            f"# 已补字段（状态保持 {current!r}）：{path.name}",
        ]
    else:
        info = [
            f"# 已更新：{path.name}",
            f"# status: {current} → {new_status}",
        ]

    # experiment 完成时级联 hypothesis
    if kind == "experiment" and new_status == "completed":
        outcome = new_fm.get("outcome")
        target_status = OUTCOME_TO_HYPOTHESIS_STATUS.get(outcome)
        if target_status is None:
            info.append(f"# 级联跳过：outcome={outcome!r} 不触发 hypothesis 状态变更")
        else:
            try:
                project_root = _project_root(args.project, args.project_root)
            except ValueError:
                # 没指定 project_root 时尝试从路径推导
                # 路径形如 ~/.research-assistant/projects/proj_xxx/artifacts/experiment_001.md
                parts = path.resolve().parts
                project_root = None
                for i, p in enumerate(parts):
                    if p == "projects" and i + 1 < len(parts):
                        project_root = Path(*parts[: i + 2])
                        break
                if project_root is None:
                    info.append("# 级联跳过：无法推导 project_root")
                    return _emit("OK", info)

            ok, msgs = _cascade_hypothesis(
                project_root,
                new_fm["hypothesis_id"],
                target_status,
            )
            info.extend(msgs)

    return _emit("OK", info)


# ============================================================================
# CLI
# ============================================================================
def main() -> int:
    parser = argparse.ArgumentParser(description="hypothesis / experiment 页面工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # create-page
    p_create = sub.add_parser("create-page", help="按 schema 生成新页面")
    p_create.add_argument("kind", choices=["hypothesis", "experiment"])
    p_create.add_argument("--project")
    p_create.add_argument("--project-root", type=Path)
    p_create.add_argument(
        "--field", action="append",
        help="字段值，格式 key=value，可多次指定",
    )
    p_create.add_argument("--overwrite", action="store_true")

    # validate-page
    p_validate = sub.add_parser("validate-page", help="校验已有页面的 frontmatter")
    p_validate.add_argument("--kind", required=True, choices=["hypothesis", "experiment"])
    p_validate.add_argument("--path", required=True)

    # transition
    p_trans = sub.add_parser("transition", help="修改 status 字段")
    p_trans.add_argument("--kind", required=True, choices=["hypothesis", "experiment"])
    p_trans.add_argument("--path", required=True)
    p_trans.add_argument("--to", required=True, help="目标状态")
    p_trans.add_argument(
        "--field", action="append",
        help="同时补充其他字段，如 --field outcome=支持假设",
    )
    p_trans.add_argument("--project")
    p_trans.add_argument("--project-root", type=Path)

    args = parser.parse_args()

    try:
        if args.cmd == "create-page":
            return cmd_create(args)
        if args.cmd == "validate-page":
            return cmd_validate(args)
        if args.cmd == "transition":
            return cmd_transition(args)
    except Exception as e:  # noqa: BLE001
        return _emit("ERROR", [f"未捕获异常：{type(e).__name__}: {e}"])

    return _emit("ERROR", ["未知子命令"])


if __name__ == "__main__":
    sys.exit(main())
