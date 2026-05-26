#!/usr/bin/env python3
"""extract_ops.py — 研究元数据事后抽取工具。

用途：
    从 paper_skills 项目产出物（wiki/、artifacts/、review/）中确定性抽取结构化元数据，
    沉淀到 ~/.research-assistant/user/knowledge_base/。
    LLM 推断步骤由 prose 中的 session 完成；本工具只做确定性逻辑（YAML 解析、状态机校验、
    阈值检查、孤立文件判定、别名归一化、复合键计算等）。

输出协议（强制约束）：
    stdout 第一行固定输出
        EXTRACT_OPS_RESULT: OK | INVALID | ERROR
    下游 prose / Skill 用前缀匹配判断分支。

Exit code：
    0 = OK / INVALID（业务可恢复）
    1 = ERROR（工具异常）
    2 = 需用户确认才能继续（如 gc 检测到 user_verified=true 的孤立文件）

详细接口契约见同目录 _extract_ops_interface.md（阶段 3 删除）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import yaml

# UTF-8 兜底（Windows PowerShell 兼容）
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

# 路径设置：runtime/loader 在 paper_skills 根目录的 runtime/ 下
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# PLACEHOLDER_REST

# loader 仅当 extraction.yaml 也被 runtime 列入加载列表时可用；
# 当前 loader.py 只识别 entities.yaml 等已知 schema，因此本工具自管理 extraction.yaml。
EXTRACTION_SCHEMA_PATH = ROOT / "runtime" / "schema" / "extraction.yaml"

# 运行时数据根
RA_ROOT = Path.home() / ".research-assistant"
USER_ROOT = RA_ROOT / "user"
PROJECTS_ROOT = RA_ROOT / "projects"
WIKI_ROOT = USER_ROOT / "wiki"
KB_ROOT = USER_ROOT / "knowledge_base"

# knowledge_base 子目录
KB_IDEAS = KB_ROOT / "ideas"
KB_EXPERIMENTS = KB_ROOT / "experiments"
KB_METHODS = KB_ROOT / "methods"
KB_ATOMS = KB_ROOT / "review_opinions" / "atoms"
KB_PATTERNS = KB_ROOT / "review_opinions" / "patterns"
KB_INDEX = KB_ROOT / "index.yaml"
KB_ALIAS_INDEX = KB_ROOT / "alias_index.yaml"

# ============================================================================
# 输出协议
# ============================================================================

def _emit(result: str, lines: list[str] | None = None, *, exit_code: int | None = None) -> int:
    """统一输出 + 返回 exit code。

    result: "OK" | "INVALID" | "ERROR"
    exit_code: 显式覆盖（如 gc 的 2）；默认按 result 推断
    """
    print(f"EXTRACT_OPS_RESULT: {result}")
    if lines:
        print("")
        for line in lines:
            print(line)
    if exit_code is not None:
        return exit_code
    return 1 if result == "ERROR" else 0


def _emit_json(result: str, payload: dict[str, Any], *, exit_code: int | None = None) -> int:
    """JSON 输出版本"""
    print(f"EXTRACT_OPS_RESULT: {result}")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if exit_code is not None:
        return exit_code
    return 1 if result == "ERROR" else 0


# ============================================================================
# 纯函数（可被外部 import）
# ============================================================================

def normalize_alias(name: str) -> str:
    """别名归一化：lowercase + 全角→半角 + 折叠连续空格 + 去首尾空格

    用于 alias_index.yaml 的写入和查询。中文部分 lowercase 是 no-op，
    确保中英混排别名的一致性。
    """
    if not name:
        return ""
    s = unicodedata.normalize("NFKC", name)  # 全角→半角
    s = s.strip().lower()
    s = re.sub(r"\s+", " ", s)  # 折叠连续空格
    return s


def normalize_reviewer_key(atom: dict[str, Any]) -> tuple[str, str]:
    """归一化审稿人 key 用于 distinct 计算（聚合阈值检查用）。

    规则：
    - reviewer_id 非空：(source, reviewer_id)
    - source_type=internal 且 reviewer_id 空：(source, "_system")
    - source_type=external 且 reviewer_id 空：(source, "_unknown")
    """
    source = atom.get("source", "")
    reviewer_id = atom.get("reviewer_id")
    if reviewer_id:
        return (source, reviewer_id)
    if atom.get("source_type") == "internal":
        return (source, "_system")
    return (source, "_unknown")


def composite_key(project_id: str, experiment_id: str) -> str:
    """生成 experiment 复合键 {project_id}/{experiment_id}（用于跨实体引用）"""
    return f"{project_id}/{experiment_id}"


def parse_composite_key(key: str) -> tuple[str, str]:
    """解析复合键，返回 (project_id, experiment_id)"""
    if "/" not in key:
        raise ValueError(f"Invalid composite key (missing '/'): {key}")
    parts = key.split("/", 1)
    return parts[0], parts[1]


def experiment_filename(project_id: str, experiment_id: str) -> str:
    """生成 experiment 扩展文件名 {project_id}__{experiment_id}.yaml"""
    return f"{project_id}__{experiment_id}.yaml"


# ============================================================================
# YAML I/O
# ============================================================================

def _read_yaml(path: Path) -> dict[str, Any]:
    """读 YAML 文件，不存在返回 {}"""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data or {}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    """写 YAML 文件，自动建目录"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(
            data,
            f,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
        )


