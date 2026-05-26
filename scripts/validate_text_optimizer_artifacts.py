#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
text-optimizer 产物校验工具

强制约束：text-optimizer 必须调用 cloud_sdk.py，不能自己虚构结果。
核心检查：所有产物必须包含 session_id（SDK 返回的 trace id）。

用法：
    python scripts/validate_text_optimizer_artifacts.py <project_dir>
    python scripts/validate_text_optimizer_artifacts.py ~/.research-assistant/projects/proj001

退出码：
    0 - 所有产物合规
    1 - 发现不合规产物
    2 - 参数错误或文件读取失败
"""

import sys
import re
from pathlib import Path
from typing import List, Tuple, Optional

# Windows 编码兼容
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass


# 硬编码 schema（避免依赖 yaml 模块）
ARTIFACT_SCHEMAS = {
    'aigc_report': {
        'file_pattern': 'review/aigc_report*.md',
        'required_fields': ['session_id', 'report_id', 'html_url', 'pdf_url', 'request_id', 'timestamp'],
    },
    'deaigc_file_candidate': {
        'file_pattern': 'artifacts/deaigc_candidates/index.md',
        'required_fields': ['session_id', 'object_url', 'candidate_path', 'request_id', 'timestamp'],
    },
    'deaigc_paragraph_candidate': {
        'file_pattern': 'artifacts/deaigc_candidates/paragraph_r*.md',
        'required_fields': ['session_id', 'original_content', 'candidate_content', 'request_id', 'timestamp'],
    },
    'dedup_candidate': {
        'file_pattern': 'artifacts/dedup_candidates/candidate_r*.md',
        'required_fields': ['session_id', 'paper_part', 'similar_text', 'candidate_content', 'request_id', 'timestamp'],
    },
}


class ArtifactValidator:
    def __init__(self):
        self.schema = ARTIFACT_SCHEMAS

    def validate_project(self, project_dir: Path) -> Tuple[bool, List[str]]:
        """
        校验项目目录下所有 text-optimizer 产物

        Returns:
            (all_valid, errors)
        """
        errors = []

        # 检查 4 类产物
        validators = [
            ('aigc_report', self._validate_aigc_report),
            ('deaigc_file_candidate', self._validate_deaigc_file_candidate),
            ('deaigc_paragraph_candidate', self._validate_deaigc_paragraph_candidate),
            ('dedup_candidate', self._validate_dedup_candidate),
        ]

        for artifact_type, validator_fn in validators:
            artifact_errors = validator_fn(project_dir, artifact_type)
            errors.extend(artifact_errors)

        return len(errors) == 0, errors

    def _find_files(self, project_dir: Path, pattern: str) -> List[Path]:
        """根据 file_pattern 查找文件"""
        # pattern 如 "review/aigc_report*.md"
        parts = pattern.split('/')
        if len(parts) == 2:
            subdir, file_glob = parts
            search_dir = project_dir / subdir
            if not search_dir.exists():
                return []
            return list(search_dir.glob(file_glob))
        else:
            # 复杂路径，直接用 rglob
            return list(project_dir.rglob(pattern.split('/')[-1]))

    def _validate_aigc_report(self, project_dir: Path, artifact_type: str) -> List[str]:
        """校验 AIGC 检测报告"""
        schema = self.schema[artifact_type]
        pattern = schema['file_pattern']
        files = self._find_files(project_dir, pattern)

        if not files:
            # 没有产物不算错（可能用户还没跑过）
            return []

        errors = []
        for file_path in files:
            file_errors = self._validate_markdown_fields(
                file_path, schema['required_fields'], artifact_type
            )
            errors.extend(file_errors)

        return errors

    def _validate_deaigc_file_candidate(self, project_dir: Path, artifact_type: str) -> List[str]:
        """校验整篇降 AIGC 候选索引"""
        schema = self.schema[artifact_type]
        pattern = schema['file_pattern']
        files = self._find_files(project_dir, pattern)

        if not files:
            return []

        errors = []
        for file_path in files:
            file_errors = self._validate_markdown_fields(
                file_path, schema['required_fields'], artifact_type
            )
            errors.extend(file_errors)

        return errors

    def _validate_deaigc_paragraph_candidate(self, project_dir: Path, artifact_type: str) -> List[str]:
        """校验段落降 AIGC 候选"""
        schema = self.schema[artifact_type]
        pattern = schema['file_pattern']
        files = self._find_files(project_dir, pattern)

        if not files:
            return []

        errors = []
        for file_path in files:
            file_errors = self._validate_markdown_fields(
                file_path, schema['required_fields'], artifact_type
            )
            errors.extend(file_errors)

        return errors

    def _validate_dedup_candidate(self, project_dir: Path, artifact_type: str) -> List[str]:
        """校验段落降重候选"""
        schema = self.schema[artifact_type]
        pattern = schema['file_pattern']
        files = self._find_files(project_dir, pattern)

        if not files:
            return []

        errors = []
        for file_path in files:
            file_errors = self._validate_markdown_fields(
                file_path, schema['required_fields'], artifact_type
            )
            errors.extend(file_errors)

        return errors

    def _validate_markdown_fields(
        self, file_path: Path, required_fields: List[str], artifact_type: str
    ) -> List[str]:
        """
        校验 Markdown 文件是否包含必需字段

        假设产物格式：
        ```
        # 标题

        **session_id**: abc123...
        **request_id**: req_001
        **timestamp**: 2026-05-12T10:30:00

        ## 原文
        ...
        ```
        """
        try:
            content = file_path.read_text(encoding='utf-8')
        except Exception as e:
            return [f"{file_path}: Read failed - {e}"]

        errors = []
        session_id_pattern = re.compile(r'^[a-f0-9]{32}$')

        for field_name in required_fields:
            value = self._extract_field_from_markdown(content, field_name)

            if value is None:
                errors.append(
                    f"{file_path.name}: "
                    f"Missing required field '{field_name}' (type={artifact_type})"
                )
                continue

            # session_id 格式校验（32 位 hex）
            if field_name == 'session_id' and not session_id_pattern.match(value):
                errors.append(
                    f"{file_path.name}: "
                    f"Invalid session_id format (expected 32-char hex), actual={value}"
                )

        return errors

    def _extract_field_from_markdown(self, content: str, field_name: str) -> Optional[str]:
        """从 Markdown 正文提取字段（支持加粗格式）"""
        # 匹配 **field_name**: value 或 **field_name:** value
        patterns = [
            rf'\*\*{re.escape(field_name)}\*\*:\s*(.+?)(?:\n|$)',
            rf'\*\*{re.escape(field_name)}:\*\*\s*(.+?)(?:\n|$)',
            rf'{re.escape(field_name)}:\s*(.+?)(?:\n|$)',
        ]

        for pattern in patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                return match.group(1).strip()

        return None


def main():
    if len(sys.argv) != 2:
        print("Usage: python scripts/validate_text_optimizer_artifacts.py <project_dir>", file=sys.stderr)
        print("Example: python scripts/validate_text_optimizer_artifacts.py ~/.research-assistant/projects/proj001", file=sys.stderr)
        sys.exit(2)

    project_dir = Path(sys.argv[1]).expanduser().resolve()

    if not project_dir.exists():
        print(f"Error: Project directory not found: {project_dir}", file=sys.stderr)
        sys.exit(2)

    validator = ArtifactValidator()
    all_valid, errors = validator.validate_project(project_dir)

    if all_valid:
        print(f"[PASS] All text-optimizer artifacts compliant: {project_dir}")
        sys.exit(0)
    else:
        print(f"[FAIL] Found {len(errors)} non-compliant artifacts:\n", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        print("\nTip: Missing session_id means Skill didn't call cloud_sdk.py, fabricated results", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
