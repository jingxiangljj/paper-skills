#!/usr/bin/env python3
"""
研究笔记版本管理

演示如何管理研究笔记的版本。
"""

import os
import shutil
from pathlib import Path
from datetime import datetime


def create_versioned_research_dir(method_name: str) -> Path:
    """
    创建版本化研究目录
    
    参数：
        method_name: 方法名称
    
    返回：
        Path: 版本目录路径
    """
    base_dir = Path.home() / ".research-assistant" / "projects" / "research" / method_name
    
    # 生成版本号
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    version_num = get_next_version_number(base_dir)
    version_name = f"v{version_num}_{timestamp}"
    
    version_dir = base_dir / version_name
    
    # 创建目录
    version_dir.mkdir(parents=True, exist_ok=True)
    (version_dir / "mvp_tests").mkdir(exist_ok=True)
    (version_dir / "raw_search_results").mkdir(exist_ok=True)
    
    print(f"✅ 创建版本目录：{version_dir}")
    
    return version_dir


def get_next_version_number(base_dir: Path) -> int:
    """获取下一个版本号"""
    if not base_dir.exists():
        return 1
    
    existing_versions = []
    for d in base_dir.iterdir():
        if d.is_dir() and d.name.startswith("v"):
            try:
                version_num = int(d.name.split("_")[0][1:])
                existing_versions.append(version_num)
            except (ValueError, IndexError):
                pass
    
    return max(existing_versions, default=0) + 1


def create_symlink_to_latest(base_dir: Path):
    """创建指向最新版本的符号链接"""
    if not base_dir.exists():
        return
    
    # 找到最新版本
    versions = []
    for d in base_dir.iterdir():
        if d.is_dir() and d.name.startswith("v"):
            versions.append((d.name, d.stat().st_mtime))
    
    if not versions:
        return
    
    latest = max(versions, key=lambda x: x[1])[0]
    latest_dir = base_dir / latest
    
    # 创建/更新符号链接
    latest_link = base_dir / "latest"
    
    if latest_link.exists() or latest_link.is_symlink():
        latest_link.unlink()
    
    latest_link.symlink_to(latest_dir)
    print(f"✅ 创建符号链接：latest -> {latest}")


def save_research_notes(version_dir: Path, notes_content: str, filename: str = "notes.md"):
    """保存调研笔记到版本目录"""
    notes_file = version_dir / filename
    
    with open(notes_file, 'w', encoding='utf-8') as f:
        f.write(notes_content)
    
    print(f"✅ 保存调研笔记：{notes_file}")


def save_mvp_test(version_dir: Path, mvp_code: str, filename: str = "mvp_test.py"):
    """保存 MVP 测试代码到版本目录"""
    mvp_file = version_dir / "mvp_tests" / filename
    
    with open(mvp_file, 'w', encoding='utf-8') as f:
        f.write(mvp_code)
    
    print(f"✅ 保存 MVP 测试：{mvp_file}")


def create_changelog(base_dir: Path, version: str, changes: list):
    """
    创建变更日志
    
    参数：
        base_dir: 研究目录
        version: 版本号
        changes: 变更列表
    """
    changelog_file = base_dir / "CHANGELOG.md"
    
    # 读取现有变更日志
    existing_content = ""
    if changelog_file.exists():
        with open(changelog_file, 'r', encoding='utf-8') as f:
            existing_content = f.read()
    
    # 创建新版本记录
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    new_entry = f"""## {version} - {timestamp}
"""
    for change in changes:
        new_entry += f"- {change}\n"
    new_entry += "\n"
    
    # 写入变更日志
    with open(changelog_file, 'w', encoding='utf-8') as f:
        f.write(new_entry + existing_content)
    
    print(f"✅ 更新变更日志：{changelog_file}")


def compare_versions(version1: Path, version2: Path) -> dict:
    """
    比较两个版本的差异
    
    参数：
        version1: 版本 1 目录
        version2: 版本 2 目录
    
    返回：
        dict: 差异信息
    """
    import difflib
    
    differences = {
        "added_files": [],
        "removed_files": [],
        "modified_files": [],
        "unchanged_files": []
    }
    
    # 获取文件列表
    files1 = set(f.relative_to(version1) for f in version1.rglob("*") if f.is_file())
    files2 = set(f.relative_to(version2) for f in version2.rglob("*") if f.is_file())
    
    differences["added_files"] = list(files2 - files1)
    differences["removed_files"] = list(files1 - files2)
    
    # 比较共同文件
    common_files = files1 & files2
    for file in common_files:
        file1 = version1 / file
        file2 = version2 / file
        
        with open(file1, 'r', encoding='utf-8') as f:
            content1 = f.read()
        with open(file2, 'r', encoding='utf-8') as f:
            content2 = f.read()
        
        if content1 == content2:
            differences["unchanged_files"].append(file)
        else:
            differences["modified_files"].append(file)
            
            # 生成 diff
            diff = difflib.unified_diff(
                content1.splitlines(),
                content2.splitlines(),
                fromfile=str(file1),
                tofile=str(file2),
                lineterm=""
            )
            print(f"\n差异：{file}")
            print("\n".join(diff))
    
    return differences


def test_version_control():
    """测试版本管理功能"""
    print("=" * 60)
    print("测试：研究笔记版本管理")
    print("=" * 60)
    print()
    
    method_name = "test_hierarchical_linear_modeling"
    
    # 创建版本 1
    print("【创建版本 1】")
    version1_dir = create_versioned_research_dir(method_name)
    
    notes_v1 = """# 调研笔记：HLM

## 核心概念
- 定义：分层线性模型

## Python 实现
```python
from statsmodels import MixedLM
```
"""
    save_research_notes(version1_dir, notes_v1)
    
    mvp_v1 = """# MVP 测试
print("Version 1")
"""
    save_mvp_test(version1_dir, mvp_v1)
    
    create_symlink_to_latest(version1_dir.parent)
    
    print()
    
    # 创建变更日志
    create_changelog(
        version1_dir.parent,
        "v1",
        [
            "初始版本",
            "添加 HLM 调研笔记",
            "添加 MVP 测试代码"
        ]
    )
    
    print()
    print()
    print("【创建版本 2】")
    version2_dir = create_versioned_research_dir(method_name)
    
    notes_v2 = """# 调研笔记：HLM

## 核心概念
- 定义：分层线性模型，用于分析嵌套数据
- 统计假设：正态性、方差齐性

## Python 实现
```python
from statsmodels.regression.mixed_linear_model import MixedLM
model = MixedLM(y, X, groups=groups)
```

## 常见问题
- Q: 如何处理缺失值？
- A: 使用多重插补
"""
    save_research_notes(version2_dir, notes_v2)
    
    mvp_v2 = """# MVP 测试
print("Version 2 - Improved")

def validate():
    pass
"""
    save_mvp_test(version2_dir, mvp_v2)
    
    create_symlink_to_latest(version2_dir.parent)
    
    print()
    
    # 创建变更日志
    create_changelog(
        version2_dir.parent,
        "v2",
        [
            "完善核心概念描述",
            "添加统计假设",
            "添加完整代码示例",
            "新增常见问题章节",
            "改进 MVP 测试代码"
        ]
    )
    
    print()
    print()
    print("=" * 60)
    print("✅ 版本管理测试完成")
    print("=" * 60)
    print()
    print(f"版本 1: {version1_dir}")
    print(f"版本 2: {version2_dir}")
    print(f"最新版本：{version2_dir.parent}/latest -> {version2_dir.name}")


if __name__ == "__main__":
    test_version_control()