def _read_frontmatter(path: Path) -> dict[str, Any]:
    """读 Markdown 文件的 YAML frontmatter，无 frontmatter 返回 {}"""
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.DOTALL)
    if not match:
        return {}
    return yaml.safe_load(match.group(1)) or {}


def load_atom(comment_id: str) -> dict[str, Any]:
    """加载单个 atom YAML"""
    return _read_yaml(KB_ATOMS / f"{comment_id}.yaml")


def load_pattern(pattern_id: str) -> dict[str, Any]:
    """加载单个 pattern YAML"""
    return _read_yaml(KB_PATTERNS / f"{pattern_id}.yaml")


def load_all_atoms(project_id: str | None = None) -> list[dict[str, Any]]:
    """加载所有 atom（或某项目的 atom）"""
    if not KB_ATOMS.exists():
        return []
    atoms = []
    for p in sorted(KB_ATOMS.glob("*.yaml")):
        a = _read_yaml(p)
        if not a:
            continue
        if project_id and a.get("paper_project") != project_id:
            continue
        atoms.append(a)
    return atoms


def load_all_patterns() -> list[dict[str, Any]]:
    """加载所有 pattern"""
    if not KB_PATTERNS.exists():
        return []
    return [_read_yaml(p) for p in sorted(KB_PATTERNS.glob("*.yaml")) if _read_yaml(p)]


def load_alias_index() -> dict[str, str]:
    """加载别名索引，返回 {normalized_alias: method_id} 字典"""
    data = _read_yaml(KB_ALIAS_INDEX)
    # 兼容空文件 / 直接的字典
    if isinstance(data, dict):
        return data
    return {}


def save_alias_index(index: dict[str, str]) -> None:
    """保存别名索引"""
    _write_yaml(KB_ALIAS_INDEX, index)


# ============================================================================
# 业务逻辑（聚合阈值、孤立判定）
# ============================================================================

# 聚合阈值常量
AGG_MIN_ATOM_COUNT = 3
AGG_MIN_DISTINCT_PAPERS = 2
AGG_MIN_DISTINCT_REVIEWERS = 2


def check_aggregation_threshold(
    atoms: list[dict[str, Any]],
    dimension: str,
) -> dict[str, Any] | None:
    """对一个维度检查聚合阈值，达到则返回 qualified 信息，否则 None。

    阈值规则（必须全部满足）：
    - user_verified=true 且 aggregated_into 为空的 atom 数 >= 3
    - 跨论文数 >= 2

    审稿人维度阈值：
    - 当 qualified atoms 全为 internal 时（无外部审稿人）：跨审稿人数 >= 1（实际等价于跳过该约束）
    - 否则：跨审稿人数 >= 2

    设计动机：纯 internal 审稿场景下所有 atom 归一化为 (source, "_system")，
    distinct_reviewers 永远=1，会导致跨论文积累的 internal atom 永远无法聚合，
    与"复利导向"原则冲突。当所有 atom 都是 internal 时降为 1。
    """
    qualified = [
        a for a in atoms
        if a.get("dimension_general") == dimension
        and a.get("user_verified") is True
        and not a.get("aggregated_into")
    ]
    if len(qualified) < AGG_MIN_ATOM_COUNT:
        return None
    distinct_papers = {a.get("paper_project") for a in qualified}
    if len(distinct_papers) < AGG_MIN_DISTINCT_PAPERS:
        return None
    distinct_reviewers = {normalize_reviewer_key(a) for a in qualified}

    # 全 internal 场景的特殊处理
    all_internal = all(a.get("source_type") == "internal" for a in qualified)
    min_reviewers = 1 if all_internal else AGG_MIN_DISTINCT_REVIEWERS

    if len(distinct_reviewers) < min_reviewers:
        return None
    return {
        "dimension": dimension,
        "atom_count": len(qualified),
        "distinct_papers": len(distinct_papers),
        "distinct_reviewers": len(distinct_reviewers),
        "all_internal": all_internal,
        "atom_ids": [a.get("comment_id") for a in qualified],
    }


@dataclass
class OrphanFile:
    file: str        # 相对 KB_ROOT 的路径
    entity_type: str # idea | method | experiment
    user_verified: bool


