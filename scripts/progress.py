#!/usr/bin/env python3
"""
进度管理脚本 - OpenClaw 科研助手插件
负责维护项目进度文件 .progress.json，支持合并更新、读取、产物登记
"""

import json
import sys
import argparse
import os
import time
import hashlib
from uuid import uuid4
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, Optional

# outline_ops 路径（与 progress.py 同仓库）
_TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(_TOOLS_DIR))
try:
    from outline_ops import _validate_outline, _read_outline, _write_outline  # type: ignore
    _OUTLINE_OPS_AVAILABLE = True
except ImportError:
    _OUTLINE_OPS_AVAILABLE = False


class ProgressManager:
    """进度管理器"""

    def __init__(self, base_dir: str = "~/.research-assistant"):
        self.base_dir = Path(base_dir).expanduser()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def get_project_dir(self, project_id: str) -> Path:
        """获取项目目录"""
        return self.base_dir / "projects" / project_id

    def get_progress_file(self, project_id: str) -> Path:
        """获取进度文件路径"""
        return self.get_project_dir(project_id) / ".progress.json"

    def get_lock_file(self, project_id: str) -> Path:
        """获取进度文件锁路径"""
        return self.get_project_dir(project_id) / ".progress.lock"

    def acquire_lock(self, project_id: str, timeout: float = 10.0):
        """获取跨进程文件锁，避免并发 write/log_artifact 互相覆盖"""
        project_dir = self.get_project_dir(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)
        lock_file = self.get_lock_file(project_id)
        deadline = time.monotonic() + timeout

        while True:
            try:
                fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode("utf-8"))
                return fd, lock_file
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for progress lock: {lock_file}")
                time.sleep(0.05)

    def release_lock(self, fd: int, lock_file: Path) -> None:
        """释放文件锁"""
        try:
            os.close(fd)
        finally:
            try:
                lock_file.unlink()
            except FileNotFoundError:
                pass

    def read(self, project_id: str) -> Dict[str, Any]:
        """读取进度文件"""
        progress_file = self.get_progress_file(project_id)

        if not progress_file.exists():
            return {
                "success": True,
                "exists": False,
                "project_id": project_id
            }

        try:
            with open(progress_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return {
                "success": True,
                "exists": True,
                **data
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "recoverable": True
            }

    def write(self, project_id: str, project_name: Optional[str] = None, user_role: Optional[str] = None,
              stage: Optional[str] = None, substage: Optional[str] = None,
              status: Optional[str] = None, context: Optional[Dict] = None) -> Dict[str, Any]:
        """写入或更新进度文件（合并更新）"""
        progress_file = self.get_progress_file(project_id)
        project_dir = self.get_project_dir(project_id)

        # 确保项目目录存在
        project_dir.mkdir(parents=True, exist_ok=True)

        fd = None
        lock_file = None
        try:
            fd, lock_file = self.acquire_lock(project_id)

            # 读取现有数据
            if progress_file.exists():
                try:
                    with open(progress_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            else:
                data = {
                    "project_id": project_id,
                    "created_at": datetime.now().isoformat(),
                    "stage_history": [],
                    "artifacts": []
                }

            # 更新字段
            data["project_id"] = project_id
            data.setdefault("stage_history", [])
            data.setdefault("artifacts", [])
            if user_role is not None:
                data["user_role"] = user_role
            data["updated_at"] = datetime.now().isoformat()

            if project_name:
                data["project_name"] = project_name

            if stage:
                data["current_stage"] = stage
                # 更新 stage_history
                if not data.get("stage_history"):
                    data["stage_history"] = []
                # 检查是否已有该 stage 的记录
                existing = next((s for s in data["stage_history"] if s["stage"] == stage), None)
                if existing:
                    # 只在显式传入 status 时更新，否则保留现有状态
                    if status:
                        existing["status"] = status
                        if status == "done":
                            existing["done_at"] = datetime.now().isoformat()
                else:
                    data["stage_history"].append({
                        "stage": stage,
                        "status": status or "in_progress",
                        "started_at": datetime.now().isoformat()
                    })

            if substage:
                data["current_substage"] = substage

            if status:
                data["status"] = status
                # 完成态时清除 substage，避免 "done + substage" 的矛盾状态
                if status == "done":
                    data["current_substage"] = ""

            if context:
                if "context" not in data:
                    data["context"] = {}
                data["context"].update(context)

            # 更新 resume_from：始终基于当前 stage + substage 组合
            current_stage = data.get("current_stage", "")
            current_substage = data.get("current_substage", "")
            if current_stage and current_substage:
                data["resume_from"] = f"{current_stage}.{current_substage}"
            elif current_stage:
                data["resume_from"] = current_stage

            # 写入文件
            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return {"success": True, "project_id": project_id}
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "recoverable": False
            }
        finally:
            if fd is not None and lock_file is not None:
                self.release_lock(fd, lock_file)

    def log_artifact(self, project_id: str, artifact_type: str, path: str,
                     label: str, stage: str) -> Dict[str, Any]:
        """登记产物"""
        if "<" in path or ">" in path:
            return {
                "success": False,
                "error": f"refused to log artifact path with unresolved placeholder: {path}",
                "recoverable": False
            }

        progress_file = self.get_progress_file(project_id)
        project_dir = self.get_project_dir(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)

        fd = None
        lock_file = None
        try:
            fd, lock_file = self.acquire_lock(project_id)

            auto_initialized = False
            if progress_file.exists():
                with open(progress_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                auto_initialized = True
                data = {
                    "project_id": project_id,
                    "created_at": datetime.now().isoformat(),
                    "stage_history": [{
                        "stage": stage,
                        "status": "in_progress",
                        "started_at": datetime.now().isoformat()
                    }],
                    "current_stage": stage,
                    "status": "in_progress",
                    "resume_from": stage,
                    "artifacts": []
                }

            if "artifacts" not in data:
                data["artifacts"] = []
            if "stage_history" not in data:
                data["stage_history"] = []
            if stage and not any(s.get("stage") == stage for s in data["stage_history"]):
                data["stage_history"].append({
                    "stage": stage,
                    "status": "in_progress",
                    "started_at": datetime.now().isoformat()
                })
            if stage and not data.get("current_stage"):
                data["current_stage"] = stage
                data["resume_from"] = stage

            # 添加产物记录
            artifact = {
                "type": artifact_type,
                "path": path,
                "label": label,
                "stage": stage,
                "created_at": datetime.now().isoformat()
            }
            data["artifacts"].append(artifact)
            data["updated_at"] = datetime.now().isoformat()

            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            return {
                "success": True,
                "artifact": artifact,
                "auto_initialized": auto_initialized
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "recoverable": True
            }
        finally:
            if fd is not None and lock_file is not None:
                self.release_lock(fd, lock_file)

    def freeze_outline(self, project_id: str, outline_path: str) -> Dict[str, Any]:
        """冻结大纲：只校验、不自动修复或回写，再计算 SHA-256 哈希"""
        outline_file = Path(outline_path)

        # 检查大纲文件是否存在
        if not outline_file.exists():
            return {
                "success": False,
                "error": f"Outline file not found: {outline_path}",
                "recoverable": False
            }

        # 冻结前只做 validate，不做 --fix；缺省字段应在用户确认前显式补齐。
        # 不管 outline_ops 是否可用，均记录结果；不可用时仅警告，不阻断冻结。
        validate_warnings: list = []
        if _OUTLINE_OPS_AVAILABLE:
            try:
                data_for_validate = _read_outline(outline_file)
                errors, warnings, _was_fixed = _validate_outline(data_for_validate, fix=False)
                if errors:
                    # 有硬错误 → 拒绝冻结
                    return {
                        "success": False,
                        "error": "outline validate 失败，冻结中止。请修复以下错误后重试：\n"
                                 + "\n".join(errors),
                        "validate_errors": errors,
                        "validate_warnings": warnings,
                        "recoverable": True
                    }
                validate_warnings.extend(warnings)
            except Exception as e:
                validate_warnings.append(f"outline validate 异常（非阻断）：{e}")
        else:
            validate_warnings.append("outline_ops 不可用，跳过 validate（建议检查 tools/outline_ops.py）")
        # ── 校验结束 ─────────────────────────────────────────────────────────

        # 计算 SHA-256 哈希（修复风险 D：归一化 CRLF 为 LF，
        # 避免 Windows 编辑器保存后 hash 与 WSL/Linux 写入的不同）
        try:
            with open(outline_file, 'rb') as f:
                content_bytes = f.read().replace(b'\r\n', b'\n')
                outline_hash = hashlib.sha256(content_bytes).hexdigest()
        except Exception as e:
            return {
                "success": False,
                "error": f"Failed to read outline file: {str(e)}",
                "recoverable": False
            }

        # 生成 UTC 时间戳
        outline_frozen_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # 写入进度文件
        progress_file = self.get_progress_file(project_id)
        project_dir = self.get_project_dir(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)

        fd = None
        lock_file = None
        try:
            fd, lock_file = self.acquire_lock(project_id)

            # 读取现有数据或创建新数据
            if progress_file.exists():
                with open(progress_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                data = {
                    "project_id": project_id,
                    "created_at": datetime.now().isoformat(),
                    "stage_history": [],
                    "artifacts": []
                }

            # 确保 outline stage 存在
            if "stage_history" not in data:
                data["stage_history"] = []

            outline_stage = next((s for s in data["stage_history"] if s["stage"] == "outline"), None)
            if not outline_stage:
                outline_stage = {
                    "stage": "outline",
                    "status": "frozen",
                    "started_at": datetime.now().isoformat()
                }
                data["stage_history"].append(outline_stage)
            else:
                outline_stage["status"] = "frozen"

            # 添加冻结信息
            outline_stage["outline_frozen_at"] = outline_frozen_at
            outline_stage["outline_hash"] = outline_hash

            data["updated_at"] = datetime.now().isoformat()

            # 写入文件
            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            result = {
                "success": True,
                "project_id": project_id,
                "outline_frozen_at": outline_frozen_at,
                "outline_hash": outline_hash
            }
            if validate_warnings:
                result["validate_warnings"] = validate_warnings
            return result
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "recoverable": False
            }
        finally:
            if fd is not None and lock_file is not None:
                self.release_lock(fd, lock_file)

    def verify_outline_frozen(self, project_id: str, outline_path: str) -> Dict[str, Any]:
        """验证大纲是否在冻结后被修改"""
        outline_file = Path(outline_path)

        # 检查大纲文件是否存在
        if not outline_file.exists():
            return {
                "success": False,
                "status": "OUTLINE_FILE_NOT_FOUND",
                "message": f"Outline file not found: {outline_path}",
                "exit_code": 3
            }

        # 读取进度文件
        progress_file = self.get_progress_file(project_id)
        if not progress_file.exists():
            return {
                "success": False,
                "status": "OUTLINE_NOT_FROZEN",
                "message": "OUTLINE_NOT_FROZEN: outline.outline_hash not found",
                "exit_code": 2
            }

        try:
            with open(progress_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            return {
                "success": False,
                "status": "PROGRESS_FILE_ERROR",
                "message": f"Failed to read progress file: {str(e)}",
                "exit_code": 3
            }

        # 查找 outline stage 的冻结记录
        outline_stage = next((s for s in data.get("stage_history", []) if s.get("stage") == "outline"), None)

        if not outline_stage or "outline_hash" not in outline_stage:
            return {
                "success": False,
                "status": "OUTLINE_NOT_FROZEN",
                "message": "OUTLINE_NOT_FROZEN: outline.outline_hash not found",
                "exit_code": 2
            }

        stored_hash = outline_stage["outline_hash"]

        # 计算当前大纲的哈希（与 freeze_outline 对齐：归一化 CRLF 为 LF）
        try:
            with open(outline_file, 'rb') as f:
                content_bytes = f.read().replace(b'\r\n', b'\n')
                current_hash = hashlib.sha256(content_bytes).hexdigest()
        except Exception as e:
            return {
                "success": False,
                "status": "OUTLINE_READ_ERROR",
                "message": f"Failed to read outline file: {str(e)}",
                "exit_code": 3
            }

        # 比较哈希
        if current_hash == stored_hash:
            return {
                "success": True,
                "status": "OUTLINE_FROZEN_OK",
                "message": "OUTLINE_FROZEN_OK",
                "exit_code": 0
            }
        else:
            return {
                "success": False,
                "status": "OUTLINE_FROZEN_MISMATCH",
                "message": "OUTLINE_FROZEN_MISMATCH: outline was modified after freeze",
                "exit_code": 1
            }

    def mark_prose_started(self, project_id: str, prose_file: str) -> Dict[str, Any]:
        """记录 prose workflow 启动状态。

        该记录只作为 workflow_run 状态锚点，不作为安全证明；后续仍需结合
        outline、章节引用文件和 sub-agent task 记录做综合验收。
        """
        if not project_id or not project_id.strip():
            return {
                "success": False,
                "status": "PROSE_MARK_FAILED",
                "error": "project_id is required for mark-prose-started",
                "recoverable": True
            }

        progress_file = self.get_progress_file(project_id)
        project_dir = self.get_project_dir(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)

        run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6]
        started_at = datetime.now(timezone.utc).isoformat()

        fd = None
        lock_file = None
        try:
            fd, lock_file = self.acquire_lock(project_id)

            if progress_file.exists():
                try:
                    with open(progress_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            else:
                data = {
                    "project_id": project_id,
                    "created_at": datetime.now().isoformat(),
                    "stage_history": [],
                    "artifacts": []
                }

            data["project_id"] = project_id
            data.setdefault("stage_history", [])
            data.setdefault("artifacts", [])
            data["workflow_run"] = {
                "prose_file": prose_file,
                "run_id": run_id,
                "started_at": started_at,
                "project_id": project_id
            }
            data["updated_at"] = datetime.now().isoformat()

            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            return {
                "success": True,
                "status": "PROSE_STARTED_OK",
                "project_id": project_id,
                "run_id": run_id,
                "prose_file": prose_file,
                "started_at": started_at
            }
        except Exception as e:
            return {
                "success": False,
                "status": "PROSE_MARK_FAILED",
                "error": str(e),
                "recoverable": False
            }
        finally:
            if fd is not None and lock_file is not None:
                self.release_lock(fd, lock_file)

    def log_manifest(self, project_id: str, subagent_label: str, run_id: str,
                      child_session_key: str, output_path: str,
                      delivery_status: str = "pending") -> Dict[str, Any]:
        """写入 artifacts/subagent_manifests/<subagent_label>.md 记录子 Agent 的追踪信息。

        每次 spawn 后立即调用，确保主控可以在 delivery 超时时恢复。
        delivery_status 枚举：pending / completed / completed_with_delivery_warning / failed
        """
        if not project_id or not project_id.strip():
            return {"success": False, "error": "project_id is required", "recoverable": True}
        if not subagent_label or not subagent_label.strip():
            return {"success": False, "error": "subagent_label is required", "recoverable": True}
        if not run_id or not run_id.strip():
            return {"success": False, "error": "run_id is required", "recoverable": True}
        if not child_session_key or not child_session_key.strip():
            return {"success": False, "error": "child_session_key is required", "recoverable": True}

        manifest_dir = self.get_project_dir(project_id) / "artifacts" / "subagent_manifests"
        manifest_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = manifest_dir / f"{subagent_label}.md"

        now = datetime.now().isoformat()
        lines = [
            f"# Subagent Manifest: {subagent_label}",
            "",
            f"- **label**: {subagent_label}",
            f"- **run_id**: {run_id}",
            f"- **child_session_key**: {child_session_key}",
            f"- **output_path**: {output_path}",
            f"- **delivery_status**: {delivery_status}",
            f"- **recorded_at**: {now}",
        ]
        try:
            manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return {
                "success": True,
                "manifest_path": str(manifest_path),
                "subagent_label": subagent_label,
                "recorded_at": now,
            }
        except Exception as e:
            return {"success": False, "error": str(e), "recoverable": False}

    def verify_prose_started(self, project_id: str, expect_prose_file: str = "") -> Dict[str, Any]:
        """检查 progress.json 中是否已有匹配的 prose workflow_run 记录。"""
        if not project_id or not project_id.strip():
            return {
                "success": False,
                "status": "PROSE_NOT_STARTED",
                "message": "PROSE_NOT_STARTED: project_id 为空，无法检查 prose 启动状态",
                "exit_code": 2
            }

        data = self.read(project_id)
        if not data.get("success"):
            return {
                "success": False,
                "status": "PROGRESS_FILE_ERROR",
                "message": data.get("error", "Failed to read progress file"),
                "exit_code": 3
            }
        if not data.get("exists") or "workflow_run" not in data:
            return {
                "success": False,
                "status": "PROSE_NOT_STARTED",
                "message": "PROSE_NOT_STARTED: progress.json 中无 workflow_run 字段，prose 未记录启动",
                "exit_code": 2
            }

        workflow_run = data.get("workflow_run") or {}
        actual_prose_file = workflow_run.get("prose_file", "")
        normalized_actual = actual_prose_file.replace("\\", "/")
        normalized_expected = expect_prose_file.replace("\\", "/")
        if expect_prose_file and normalized_actual != normalized_expected:
            return {
                "success": False,
                "status": "PROSE_NOT_STARTED",
                "message": (
                    "PROSE_NOT_STARTED: workflow_run.prose_file mismatch; "
                    f"expected {expect_prose_file}, actual {actual_prose_file}"
                ),
                "project_id": project_id,
                "expected_prose_file": expect_prose_file,
                "prose_file": actual_prose_file,
                "run_id": workflow_run.get("run_id", ""),
                "started_at": workflow_run.get("started_at", ""),
                "exit_code": 2
            }
        return {
            "success": True,
            "status": "PROSE_STARTED_OK",
            "message": "PROSE_STARTED_OK",
            "project_id": project_id,
            "run_id": workflow_run.get("run_id", ""),
            "prose_file": actual_prose_file,
            "expected_prose_file": expect_prose_file,
            "started_at": workflow_run.get("started_at", ""),
            "exit_code": 0
        }


def main():
    parser = argparse.ArgumentParser(description='进度管理脚本')
    subparsers = parser.add_subparsers(dest='command', help='子命令')

    # read 子命令
    read_parser = subparsers.add_parser('read', help='读取进度')
    read_parser.add_argument('--project', required=True, help='项目ID')

    # write 子命令
    write_parser = subparsers.add_parser('write', help='写入进度')
    write_parser.add_argument('--project', required=True, help='项目ID')
    write_parser.add_argument('--project-name', help='项目名称')
    write_parser.add_argument('--stage', help='当前阶段')
    write_parser.add_argument('--substage', help='当前子阶段')
    write_parser.add_argument(
        '--user-role',
        choices=['undergraduate', 'master', 'phd', 'default'],
        default=None,
        help='用户身份（开题报告等分级），写入 .progress.json 顶层字段 user_role'
    )
    write_parser.add_argument('--status', help='状态')
    write_parser.add_argument('--context', help='上下文（JSON字符串）')

    # log_artifact 子命令
    artifact_parser = subparsers.add_parser('log_artifact', help='登记产物')
    artifact_parser.add_argument('--project', required=True, help='项目ID')
    artifact_parser.add_argument('--type', required=True, help='产物类型')
    artifact_parser.add_argument('--path', required=True, help='产物路径')
    artifact_parser.add_argument('--label', required=True, help='产物标签')
    artifact_parser.add_argument('--stage', required=True, help='所属阶段')

    # freeze-outline 子命令
    freeze_parser = subparsers.add_parser('freeze-outline', help='冻结大纲：计算哈希并记录时间戳')
    freeze_parser.add_argument('--project', required=True, help='项目ID')
    freeze_parser.add_argument('--outline-path', required=True, help='outline.json 文件路径')

    # verify-outline-frozen 子命令
    verify_parser = subparsers.add_parser('verify-outline-frozen', help='验证大纲是否在冻结后被修改')
    verify_parser.add_argument('--project', required=True, help='项目ID')
    verify_parser.add_argument('--outline-path', required=True, help='outline.json 文件路径')

    # mark-prose-started 子命令
    mark_prose_parser = subparsers.add_parser('mark-prose-started', help='记录 prose workflow 启动状态')
    mark_prose_parser.add_argument('--project', required=True, help='项目ID')
    mark_prose_parser.add_argument('--prose-file', required=True, help='prose workflow 文件路径')

    # verify-prose-started 子命令
    verify_prose_parser = subparsers.add_parser('verify-prose-started', help='检查 prose workflow 是否已记录启动')
    verify_prose_parser.add_argument('--project', required=True, help='项目ID')
    verify_prose_parser.add_argument('--expect-prose-file', default='', help='期望的 prose workflow 文件路径')

    # log-manifest 子命令
    manifest_parser = subparsers.add_parser('log-manifest', help='记录 subagent manifest（spawn 后立即调用）')
    manifest_parser.add_argument('--project', required=True, help='项目ID')
    manifest_parser.add_argument('--label', required=True, help='subagent label，如 chapter-1-search')
    manifest_parser.add_argument('--run-id', required=True, help='spawn 返回的 run_id 或 session_id')
    manifest_parser.add_argument('--child-session-key', required=True, help='spawn 返回的 childSessionKey')
    manifest_parser.add_argument('--output-path', required=True, help='subagent 预期写入的结果文件路径')
    manifest_parser.add_argument('--delivery-status', default='pending',
                                 choices=['pending', 'completed', 'completed_with_delivery_warning', 'failed'],
                                 help='delivery 状态（默认 pending）')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    manager = ProgressManager()

    if args.command == 'read':
        result = manager.read(args.project)
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.command == 'write':
        context = None
        if args.context:
            try:
                context = json.loads(args.context)
            except json.JSONDecodeError:
                print(json.dumps({
                    "success": False,
                    "error": "Invalid JSON in --context",
                    "recoverable": True
                }, ensure_ascii=False))
                sys.exit(1)

        result = manager.write(
            project_id=args.project,
            project_name=args.project_name,
            stage=args.stage,
            substage=args.substage,
            status=args.status,
            context=context
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.command == 'log_artifact':
        result = manager.log_artifact(
            project_id=args.project,
            artifact_type=args.type,
            path=args.path,
            label=args.label,
            stage=args.stage
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))

    elif args.command == 'freeze-outline':
        result = manager.freeze_outline(
            project_id=args.project,
            outline_path=args.outline_path
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result.get("success"):
            sys.exit(1)

    elif args.command == 'verify-outline-frozen':
        result = manager.verify_outline_frozen(
            project_id=args.project,
            outline_path=args.outline_path
        )
        # 直接打印状态字符串，便于脚本消费
        print(result.get("message", ""))
        sys.exit(result.get("exit_code", 1))

    elif args.command == 'mark-prose-started':
        result = manager.mark_prose_started(
            project_id=args.project,
            prose_file=args.prose_file
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result.get("success"):
            sys.exit(1)

    elif args.command == 'verify-prose-started':
        result = manager.verify_prose_started(
            project_id=args.project,
            expect_prose_file=args.expect_prose_file
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(result.get("exit_code", 1))

    elif args.command == 'log-manifest':
        result = manager.log_manifest(
            project_id=args.project,
            subagent_label=args.label,
            run_id=args.run_id,
            child_session_key=args.child_session_key,
            output_path=args.output_path,
            delivery_status=args.delivery_status,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not result.get('success'):
            sys.exit(1)


if __name__ == '__main__':
    main()
