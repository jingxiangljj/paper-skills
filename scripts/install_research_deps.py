#!/usr/bin/env python3
"""
研究依赖自动安装脚本

根据研究方法自动安装所需依赖。

用法:
    python install_research_deps.py {方法名称}
    
示例:
    python install_research_deps.py hierarchical_linear_modeling
    python install_research_deps.py random_forest
"""

import sys
import subprocess
from pathlib import Path

# 方法到依赖的映射
METHOD_DEPENDENCIES = {
    # 统计分析
    "hierarchical_linear_modeling": ["numpy", "pandas", "statsmodels"],
    "linear_regression": ["numpy", "pandas", "statsmodels"],
    "logistic_regression": ["numpy", "pandas", "statsmodels", "scikit-learn"],
    "anova": ["numpy", "pandas", "statsmodels"],
    "t_test": ["numpy", "scipy"],
    "chi_square": ["numpy", "scipy"],
    "correlation": ["numpy", "scipy"],
    
    # 机器学习
    "random_forest": ["numpy", "pandas", "scikit-learn"],
    "svm": ["numpy", "scikit-learn"],
    "kmeans": ["numpy", "scikit-learn"],
    "pca": ["numpy", "scikit-learn"],
    
    # 深度学习
    "neural_network": ["numpy", "tensorflow"],
    "cnn": ["numpy", "tensorflow"],
    "rnn": ["numpy", "tensorflow"],
    
    # 时间序列
    "arima": ["numpy", "pandas", "statsmodels"],
    "granger_causality": ["numpy", "pandas", "statsmodels"],
    
    # 默认依赖
    "default": ["numpy", "pandas"]
}

# 常用依赖的 pip 名称映射
PIP_PACKAGE_NAMES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "statsmodels": "statsmodels",
    "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "tensorflow": "tensorflow",
    "torch": "torch",
    "matplotlib": "matplotlib"
}


def check_package_installed(import_name: str) -> bool:
    """检查包是否已安装"""
    try:
        __import__(import_name)
        return True
    except ImportError:
        return False


def install_package(pip_name: str, quiet: bool = False) -> bool:
    """安装 Python 包"""
    try:
        cmd = [sys.executable, "-m", "pip", "install", pip_name]
        if quiet:
            cmd.append("-q")
        
        subprocess.check_call(cmd)
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ 安装 {pip_name} 失败：{e}")
        return False


def get_dependencies_for_method(method_name: str) -> list:
    """获取方法所需的依赖列表"""
    
    # 转换为小写并替换空格
    method_key = method_name.lower().replace(" ", "_")
    
    # 直接匹配
    if method_key in METHOD_DEPENDENCIES:
        return METHOD_DEPENDENCIES[method_key]
    
    # 模糊匹配（包含关键词）
    for key, deps in METHOD_DEPENDENCIES.items():
        if key in method_key or method_key in key:
            return deps
    
    # 返回默认依赖
    return METHOD_DEPENDENCIES["default"]


def install_dependencies(method_name: str, auto_confirm: bool = False) -> bool:
    """
    安装方法所需的依赖
    
    参数:
        method_name: 方法名称
        auto_confirm: 是否自动确认安装（不询问用户）
    
    返回:
        bool: 安装是否成功
    """
    
    print("=" * 60)
    print(f"研究依赖安装：{method_name}")
    print("=" * 60)
    print()
    
    # 获取依赖列表
    dependencies = get_dependencies_for_method(method_name)
    
    print(f"方法：{method_name}")
    print(f"所需依赖：{', '.join(dependencies)}")
    print()
    
    # 检查已安装的依赖
    missing = []
    installed = []
    
    for dep in dependencies:
        pip_name = PIP_PACKAGE_NAMES.get(dep, dep)
        if check_package_installed(dep):
            installed.append(pip_name)
            print(f"✅ {pip_name} 已安装")
        else:
            missing.append((dep, pip_name))
            print(f"❌ {pip_name} 未安装")
    
    print()
    
    if not missing:
        print("✅ 所有依赖已安装，无需操作")
        return True
    
    print(f"需要安装 {len(missing)} 个依赖:")
    for _, pip_name in missing:
        print(f"  - {pip_name}")
    print()
    
    # 询问用户是否安装
    if not auto_confirm:
        print("是否自动安装这些依赖？(y/n)")
        choice = input("> ").strip().lower()
        
        if choice != 'y' and choice != 'yes':
            print("⚠️ 已取消安装")
            print()
            print("请手动安装依赖:")
            for _, pip_name in missing:
                print(f"  pip install {pip_name}")
            return False
    
    # 安装依赖
    print()
    print("正在安装依赖...")
    print()
    
    success_count = 0
    for import_name, pip_name in missing:
        print(f"[{success_count + 1}/{len(missing)}] 安装 {pip_name}...")
        
        if install_package(pip_name):
            success_count += 1
            
            # 验证安装
            if check_package_installed(import_name):
                print(f"  ✅ {pip_name} 安装成功")
            else:
                print(f"  ⚠️ {pip_name} 安装完成但导入失败")
        else:
            print(f"  ❌ {pip_name} 安装失败")
        
        print()
    
    # 汇总结果
    print("=" * 60)
    print(f"安装完成：{success_count}/{len(missing)} 成功")
    
    if success_count == len(missing):
        print("✅ 所有依赖安装成功")
        return True
    else:
        print("⚠️ 部分依赖安装失败")
        print()
        print("请手动安装失败的依赖:")
        for import_name, pip_name in missing:
            if not check_package_installed(import_name):
                print(f"  pip install {pip_name}")
        return False


def save_requirements(method_name: str, dependencies: list, output_dir: str = "."):
    """保存 requirements 文件"""
    
    requirements_file = Path(output_dir) / f"requirements_{method_name.lower().replace(' ', '_')}.txt"
    
    with open(requirements_file, 'w') as f:
        f.write(f"# 研究依赖：{method_name}\n")
        f.write(f"# 生成时间：{__import__('datetime').datetime.now().isoformat()}\n")
        f.write("#\n")
        
        for dep in dependencies:
            pip_name = PIP_PACKAGE_NAMES.get(dep, dep)
            f.write(f"{pip_name}\n")
    
    print(f"📝 依赖列表已保存：{requirements_file}")


def main():
    """主函数"""
    
    if len(sys.argv) < 2:
        print("用法：python install_research_deps.py {方法名称} [输出目录]")
        print()
        print("示例:")
        print("  python install_research_deps.py hierarchical_linear_modeling")
        print("  python install_research_deps.py 'random forest'")
        print()
        print("可用方法:")
        for method in list(METHOD_DEPENDENCIES.keys())[:10]:
            print(f"  - {method}")
        print("  ...")
        sys.exit(1)
    
    method_name = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "."
    
    # 获取依赖列表
    dependencies = get_dependencies_for_method(method_name)
    
    # 保存 requirements 文件
    save_requirements(method_name, dependencies, output_dir)
    
    # 安装依赖
    success = install_dependencies(method_name, auto_confirm=False)
    
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
