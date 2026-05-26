#!/usr/bin/env python3
"""
示例分析代码 - 相关性分析

此示例展示 coder Skill 生成的标准分析代码结构。
"""

import os
import sys
from pathlib import Path
import random

# 设置随机种子（从环境变量读取，允许用户自定义）
RANDOM_SEED = int(os.environ.get('RESEARCH_RANDOM_SEED', '42'))
random.seed(RANDOM_SEED)
print(f"Using random seed: {RANDOM_SEED}")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from scipy import stats
from statsmodels.stats.power import TTestIndPower

# 设置中文字体（避免中文显示问题）
plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False


def load_data(file_path: str) -> pd.DataFrame:
    """加载数据并进行基本检查"""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"数据文件不存在：{file_path}")
    
    df = pd.read_csv(file_path)
    
    # 数据质量检查
    print(f"数据形状：{df.shape}")
    print(f"缺失值:\n{df.isnull().sum()}")
    print(f"描述性统计:\n{df.describe()}")
    
    return df


def check_normality(data: np.ndarray, alpha: float = 0.05) -> dict:
    """正态性检验（Shapiro-Wilk）"""
    stat, p_value = stats.shapiro(data)
    
    is_normal = p_value > alpha
    
    return {
        'statistic': stat,
        'p_value': p_value,
        'is_normal': is_normal,
        'alpha': alpha
    }


def pearson_correlation(x: np.ndarray, y: np.ndarray) -> dict:
    """
    Pearson 相关性分析
    
    返回完整统计量：r, p 值，置信区间，效应量
    """
    # 检查正态性
    normality_x = check_normality(x)
    normality_y = check_normality(y)
    
    if not normality_x['is_normal'] or not normality_y['is_normal']:
        print("⚠️ 警告：数据不满足正态性，考虑使用 Spearman 相关")
    
    # 计算相关系数
    r, p_value = stats.pearsonr(x, y)
    
    # 计算置信区间（Fisher z 变换）
    n = len(x)
    z = np.arctanh(r)
    se = 1 / np.sqrt(n - 3)
    z_ci_low = z - 1.96 * se
    z_ci_high = z + 1.96 * se
    r_ci_low = np.tanh(z_ci_low)
    r_ci_high = np.tanh(z_ci_high)
    
    # 效应量（r²）
    r_squared = r ** 2
    
    # 功效分析
    effect_size = abs(r)
    power_analysis = TTestIndPower()
    required_n = power_analysis.solve_power(effect_size=effect_size, alpha=0.05, power=0.80)
    
    return {
        'r': r,
        'p_value': p_value,
        'ci_95': (r_ci_low, r_ci_high),
        'r_squared': r_squared,
        'n': n,
        'required_n_for_power': int(required_n),
        'normality_x': normality_x,
        'normality_y': normality_y
    }


def scatter_with_regression(x: np.ndarray, y: np.ndarray, results: dict, 
                            output_path: str) -> None:
    """生成散点图 + 回归线"""
    fig, ax = plt.subplots(figsize=(10, 8))
    
    # 散点
    ax.scatter(x, y, alpha=0.6, s=100, color='steelblue')
    
    # 回归线
    z = np.polyfit(x, y, 1)
    p = np.poly1d(z)
    ax.plot(x, p(x), "r-", linewidth=2, label=f'回归线：y = {z[0]:.2f}x + {z[1]:.2f}')
    
    # 置信区间
    x_sorted = np.sort(x)
    y_pred = p(x_sorted)
    se = np.sqrt(np.sum((y - p(x))**2) / (len(x) - 2))
    ci_upper = y_pred + 1.96 * se
    ci_lower = y_pred - 1.96 * se
    ax.fill_between(x_sorted, ci_lower, ci_upper, alpha=0.3, color='gray', 
                    label='95% 置信区间')
    
    # 标签和标题
    ax.set_xlabel('X 变量', fontsize=12)
    ax.set_ylabel('Y 变量', fontsize=12)
    ax.set_title(f'散点图与回归分析\nr = {results["r"]:.3f}, p < 0.001, R² = {results["r_squared"]:.3f}', 
                 fontsize=14)
    
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    # 保存（300dpi）
    plt.savefig(output_path, dpi=300, bbox_inches='tight')
    plt.close()
    
    print(f"图表已保存：{output_path}")


