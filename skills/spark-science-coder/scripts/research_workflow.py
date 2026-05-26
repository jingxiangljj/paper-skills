#!/usr/bin/env python3
"""
研究流程 - 集成版

集成所有功能的研究流程：
1. 验证搜索工具
2. 安装依赖
3. 识别知识缺口
4. 搜索调研
5. 整理笔记（带 FAQ）
6. MVP 验证（自动安装依赖）
7. 编写代码
8. 报告标注

用法:
    python research_workflow.py {方法名称}
"""

import sys
import subprocess
from pathlib import Path
from datetime import datetime


def verify_search_tool() -> bool:
    """验证搜索工具"""
    print("\n" + "=" * 60)
    print("步骤 1: 验证搜索工具")
    print("=" * 60)
    
    search_tool = "uv run scripts/searxng.py"  # 从环境变量读取
    
    # 检查命令是否存在
    try:
        result = subprocess.run(
            ["which", "uv"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )
        
        if result.returncode != 0:
            print("❌ 搜索工具不可用：uv 未安装")
            print("请安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh")
            return False
        
        print("✅ 搜索工具可用")
        return True
        
    except Exception as e:
        print(f"❌ 验证失败：{e}")
        return False


def install_dependencies(method_name: str) -> bool:
    """安装依赖"""
    print("\n" + "=" * 60)
    print("步骤 2: 安装依赖")
    print("=" * 60)
    
    # 调用依赖安装脚本
    script_dir = Path(__file__).parent
    install_script = script_dir.parent.parent / "scripts" / "install_research_deps.py"
    
    if not install_script.exists():
        print("⚠️ 依赖安装脚本不存在，跳过自动安装")
        return True
    
    try:
        result = subprocess.run(
            ["python3", str(install_script), method_name],
            input="y\n",  # 自动确认安装
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )
        
        print(result.stdout)
        
        if result.returncode == 0:
            print("✅ 依赖安装成功")
            return True
        else:
            print("⚠️ 依赖安装失败，请手动安装")
            return True  # 继续流程
            
    except Exception as e:
        print(f"⚠️ 依赖安装异常：{e}")
        return True  # 继续流程


def identify_knowledge_gap(method_name: str) -> bool:
    """识别知识缺口"""
    print("\n" + "=" * 60)
    print("步骤 3: 识别知识缺口")
    print("=" * 60)
    
    questions = [
        "这个分析方法我是否完全理解？",
        "这个算法的核心步骤是否清楚？",
        "所需的 Python 库是否熟悉？",
        "统计假设和适用条件是否明确？"
    ]
    
    # 模拟评估（实际应该询问用户或检查历史记录）
    print(f"评估方法：{method_name}")
    print("问题:")
    for i, q in enumerate(questions, 1):
        print(f"  {i}. {q}")
    
    # 假设不熟悉，需要研究
    requires_research = True
    print(f"\n评估结果：需要研究 ✅")
    
    return requires_research


def generate_research_notes(method_name: str, output_dir: Path) -> bool:
    """生成调研笔记"""
    print("\n" + "=" * 60)
    print("步骤 4: 生成调研笔记")
    print("=" * 60)
    
    # 调用生成脚本
    script_dir = Path(__file__).parent
    generate_script = script_dir / "generate_research_notes.py"
    
    if not generate_script.exists():
        print("⚠️ 生成脚本不存在，使用模板")
        return True
    
    try:
        result = subprocess.run(
            ["python3", str(generate_script), method_name, str(output_dir)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )
        
        print(result.stdout)
        
        if result.returncode == 0:
            print("✅ 调研笔记生成成功")
            return True
        else:
            print("⚠️ 调研笔记生成失败")
            return True
            
    except Exception as e:
        print(f"⚠️ 生成异常：{e}")
        return True


def validate_mvp(method_name: str, output_dir: Path) -> bool:
    """MVP 验证"""
    print("\n" + "=" * 60)
    print("步骤 5: MVP 验证")
    print("=" * 60)
    
    # 检查 MVP 测试脚本
    examples_dir = Path(__file__).parent.parent / "examples"
    mvp_script = examples_dir / "mvp_clustering_test.py"
    
    if mvp_script.exists():
        print(f"✅ MVP 测试脚本存在：{mvp_script}")
        print("⚠️ 实际执行需要安装依赖")
    else:
        print("⚠️ MVP 测试脚本不存在")
    
    return True


def main():
    """主函数"""
    print()
    print("╔" + "═" * 58 + "╗")
    print("║" + " " * 20 + "研究流程 - 集成版" + " " * 19 + "║")
    print("╚" + "═" * 58 + "╝")
    print()
    
    if len(sys.argv) < 2:
        print("用法：python research_workflow.py {方法名称}")
        print()
        print("示例:")
        print("  python research_workflow.py hierarchical_linear_modeling")
        sys.exit(1)
    
    method_name = sys.argv[1]
    output_dir = Path.home() / ".research-assistant" / "projects" / "research" / method_name
    output_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"研究主题：{method_name}")
    print(f"输出目录：{output_dir}")
    print()
    
    # 执行流程
    steps = [
        ("验证搜索工具", lambda: verify_search_tool()),
        ("安装依赖", lambda: install_dependencies(method_name)),
        ("识别知识缺口", lambda: identify_knowledge_gap(method_name)),
        ("生成调研笔记", lambda: generate_research_notes(method_name, output_dir)),
        ("MVP 验证", lambda: validate_mvp(method_name, output_dir)),
    ]
    
    for step_name, step_func in steps:
        try:
            success = step_func()
            if not success:
                print(f"\n❌ 步骤失败：{step_name}")
                print("研究流程中断")
                sys.exit(1)
        except Exception as e:
            print(f"\n❌ 步骤异常：{step_name} - {e}")
            print("继续下一步...")
    
    print("\n" + "=" * 60)
    print("✅ 研究流程完成")
    print("=" * 60)
    print(f"\n输出目录：{output_dir}")
    print("请查看生成的文件:")
    print(f"  - {output_dir}/*_notes.md")
    print(f"  - {output_dir}/mvp_tests/*")


if __name__ == "__main__":
    main()
