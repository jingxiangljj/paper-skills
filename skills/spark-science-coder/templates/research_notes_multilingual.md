# 多语言调研笔记模板

## 模板结构

```markdown
---
method_name: Hierarchical Linear Modeling
search_date: 2026-04-30
sources_count: 5
mvp_status: passed
mvp_metric: R² = 0.85
confidence: high
domain: social_science
tags: [multilevel, regression, statsmodels]
language: en
translation_status: auto_translated + manual_reviewed
---

# 调研笔记：Hierarchical Linear Modeling

**原始语言**: en (英文)  
**翻译状态**: 自动翻译 + 人工校对  
**翻译时间**: 2026-04-30

---

## 1. 核心概念（英文原文）

- **Definition**: Hierarchical Linear Modeling (HLM), also known as multilevel modeling, is a statistical technique for analyzing data with nested structures.

- **Assumptions**: 
  - Normality of residuals
  - Homogeneity of variance
  - Independence of observations (within levels)

- **Applicable Scenarios**: 
  - Students nested in classrooms
  - Employees nested in companies
  - Repeated measures nested in individuals

---

## 2. 核心概念（中文翻译）

- **定义**：分层线性模型（HLM），也称多水平模型，是一种用于分析嵌套结构数据的统计技术。

- **统计假设**：
  - 残差正态性
  - 方差齐性
  - 观测独立性（组内）

- **适用场景**：
  - 学生嵌套在班级中
  - 员工嵌套在公司中
  - 重复测量嵌套在个体中

---

## 3. 术语对照表

| 英文 | 中文 | 说明 |
|------|------|------|
| Hierarchical Linear Modeling | 分层线性模型 | 也称作多水平模型 (Multilevel Model) |
| Fixed effects | 固定效应 | 关注特定水平的效应 |
| Random effects | 随机效应 | 关注变异来源 |
| Random intercept | 随机截距 | 允许截距在组间变化 |
| Random slope | 随机斜率 | 允许斜率在组间变化 |
| ICC (Intraclass Correlation) | 组内相关系数 | 组间变异占总变异的比例 |
| Level-1 | 第一层（个体层） | 个体水平的变量 |
| Level-2 | 第二层（组层） | 组水平的变量 |
| Grand mean centering | 总均值中心化 | 减去总均值 |
| Group mean centering | 组均值中心化 | 减去组均值 |

---

## 4. Python 实现

### 英文原文
```python
from statsmodels.regression.mixed_linear_model import MixedLM

# Fit model
model = MixedLM(endog=y, exog=X, groups=groups)
result = model.fit()
print(result.summary())
```

### 中文注释
```python
from statsmodels.regression.mixed_linear_model import MixedLM

# 拟合模型
model = MixedLM(endog=y, exog=X, groups=groups)
result = model.fit()
print(result.summary())
```

---

## 5. 常见问题（FAQ）

### 英文
- **Q**: When to use fixed vs random effects?
- **A**: Use fixed effects when interested in specific levels; use random effects when levels are randomly sampled from a population.

### 中文
- **问**: 何时使用固定效应 vs 随机效应？
- **答**: 当关注特定水平时使用固定效应；当水平是从总体中随机抽样时使用随机效应。

---

## 6. 参考资料

### 英文资料
1. [statsmodels Official Documentation](https://www.statsmodels.org/stable/mixed_linear.html) ⭐
2. [Multilevel Modeling Tutorial](https://www.bristol.ac.uk/cmm/learning/videos/random-slopes.html) 📚

### 中文资料
1. [分层线性模型应用指南](链接) 📚
2. [多水平模型统计分析](链接) 📄

---

## 7. 翻译说明

**翻译工具**: DeepL / Google Translate  
**校对状态**: 已人工校对  
**校对者**: AI Assistant  
**校对时间**: 2026-04-30

**翻译注意事项**:
- 统计学术语使用标准中文译名
- 代码和专有名词保持英文
- 复杂概念提供中英文对照
```

---

## 使用指南

### 创建多语言调研笔记

```bash
# 1. 搜索英文资料
$RESEARCH_SEARCH_TOOL search "Hierarchical Linear Modeling python" -n 20

# 2. 生成英文笔记
python scripts/generate_notes.py "HLM" --language en

# 3. 自动翻译
python scripts/translate_notes.py research/hlm_notes_en.md --target zh

# 4. 人工校对
# 打开翻译后的笔记，校对术语和复杂概念

# 5. 合并为多语言版本
python scripts/merge_multilingual.py research/hlm_notes_en.md research/hlm_notes_zh.md
```

### 翻译脚本示例

```python
#!/usr/bin/env python3
"""翻译调研笔记"""

def translate_section(section: str, source_lang: str = "en", target_lang: str = "zh") -> str:
    """翻译章节内容"""
    # 使用翻译 API
    # 保留代码块不翻译
    # 保留专有名词
    pass

def merge_multilingual(en_notes: str, zh_notes: str) -> str:
    """合并中英文笔记"""
    # 创建对照表
    # 合并章节
    # 添加翻译说明
    pass
```

---

## 最佳实践

1. **优先使用英文原文**: 统计学术语英文更准确
2. **提供中文翻译**: 便于中文用户理解
3. **术语对照表**: 帮助读者理解专业术语
4. **代码保持英文**: 编程语言使用英文
5. **标注翻译状态**: 说明是否经过人工校对