def find_orphans(scope: str = "all") -> list[OrphanFile]:
    """查找所有孤立扩展文件。

    scope: "all" | project_id

    返回的 file 路径统一使用 forward slash（跨平台一致），便于测试和数据展示。
    """
    orphans: list[OrphanFile] = []
    # idea
    if KB_IDEAS.exists():
        for p in sorted(KB_IDEAS.glob("*.yaml")):
            data = _read_yaml(p)
            idea_id = data.get("idea_id") or p.stem
            if not (WIKI_ROOT / f"{idea_id}.md").exists():
                if scope == "all" or data.get("origin_project") == scope:
                    orphans.append(OrphanFile(
                        file=p.relative_to(KB_ROOT).as_posix(),
                        entity_type="idea",
                        user_verified=bool(data.get("user_verified", False)),
                    ))
    # method（用户级全局资产，无 project 归属，scope 参数对 method 不过滤；
    # gc --project=xxx 时 method 孤立文件仍全局扫描——这是设计决策，在 cmd_gc docstring 有说明）
    if KB_METHODS.exists():
        for p in sorted(KB_METHODS.glob("*.yaml")):
            data = _read_yaml(p)
            method_id = data.get("method_id") or p.stem
            if not (WIKI_ROOT / f"{method_id}.md").exists():
                orphans.append(OrphanFile(
                    file=p.relative_to(KB_ROOT).as_posix(),
                    entity_type="method",
                    user_verified=bool(data.get("user_verified", False)),
                ))
    # experiment
    if KB_EXPERIMENTS.exists():
        for p in sorted(KB_EXPERIMENTS.glob("*.yaml")):
            data = _read_yaml(p)
            project_id = data.get("project_id")
            experiment_id = data.get("experiment_id")
            if not project_id or not experiment_id:
                continue
            if scope != "all" and project_id != scope:
                continue
            md_path = PROJECTS_ROOT / project_id / "artifacts" / f"{experiment_id}.md"
            if not md_path.exists():
                orphans.append(OrphanFile(
                    file=p.relative_to(KB_ROOT).as_posix(),
                    entity_type="experiment",
                    user_verified=bool(data.get("user_verified", False)),
                ))
    return orphans


# ============================================================================
# Progress 调用（subprocess shell out）
# ============================================================================

