#!/usr/bin/env python3
"""
搜索工具验证脚本

验证 RESEARCH_SEARCH_TOOL 环境变量配置是否正确，搜索工具是否可用。

用法:
    python verify_search_tool.py
    
返回:
    0: 验证通过
    1: 验证失败
"""

import os
import sys
import subprocess
import json
from pathlib import Path


def get_search_tool() -> str:
    """获取搜索工具配置"""
    return os.environ.get("RESEARCH_SEARCH_TOOL", "uv run scripts/searxng.py")


def check_command_exists(cmd: str) -> bool:
    """检查命令是否存在"""
    try:
        # 提取命令的第一部分（如 "uv" 或 "python"）
        base_cmd = cmd.split()[0]
        
        result = subprocess.run(
            ["which", base_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )
        
        return result.returncode == 0
    except Exception:
        return False


def test_search(search_tool: str, query: str = "test", count: int = 1) -> dict:
    """
    测试搜索功能
    
    返回:
        dict: {success: bool, results: list, error: str}
    """
    try:
        # 构建搜索命令
        cmd = search_tool.split() + ["search", query, "-n", str(count), "--format", "json"]
        
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=30
        )
        
        if result.returncode != 0:
            return {
                "success": False,
                "results": [],
                "error": result.stderr
            }
        
        # 解析 JSON 结果
        try:
            search_results = json.loads(result.stdout)
            return {
                "success": True,
                "results": search_results,
                "error": ""
            }
        except json.JSONDecodeError:
            return {
                "success": False,
                "results": [],
                "error": "搜索结果不是有效的 JSON 格式"
            }
    
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "results": [],
            "error": "搜索超时（30 秒）"
        }
    except FileNotFoundError:
        return {
            "success": False,
            "results": [],
            "error": f"命令不存在：{search_tool}"
        }
    except Exception as e:
        return {
            "success": False,
            "results": [],
            "error": str(e)
        }


def verify_search_tool() -> bool:
    """
    验证搜索工具
    
    返回:
        bool: 验证是否通过
    """
    
    print("=" * 60)
    print("搜索工具验证")
    print("=" * 60)
    print()
    
    # 获取配置
    search_tool = get_search_tool()
    print(f"搜索工具配置：{search_tool}")
    print()
    
    # 步骤 1：检查命令是否存在
    print("步骤 1: 检查命令是否存在...")
    base_cmd = search_tool.split()[0]
    
    if not check_command_exists(search_tool):
        print(f"❌ 命令不存在：{base_cmd}")
        print()
        print("请检查:")
        print(f"1. 是否正确安装：pip install {base_cmd}")
        print(f"2. 是否在 PATH 中：which {base_cmd}")
        return False
    
    print(f"✅ 命令存在：{base_cmd}")
    print()
    
    # 步骤 2：测试搜索功能
    print("步骤 2: 测试搜索功能...")
    print("搜索查询：test")
    print()
    
    result = test_search(search_tool, "test", 1)
    
    if not result["success"]:
        print("❌ 搜索失败")
        print(f"错误信息：{result['error']}")
        print()
        print("请检查:")
        print("1. 搜索工具是否正确配置")
        print("2. 网络连接是否正常")
        print("3. SearXNG 实例是否运行（如使用 SearXNG）")
        
        # 提供降级方案
        print()
        print("降级方案:")
        print("1. 使用手动搜索（复制搜索关键词到浏览器）")
        print("2. 配置其他搜索工具:")
        print("   export RESEARCH_SEARCH_TOOL=\"curl -X POST {api_endpoint}\"")
        
        return False
    
    print("✅ 搜索成功")
    print()
    
    # 显示搜索结果示例
    if result["results"]:
        print("搜索结果示例:")
        first_result = result["results"][0] if result["results"] else {}
        print(f"  标题：{first_result.get('title', 'N/A')}")
        print(f"  链接：{first_result.get('url', 'N/A')}")
        print(f"  来源：{first_result.get('engine', 'N/A')}")
        print()
    
    # 步骤 3：验证结果格式
    print("步骤 3: 验证结果格式...")
    
    required_fields = ["title", "url"]
    if result["results"]:
        first_result = result["results"][0]
        missing_fields = [f for f in required_fields if f not in first_result]
        
        if missing_fields:
            print(f"⚠️ 结果缺少字段：{', '.join(missing_fields)}")
            print("搜索工具可能不完全兼容，但可以尝试使用")
        else:
            print("✅ 结果格式正确")
    else:
        print("⚠️ 搜索结果为空")
    
    print()
    print("=" * 60)
    print("✅ 搜索工具验证通过")
    print("=" * 60)
    
    return True


def print_config_guide():
    """打印配置指南"""
    
    print()
    print("配置指南:")
    print()
    print("1. 使用 SearXNG（推荐）:")
    print("   export RESEARCH_SEARCH_TOOL=\"uv run scripts/searxng.py\"")
    print("   export SEARXNG_URL=\"http://localhost:8080\"")
    print()
    print("2. 使用 Bing API:")
    print("   export RESEARCH_SEARCH_TOOL=\"python scripts/bing_search.py\"")
    print("   export BING_API_KEY=\"your_api_key\"")
    print()
    print("3. 使用自定义 API:")
    print("   export RESEARCH_SEARCH_TOOL=\"curl -X POST {api_endpoint}\"")
    print()
    print("4. 手动搜索（降级方案）:")
    print("   复制搜索关键词到浏览器手动搜索")
    print()


def main():
    """主函数"""
    
    print()
    
    # 验证搜索工具
    success = verify_search_tool()
    
    # 如果失败，打印配置指南
    if not success:
        print_config_guide()
        sys.exit(1)
    
    sys.exit(0)


if __name__ == "__main__":
    main()