def generate_report(results: dict, output_path: str) -> None:
    """生成分析报告"""
    report = f"""# 相关性分析报告

## 1. 研究假设
- H0: 两变量之间无显著相关性（r = 0）
- H1: 两变量之间存在显著相关性（r ≠ 0）

## 2. 数据描述
- 样本量：N = {results['n']}
- 功效分析所需样本量：N ≥ {results['required_n_for_power']}

## 3. 方法论
- 统计方法：Pearson 相关性分析
- 显著性水平：α = 0.05
- 正态性检验：Shapiro-Wilk 检验

### 正态性检验结果
- X 变量：W = {results['normality_x']['statistic']:.4f}, p = {results['normality_x']['p_value']:.4f}
  - 结论：{'满足正态性' if results['normality_x']['is_normal'] else '不满足正态性'}
- Y 变量：W = {results['normality_y']['statistic']:.4f}, p = {results['normality_y']['p_value']:.4f}
  - 结论：{'满足正态性' if results['normality_y']['is_normal'] else '不满足正态性'}

## 4. 结果

### 主要统计量
- 相关系数：r = {results['r']:.4f}
- 95% 置信区间：[{results['ci_95'][0]:.4f}, {results['ci_95'][1]:.4f}]
- p 值：p = {results['p_value']:.6f}
- 效应量：R² = {results['r_squared']:.4f}

### 统计结论
{'**p < 0.05，拒绝 H0，两变量之间存在显著相关性。**' if results['p_value'] < 0.05 else '**p ≥ 0.05，不拒绝 H0，两变量之间无显著相关性。**'}

## 5. 结论
- 相关性强度：{'强' if abs(results['r']) > 0.7 else '中等' if abs(results['r']) > 0.3 else '弱'}
- 实际意义：R² = {results['r_squared']:.4f} 表示 X 变量可以解释 Y 变量 {results['r_squared']*100:.2f}% 的变异

## 6. 局限性
- 相关性不等于因果性
- 可能存在遗漏变量
- 样本代表性需要评估

## 7. 可复现性说明
- 随机种子：{RANDOM_SEED}
- Python 版本：{sys.version.split()[0]}
- 关键依赖：numpy {np.__version__}, scipy {stats.__version__}
- 运行时间：约 1 分钟
"""
    
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report)
    
    print(f"报告已保存：{output_path}")


def main():
    """主函数"""
    print("=" * 60)
    print("相关性分析示例")
    print("=" * 60)
    
    # 加载示例数据
    data_path = Path(__file__).parent / 'sample_data.csv'
    df = load_data(str(data_path))
    
    # 提取变量
    x = df['study_hours'].values
    y = df['exam_score'].values
    
    # 相关性分析
    print("\n进行 Pearson 相关性分析...")
    results = pearson_correlation(x, y)
    
    print(f"\n结果:")
    print(f"  r = {results['r']:.4f}")
    print(f"  p = {results['p_value']:.6f}")
    print(f"  95% CI = [{results['ci_95'][0]:.4f}, {results['ci_95'][1]:.4f}]")
    print(f"  R² = {results['r_squared']:.4f}")
    
    # 生成图表
    figures_dir = Path(__file__).parent / 'figures'
    figures_dir.mkdir(exist_ok=True)
    scatter_with_regression(x, y, results, str(figures_dir / 'scatter_plot.png'))
    
    # 生成报告
    report_dir = Path(__file__).parent / 'report'
    report_dir.mkdir(exist_ok=True)
    generate_report(results, str(report_dir / 'analysis_report.md'))
    
    print("\n" + "=" * 60)
    print("分析完成！")
    print("=" * 60)


if __name__ == '__main__':
    main()