def _progress_log_artifact(project_id: str, art_type: str, path: str, label: str, stage: str = "knowledge_extraction") -> None:
    """登记 artifact 到 progress.json，失败不阻塞主流程"""
    import subprocess
    progress_py = ROOT / "scripts" / "progress.py"
    if not progress_py.exists():
        return
    try:
        subprocess.run(
            [sys.executable, str(progress_py), "log_artifact",
             f"--project={project_id}",
             f"--type={art_type}",
             f"--path={path}",
             f"--label={label}",
             f"--stage={stage}"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        pass


# ============================================================================
# 子命令实现
# ============================================================================

def cmd_extract_review(args: argparse.Namespace) -> int:
    """extract-review --project=<pid> --phase=skeleton|finalize"""
    project_id = args.project
    phase = args.phase

    KB_ATOMS.mkdir(parents=True, exist_ok=True)

    if phase == "skeleton":
        # 扫描内部 review 文件 + 用户 --source-file
        sources: list[Path] = []
        review_dir = PROJECTS_ROOT / project_id / "review"
        if review_dir.exists():
            sources.extend(sorted(review_dir.glob("comments_r*.md")))
        if args.source_file:
            sources.append(Path(args.source_file).expanduser())

        if not sources:
            return _emit("INVALID", [
                f"# 未找到审稿文件",
                f"项目 {project_id} 的 review/comments_r*.md 不存在",
                f"且未通过 --source-file 提供外部文件",
            ])

        # 骨架阶段：只列出待抽取的 source 文件供 LLM 后续填充
        # 实际 atom 内容由 prose 中 session 调用 LLM 拆分
        report = {
            "phase": "skeleton",
            "project": project_id,
            "sources": [str(p) for p in sources],
            "next_step": "由 spark-science-extractor 在 prompt 中调用 LLM 拆分原子并写入 knowledge_base/review_opinions/atoms/",
        }
        return _emit_json("OK", report)

    if phase == "finalize":
        # 校验所有 atom 文件并标 complete；归一化 + 更新 index
        # MVP：仅做基础字段校验；深度 schema 校验待 runtime/loader.py 集成 extraction.yaml 后启用
        # TODO: from runtime import loader; loader.validate_record("review_opinion_atom", a)
        atoms = load_all_atoms(project_id)
        errors: list[str] = []
        finalized = 0
        for a in atoms:
            cid = a.get("comment_id")
            if not cid:
                errors.append(f"atom 缺少 comment_id（已跳过）")
                continue
            # 调用 schema 校验（loader 自动加载 extraction.yaml 需要扩展）
            # MVP：仅做基础校验，深度校验待 loader 集成 extraction.yaml 后再做
            if not a.get("dimension_general"):
                errors.append(f"{cid}: 缺少 dimension_general")
                continue
            finalized += 1
        if errors:
            return _emit("INVALID", ["# 校验未通过的 atom"] + errors)
        return _emit_json("OK", {"phase": "finalize", "finalized": finalized})

    return _emit("ERROR", [f"未知 phase: {phase}（应为 skeleton | finalize）"])


def cmd_extract_experiment(args: argparse.Namespace) -> int:
    """extract-experiment --project=<pid> --phase=skeleton|finalize"""
    project_id = args.project
    phase = args.phase
    KB_EXPERIMENTS.mkdir(parents=True, exist_ok=True)

    if phase == "skeleton":
        # 扫描 artifacts/experiment_*.md 的 frontmatter
        artifacts_dir = PROJECTS_ROOT / project_id / "artifacts"
        if not artifacts_dir.exists():
            return _emit("INVALID", [f"项目 {project_id} 的 artifacts/ 不存在"])
        exp_files = sorted(artifacts_dir.glob("experiment_*.md"))
        if not exp_files:
            return _emit("OK", ["# 无 experiment 文件"])
        created = 0
        for p in exp_files:
            fm = _read_frontmatter(p)
            exp_id = fm.get("id") or p.stem
            fname = experiment_filename(project_id, exp_id)
            out_path = KB_EXPERIMENTS / fname
            if out_path.exists() and not args.force:
                continue
            skeleton = {
                "experiment_id": exp_id,
                "project_id": project_id,
                "composite_key": composite_key(project_id, exp_id),
                "discipline": "other",  # 待 LLM 推断
                "extraction_status": "partial",
                "extracted_at": "",  # 待 finalize 填充
                "origin_project": project_id,
                "source_projects": [project_id],
            }
            _write_yaml(out_path, skeleton)
            created += 1
        return _emit("OK", [f"created: {created}"])

    if phase == "finalize":
        # LLM 已填充 setup/metrics 等字段，标 complete
        exp_files = sorted(KB_EXPERIMENTS.glob(f"{project_id}__*.yaml"))
        finalized = 0
        for p in exp_files:
            data = _read_yaml(p)
            data["extraction_status"] = "complete"
            if not data.get("extracted_at"):
                from datetime import date
                data["extracted_at"] = date.today().isoformat()
            _write_yaml(p, data)
            finalized += 1
        return _emit("OK", [f"finalized: {finalized}"])

    return _emit("ERROR", [f"未知 phase: {phase}"])


def cmd_extract_idea(args: argparse.Namespace) -> int:
    """extract-idea --project=<pid> --phase=skeleton|finalize"""
    project_id = args.project
    phase = args.phase
    KB_IDEAS.mkdir(parents=True, exist_ok=True)

    if phase == "skeleton":
        # 扫描 wiki/idea_*.md
        # 注：idea 是用户级资产，可能与多项目关联。
        # 已存在扩展文件时不覆盖，仅将当前 project 累加进 used_in_projects（去重）。
        idea_files = sorted(WIKI_ROOT.glob("idea_*.md"))
        if not idea_files:
            return _emit("OK", ["# 无 idea 文件"])
        created = 0
        updated_used = 0
        for p in idea_files:
            idea_id = p.stem
            out_path = KB_IDEAS / f"{idea_id}.yaml"
            if out_path.exists():
                if args.force:
                    # force 模式覆盖
                    pass
                else:
                    # 累加 used_in_projects（去重）
                    data = _read_yaml(out_path)
                    used = data.get("used_in_projects", [])
                    if project_id not in used:
                        used.append(project_id)
                        data["used_in_projects"] = used
                        _write_yaml(out_path, data)
                        updated_used += 1
                    continue
            fm = _read_frontmatter(p)
            skeleton = {
                "idea_id": idea_id,
                "discipline": "other",
                "last_seen_status": fm.get("status", ""),
                "extraction_status": "partial",
                "extracted_at": "",
                "origin_project": project_id,
                "used_in_projects": [project_id],
            }
            _write_yaml(out_path, skeleton)
            created += 1
        return _emit("OK", [f"created: {created}", f"updated_used_in_projects: {updated_used}"])

    if phase == "finalize":
        # 对比 wiki status 与 last_seen_status，不同则追加 validation_history
        from datetime import date
        today = date.today().isoformat()
        updated = 0
        for p in sorted(KB_IDEAS.glob("*.yaml")):
            data = _read_yaml(p)
            idea_id = data.get("idea_id")
            if not idea_id:
                continue
            wiki_path = WIKI_ROOT / f"{idea_id}.md"
            if not wiki_path.exists():
                continue
            fm = _read_frontmatter(wiki_path)
            current_status = fm.get("status", "")
            last_seen = data.get("last_seen_status", "")
            if current_status != last_seen:
                history = data.get("validation_history", [])
                history.append({
                    "date": today,
                    "action": f"status 变化：{last_seen} → {current_status}",
                    "result": "待用户补充结果描述",
                })
                data["validation_history"] = history
                data["last_seen_status"] = current_status
            data["extraction_status"] = "complete"
            data["extracted_at"] = today
            _write_yaml(p, data)
            updated += 1
        return _emit("OK", [f"updated: {updated}"])

    return _emit("ERROR", [f"未知 phase: {phase}"])


def cmd_extract_method(args: argparse.Namespace) -> int:
    """extract-method --project=<pid> --phase=skeleton|finalize"""
    project_id = args.project
    phase = args.phase
    KB_METHODS.mkdir(parents=True, exist_ok=True)

    if phase == "skeleton":
        method_files = sorted(WIKI_ROOT.glob("method_*.md"))
        if not method_files:
            return _emit("OK", ["# 无 method 文件"])
        created = 0
        for p in method_files:
            method_id = p.stem
            out_path = KB_METHODS / f"{method_id}.yaml"
            if out_path.exists() and not args.force:
                continue
            fm = _read_frontmatter(p)
            skeleton = {
                "method_id": method_id,
                "canonical_name": fm.get("name", method_id),
                "discipline": "other",
                "aliases": [],
                "extraction_status": "partial",
                "extracted_at": "",
                "source_projects": [project_id],
            }
            _write_yaml(out_path, skeleton)
            created += 1
        return _emit("OK", [f"created: {created}"])

    if phase == "finalize":
        # 标 complete + 同步 alias_index
        from datetime import date
        today = date.today().isoformat()
        alias_index = load_alias_index()
        updated = 0
        for p in sorted(KB_METHODS.glob("*.yaml")):
            data = _read_yaml(p)
            method_id = data.get("method_id")
            if not method_id:
                continue
            data["extraction_status"] = "complete"
            data["extracted_at"] = today
            _write_yaml(p, data)
            # 同步 alias
            canonical = data.get("canonical_name", "")
            aliases = data.get("aliases", [])
            for alias in [canonical] + aliases:
                if alias:
                    alias_index[normalize_alias(alias)] = method_id
            updated += 1
        save_alias_index(alias_index)
        return _emit("OK", [f"updated: {updated}", f"alias_index 已同步"])

    return _emit("ERROR", [f"未知 phase: {phase}"])


def cmd_check_aggregation(args: argparse.Namespace) -> int:
    """check-aggregation [--project=<pid>] [--dimension=<dim>]"""
    project_id = args.project if hasattr(args, "project") else None
    dimension_filter = args.dimension if hasattr(args, "dimension") else None

    atoms = load_all_atoms(project_id)
    if not atoms:
        return _emit("OK", ["# 无 atom 数据"])

    dimensions = set(a.get("dimension_general") for a in atoms if a.get("dimension_general"))
    if dimension_filter:
        dimensions = {dimension_filter}

    qualified_dims = []
    for dim in sorted(dimensions):
        result = check_aggregation_threshold(atoms, dim)
        if result:
            qualified_dims.append(result)

    return _emit_json("OK", {"qualified_dimensions": qualified_dims})


def cmd_alias_lookup(args: argparse.Namespace) -> int:
    """alias-lookup --name=<method_name>"""
    name = args.name
    normalized = normalize_alias(name)
    alias_index = load_alias_index()
    method_id = alias_index.get(normalized)

    if method_id:
        method_data = _read_yaml(KB_METHODS / f"{method_id}.yaml")
        canonical = method_data.get("canonical_name", "")
        return _emit("OK", [
            f"method_id: {method_id}",
            f"canonical_name: {canonical}",
        ])
    return _emit("OK", ["method_id: null"])


def cmd_alias_update(args: argparse.Namespace) -> int:
    """alias-update --method-id=<id> --aliases=<a,b,c> [--canonical-name=<name>]"""
    method_id = args.method_id
    aliases_str = args.aliases
    canonical = args.canonical_name if hasattr(args, "canonical_name") else None

    aliases = [a.strip() for a in aliases_str.split(",") if a.strip()]
    alias_index = load_alias_index()

    for alias in aliases:
        alias_index[normalize_alias(alias)] = method_id
    if canonical:
        alias_index[normalize_alias(canonical)] = method_id

    save_alias_index(alias_index)
    return _emit("OK", [f"已更新 {len(aliases)} 个别名"])


def cmd_validate_consistency(args: argparse.Namespace) -> int:
    """validate-consistency [--project=<pid>]"""
    project_id = args.project if hasattr(args, "project") else None
    inconsistencies: list[str] = []

    # idea: wiki status vs knowledge_base last_seen_status
    if KB_IDEAS.exists():
        for p in sorted(KB_IDEAS.glob("*.yaml")):
            data = _read_yaml(p)
            idea_id = data.get("idea_id")
            if not idea_id:
                continue
            if project_id and data.get("origin_project") != project_id:
                continue
            wiki_path = WIKI_ROOT / f"{idea_id}.md"
            if not wiki_path.exists():
                continue
            fm = _read_frontmatter(wiki_path)
            wiki_status = fm.get("status", "")
            kb_status = data.get("last_seen_status", "")
            if wiki_status != kb_status:
                inconsistencies.append(
                    f"{idea_id}: wiki status={wiki_status}, kb last_seen={kb_status}"
                )

    if inconsistencies:
        return _emit("INVALID", ["# 发现不一致"] + inconsistencies)
    return _emit("OK", ["# 无不一致"])


def cmd_gc(args: argparse.Namespace) -> int:
    """gc --project=<pid> [--dry-run] [--confirm] / gc --all [--dry-run] [--confirm]

    默认行为：列出孤立文件清单，不删除（等同 --dry-run）。
    --confirm：实际删除孤立文件。若含 user_verified=true 文件，需同时加 --include-verified。

    注意：method 是用户级全局资产（无 project 归属），--project 过滤对 method 类型无效，
    即使指定 --project，method 孤立文件仍会全局扫描并返回。
    """
    # --project 与 --all 互斥检查
    if getattr(args, "project", None) and getattr(args, "all", False):
        return _emit("INVALID", ["--project 和 --all 不能同时使用，请二选一"])

    scope = args.project if hasattr(args, "project") and args.project else "all"
    dry_run = args.dry_run if hasattr(args, "dry_run") else False
    confirm = args.confirm if hasattr(args, "confirm") else False
    include_verified = args.include_verified if hasattr(args, "include_verified") else False

    orphans = find_orphans(scope)
    if not orphans:
        return _emit("OK", ["# 无孤立文件"])

    has_verified = any(o.user_verified for o in orphans)
    lines = ["# 孤立文件清单"]
    for o in orphans:
        flag = " ⚠️ user_verified=true" if o.user_verified else ""
        lines.append(f"- {o.file} ({o.entity_type}){flag}")

    if dry_run or not confirm:
        # 默认或显式 dry-run：仅列出
        if has_verified:
            lines.append("")
            lines.append("⚠️ 含 user_verified=true 文件，删除时需同时加 --include-verified")
        lines.append("")
        lines.append("如需删除：python tools/extract_ops.py gc --project=... --confirm" + (" --include-verified" if has_verified else ""))
        return _emit("OK", lines, exit_code=2 if has_verified else 0)

    # confirm 模式：执行删除
    if has_verified and not include_verified:
        lines.append("")
        lines.append("❌ 检测到 user_verified=true 文件，需同时加 --include-verified 才能删除")
        return _emit("INVALID", lines, exit_code=2)

    deleted = 0
    for o in orphans:
        if o.user_verified and not include_verified:
            continue
        full_path = KB_ROOT / o.file
        if full_path.exists():
            full_path.unlink()
            deleted += 1

    lines.append("")
    lines.append(f"✅ 已删除 {deleted} 个孤立文件")
    return _emit("OK", lines)


def cmd_rebuild_index(args: argparse.Namespace) -> int:
    """rebuild-index"""
    # 从所有 atom/extension 文件重建 index.yaml 和 alias_index.yaml
    # MVP：仅重建 alias_index
    alias_index: dict[str, str] = {}
    if KB_METHODS.exists():
        for p in sorted(KB_METHODS.glob("*.yaml")):
            data = _read_yaml(p)
            method_id = data.get("method_id")
            if not method_id:
                continue
            canonical = data.get("canonical_name", "")
            aliases = data.get("aliases", [])
            for alias in [canonical] + aliases:
                if alias:
                    alias_index[normalize_alias(alias)] = method_id
    save_alias_index(alias_index)
    return _emit("OK", [f"alias_index 已重建，共 {len(alias_index)} 条"])


def cmd_infer_discipline(args: argparse.Namespace) -> int:
    """infer-discipline --project=<pid> [--declared=<discipline>]"""
    project_id = args.project
    declared = args.declared if hasattr(args, "declared") else None

    if declared:
        # 用户声明，直接写入 index（MVP：暂不实现 index.yaml 完整结构）
        return _emit("OK", [f"discipline={declared} 已记录（待 index.yaml 实现）"])

    # 否则返回需要 LLM 推断的输入数据
    paper_path = PROJECTS_ROOT / project_id / "drafts" / "paper_v1.md"
    if not paper_path.exists():
        return _emit("INVALID", [f"项目 {project_id} 无 paper_v1.md"])

    fm = _read_frontmatter(paper_path)
    title = fm.get("title", "")
    topics = fm.get("topics", [])
    # 读取摘要首段（前 500 字符）
    text = paper_path.read_text(encoding="utf-8")
    abstract_match = re.search(r"#+\s*摘要.*?\n(.*?)(?=\n#+|\Z)", text, re.DOTALL | re.IGNORECASE)
    abstract_snippet = abstract_match.group(1)[:500] if abstract_match else ""

    payload = {
        "project_id": project_id,
        "title": title,
        "topics": topics,
        "abstract_snippet": abstract_snippet,
        "next_step": "由 prose 中 session 调用 cloud_sdk.py 推断 discipline",
    }
    return _emit_json("OK", payload)


def cmd_renumber_comments(args: argparse.Namespace) -> int:
    """renumber-comments --project=<pid>

    按分组键（round / sub-rv）局部编号，而非全局编号。
    - 内部审稿：按 round 分组，每组从 c1 重新编号
    - 外部审稿：按 (sub, rv) 分组，每组从 c1 重新编号
    """
    project_id = args.project
    atoms = load_all_atoms(project_id)
    if not atoms:
        return _emit("OK", ["# 无 atom"])

    # 按分组键分组
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for a in atoms:
        old_id = a.get("comment_id", "")
        if old_id.startswith("ic_"):
            parts = old_id.split("_")
            if len(parts) >= 3:
                # 分组键：(prefix, round)
                group_key = ("ic", parts[1])
                groups.setdefault(group_key, []).append(a)
        elif old_id.startswith("ec_"):
            parts = old_id.split("_")
            if len(parts) >= 4:
                # 分组键：(prefix, sub, rv)
                group_key = ("ec", parts[1], parts[2])
                groups.setdefault(group_key, []).append(a)

    renumbered = 0
    rename_map: dict[str, str] = {}  # old_id → new_id

    for group_key, group_atoms in groups.items():
        # 按原 comment_id 排序保证稳定
        group_atoms.sort(key=lambda a: a.get("comment_id", ""))
        for idx, a in enumerate(group_atoms, start=1):
            old_id = a.get("comment_id", "")
            if group_key[0] == "ic":
                # ic_r{round}_c{idx}
                new_id = f"ic_{group_key[1]}_c{idx}"
            else:
                # ec_sub{n}_rv{n}_c{idx}
                new_id = f"ec_{group_key[1]}_{group_key[2]}_c{idx}"

            if new_id != old_id:
                old_path = KB_ATOMS / f"{old_id}.yaml"
                new_path = KB_ATOMS / f"{new_id}.yaml"
                if old_path.exists() and not new_path.exists():
                    a["comment_id"] = new_id
                    _write_yaml(new_path, a)
                    old_path.unlink()
                    rename_map[old_id] = new_id
                    renumbered += 1

    # 同步更新 pattern.source_comments 中的旧 ID
    if rename_map and KB_PATTERNS.exists():
        for p in sorted(KB_PATTERNS.glob("*.yaml")):
            data = _read_yaml(p)
            source_comments = data.get("source_comments", [])
            updated = [rename_map.get(cid, cid) for cid in source_comments]
            if updated != source_comments:
                data["source_comments"] = updated
                _write_yaml(p, data)

    return _emit("OK", [f"renumbered: {renumbered}", f"groups: {len(groups)}"])


def cmd_show(args: argparse.Namespace) -> int:
    """show --id=<entity_id>"""
    entity_id = args.id
    # 尝试各类实体
    for base_dir, suffix in [
        (KB_ATOMS, ".yaml"),
        (KB_PATTERNS, ".yaml"),
        (KB_IDEAS, ".yaml"),
        (KB_METHODS, ".yaml"),
    ]:
        p = base_dir / f"{entity_id}{suffix}"
        if p.exists():
            data = _read_yaml(p)
            return _emit_json("OK", data)
    # experiment 需要遍历（文件名含 project_id 前缀）
    if KB_EXPERIMENTS.exists():
        for p in KB_EXPERIMENTS.glob(f"*__{entity_id}.yaml"):
            data = _read_yaml(p)
            return _emit_json("OK", data)
    return _emit("INVALID", [f"未找到实体: {entity_id}"])


def cmd_grep(args: argparse.Namespace) -> int:
    """grep --keyword=<word>"""
    keyword = args.keyword.lower()
    results: list[str] = []

    for base_dir in [KB_ATOMS, KB_PATTERNS, KB_IDEAS, KB_EXPERIMENTS, KB_METHODS]:
        if not base_dir.exists():
            continue
        for p in sorted(base_dir.glob("*.yaml")):
            data = _read_yaml(p)
            text = json.dumps(data, ensure_ascii=False).lower()
            if keyword in text:
                entity_id = data.get("comment_id") or data.get("pattern_id") or data.get("idea_id") or data.get("method_id") or data.get("experiment_id") or p.stem
                results.append(entity_id)

    if results:
        return _emit("OK", ["# 匹配结果"] + results)
    return _emit("OK", ["# 无匹配"])


def cmd_status(args: argparse.Namespace) -> int:
    """status [--project=<pid>]"""
    project_id = args.project if hasattr(args, "project") else None

    atoms = load_all_atoms(project_id)
    patterns = load_all_patterns()

    stats = {
        "atoms": len(atoms),
        "patterns": len(patterns),
        "ideas": len(list(KB_IDEAS.glob("*.yaml"))) if KB_IDEAS.exists() else 0,
        "experiments": len(list(KB_EXPERIMENTS.glob("*.yaml"))) if KB_EXPERIMENTS.exists() else 0,
        "methods": len(list(KB_METHODS.glob("*.yaml"))) if KB_METHODS.exists() else 0,
    }
    return _emit_json("OK", stats)


# ============================================================================
# CLI 入口
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(
        description="研究元数据事后抽取工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True, help="子命令")

    # extract-review
    p_review = sub.add_parser("extract-review", help="抽取审稿意见")
    p_review.add_argument("--project", required=True, help="项目 ID")
    p_review.add_argument("--phase", required=True, choices=["skeleton", "finalize"])
    p_review.add_argument("--source-file", help="外部审稿文件路径")

    # extract-experiment
    p_exp = sub.add_parser("extract-experiment", help="抽取实验扩展")
    p_exp.add_argument("--project", required=True)
    p_exp.add_argument("--phase", required=True, choices=["skeleton", "finalize"])
    p_exp.add_argument("--force", action="store_true", help="强制重抽")

    # extract-idea
    p_idea = sub.add_parser("extract-idea", help="抽取 idea 扩展")
    p_idea.add_argument("--project", required=True)
    p_idea.add_argument("--phase", required=True, choices=["skeleton", "finalize"])
    p_idea.add_argument("--force", action="store_true")

    # extract-method
    p_method = sub.add_parser("extract-method", help="抽取 method 扩展")
    p_method.add_argument("--project", required=True)
    p_method.add_argument("--phase", required=True, choices=["skeleton", "finalize"])
    p_method.add_argument("--force", action="store_true")

    # check-aggregation
    p_agg = sub.add_parser("check-aggregation", help="检查聚合阈值")
    p_agg.add_argument("--project", help="项目 ID（可选，默认全局）")
    p_agg.add_argument("--dimension", help="维度过滤（可选）")

    # alias-lookup
    p_lookup = sub.add_parser("alias-lookup", help="查询方法别名")
    p_lookup.add_argument("--name", required=True, help="方法名")

    # alias-update
    p_update = sub.add_parser("alias-update", help="更新方法别名")
    p_update.add_argument("--method-id", required=True)
    p_update.add_argument("--aliases", required=True, help="逗号分隔的别名列表")
    p_update.add_argument("--canonical-name", help="规范名（可选）")

    # validate-consistency
    p_validate = sub.add_parser("validate-consistency", help="校验一致性")
    p_validate.add_argument("--project", help="项目 ID（可选）")

    # gc
    p_gc = sub.add_parser("gc", help="垃圾回收（孤立文件）")
    p_gc.add_argument("--project", help="项目 ID（或 --all）")
    p_gc.add_argument("--all", action="store_true", help="全局扫描")
    p_gc.add_argument("--dry-run", action="store_true", help="仅列出不删除（默认行为，不加 --confirm 时等同 dry-run）")
    p_gc.add_argument("--confirm", action="store_true", help="确认执行删除")
    p_gc.add_argument("--include-verified", action="store_true", help="同时删除 user_verified=true 的孤立文件")

    # rebuild-index
    sub.add_parser("rebuild-index", help="重建索引")

    # infer-discipline
    p_infer = sub.add_parser("infer-discipline", help="学科推断")
    p_infer.add_argument("--project", required=True)
    p_infer.add_argument("--declared", help="用户声明的学科")

    # renumber-comments
    p_renum = sub.add_parser("renumber-comments", help="重新编号 comment_id")
    p_renum.add_argument("--project", required=True)

    # show
    p_show = sub.add_parser("show", help="展示单个实体")
    p_show.add_argument("--id", required=True, help="实体 ID")

    # grep
    p_grep = sub.add_parser("grep", help="关键词搜索")
    p_grep.add_argument("--keyword", required=True)

    # status
    p_status = sub.add_parser("status", help="抽取状态摘要")
    p_status.add_argument("--project", help="项目 ID（可选）")

    args = parser.parse_args()

    try:
        if args.cmd == "extract-review":
            return cmd_extract_review(args)
        elif args.cmd == "extract-experiment":
            return cmd_extract_experiment(args)
        elif args.cmd == "extract-idea":
            return cmd_extract_idea(args)
        elif args.cmd == "extract-method":
            return cmd_extract_method(args)
        elif args.cmd == "check-aggregation":
            return cmd_check_aggregation(args)
        elif args.cmd == "alias-lookup":
            return cmd_alias_lookup(args)
        elif args.cmd == "alias-update":
            return cmd_alias_update(args)
        elif args.cmd == "validate-consistency":
            return cmd_validate_consistency(args)
        elif args.cmd == "gc":
            return cmd_gc(args)
        elif args.cmd == "rebuild-index":
            return cmd_rebuild_index(args)
        elif args.cmd == "infer-discipline":
            return cmd_infer_discipline(args)
        elif args.cmd == "renumber-comments":
            return cmd_renumber_comments(args)
        elif args.cmd == "show":
            return cmd_show(args)
        elif args.cmd == "grep":
            return cmd_grep(args)
        elif args.cmd == "status":
            return cmd_status(args)
    except Exception as e:  # noqa: BLE001
        return _emit("ERROR", [f"未捕获异常：{type(e).__name__}: {e}"])

    return _emit("ERROR", ["未知子命令"])


if __name__ == "__main__":
    sys.exit(main())







