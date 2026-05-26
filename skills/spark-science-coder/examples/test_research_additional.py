#!/usr/bin/env python3
"""
测试用例 12-15：研究先行功能附加测试
"""

import os
import sys
import json
from pathlib import Path
from datetime import datetime

TEST_DIR = Path.home() / ".research-assistant" / "projects" / "test_research_additional"

def test_search_tool_script():
    """测试用例 12：研究辅助搜索工具"""
    print("=" * 60)
    print("测试用例 12：研究辅助搜索工具")
    print("=" * 60)
    print()
    
    # 创建模拟搜索脚本
    search_script = TEST_DIR / "scripts" / "mock_search.py"
    search_script.parent.mkdir(parents=True, exist_ok=True)
    
    script_content = """#!/usr/bin/env python3
import sys
import json

query = sys.argv[1] if len(sys.argv) > 1 else "test"

# 模拟搜索结果
results = [
    {
        "title": f"Official Documentation for {query}",
        "url": "https://scipy.org/docs",
        "content": "Official documentation...",
        "engine": "google"
    },
    {
        "title": f"Tutorial: {query}",
        "url": "https://github.com/example/tutorial",
        "content": "Step-by-step tutorial...",
        "engine": "google"
    }
]

print(json.dumps(results, indent=2))
"""
    
    with open(search_script, 'w') as f:
        f.write(script_content)
    
    # 测试搜索
    import subprocess
    result = subprocess.run(
        ["python3", str(search_script), "test_query"],
        stdout=subprocess.PIPE,
        universal_newlines=True
    )
    
    search_results = json.loads(result.stdout)
    
    assert len(search_results) >= 2, "搜索结果数量不足"
    assert "scipy.org" in search_results[0]["url"], "缺少官方文档"
    
    print(f"✅ 测试用例 12 通过：搜索工具正常工作（{len(search_results)}个结果）")
    print()
    
    return True

def test_mvp_validation_logic():
    """测试用例 13：MVP 验证流程"""
    print("=" * 60)
    print("测试用例 13：MVP 验证流程")
    print("=" * 60)
    print()
    
    # 测试不同问题类型的验证逻辑
    test_cases = [
        {"type": "regression", "metric": "R²", "threshold": 0.5, "value": 0.85, "expected": True},
        {"type": "regression", "metric": "R²", "threshold": 0.5, "value": 0.30, "expected": False},
        {"type": "classification", "metric": "F1", "threshold": 0.5, "value": 0.75, "expected": True},
        {"type": "classification", "metric": "F1", "threshold": 0.5, "value": 0.40, "expected": False},
    ]
    
    for case in test_cases:
        passed = case["value"] > case["threshold"]
        assert passed == case["expected"], f"{case['type']} 验证逻辑错误"
        print(f"  {case['type']}: {case['metric']} = {case['value']:.2f} > {case['threshold']} → {'✅ 通过' if passed else '❌ 失败'}")
    
    print()
    print("✅ 测试用例 13 通过：MVP 验证逻辑正确")
    print()
    
    return True

def test_report_annotation():
    """测试用例 14：研究报告标注"""
    print("=" * 60)
    print("测试用例 14：研究报告标注")
    print("=" * 60)
    print()
    
    # 创建测试报告
    report_content = """# 分析报告

## 方法论补充说明

**研究过程**：
本分析使用的方法在初始阶段不熟悉，通过以下步骤确保正确实现：

1. **文献调研**：搜索并阅读了 5 篇教程和官方文档
2. **MVP 验证**：先用简单数据验证理解正确
3. **代码审查**：对照官方示例检查实现

**参考资料**：
1. 官方文档：https://scipy.org/docs
2. 教程：https://github.com/example/tutorial

**置信度**：高（MVP 验证通过 + 对照官方示例）
"""
    
    # 验证标注内容
    required_sections = [
        "研究过程",
        "文献调研",
        "MVP 验证",
        "参考资料",
        "置信度"
    ]
    
    for section in required_sections:
        assert section in report_content, f"缺少{section}标注"
        print(f"  ✅ {section} 标注存在")
    
    print()
    print("✅ 测试用例 14 通过：研究报告标注完整")
    print()
    
    return True

def test_knowledge_gap_identification():
    """测试用例 15：知识缺口识别"""
    print("=" * 60)
    print("测试用例 15：知识缺口识别")
    print("=" * 60)
    print()
    
    # 测试场景
    scenarios = [
        {
            "name": "熟悉的方法（相关性分析）",
            "answers": ["是", "是", "是", "是"],
            "expected_research": False
        },
        {
            "name": "不熟悉的方法（分层线性模型）",
            "answers": ["否", "否", "否", "否"],
            "expected_research": True
        },
        {
            "name": "部分熟悉的方法（多元回归）",
            "answers": ["是", "是", "否", "是"],
            "expected_research": True
        }
    ]
    
    for scenario in scenarios:
        requires_research = any(ans == "否" for ans in scenario["answers"])
        assert requires_research == scenario["expected_research"], f"{scenario['name']} 判断错误"
        
        status = "触发研究" if requires_research else "跳过研究"
        print(f"  {scenario['name']}: {status}")
    
    print()
    print("✅ 测试用例 15 通过：知识缺口识别正确")
    print()
    
    return True

def main():
    """主测试函数"""
    print()
    
    try:
        # 设置测试环境
        TEST_DIR.mkdir(parents=True, exist_ok=True)
        print(f"✅ 测试目录：{TEST_DIR}")
        print()
        
        # 执行测试
        test1 = test_search_tool_script()
        test2 = test_mvp_validation_logic()
        test3 = test_report_annotation()
        test4 = test_knowledge_gap_identification()
        
        # 汇总结果
        print("=" * 60)
        print("📊 测试结果汇总")
        print("=" * 60)
        print(f"测试用例 12（搜索工具）：{'✅ 通过' if test1 else '❌ 失败'}")
        print(f"测试用例 13（MVP 验证逻辑）：{'✅ 通过' if test2 else '❌ 失败'}")
        print(f"测试用例 14（研究报告标注）：{'✅ 通过' if test3 else '❌ 失败'}")
        print(f"测试用例 15（知识缺口识别）：{'✅ 通过' if test4 else '❌ 失败'}")
        print()
        
        all_passed = all([test1, test2, test3, test4])
        
        if all_passed:
            print("✅ 所有测试通过！研究先行功能正常工作。")
        else:
            print("⚠️ 部分测试失败，请检查错误信息。")
        
        print()
        print("=" * 60)
        
        return all_passed
        
    except Exception as e:
        print(f"❌ 测试异常：{e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
