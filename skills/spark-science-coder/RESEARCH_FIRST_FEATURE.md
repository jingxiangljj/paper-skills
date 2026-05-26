# coder Skill 研究先行功能

**添加日期**: 2026-04-30  
**版本**: v2.3.0  
**功能**: 遇到不熟悉的方法时先搜索调研再写代码

---

## 🎯 问题背景

**用户提出的问题**：
> 如果遇到一个不知道怎么写代码分析怎么办？例如，一个新的数据分析体系，模型不认识，那么这个数据分析就没法做，同理一个新算法，模型也未必理解；因此我认为需要引入搜索，把不熟悉的先搜索了解清楚后再写代码。

**解决方案**：引入"研究先行流程"（Research-First Workflow）

---

## ✅ 功能特性

### 1. 知识缺口识别

在开始写代码前，自动评估：
- [ ] 这个分析方法我是否完全理解？
- [ ] 这个算法的核心步骤是否清楚？
- [ ] 所需的 Python 库是否熟悉？
- [ ] 统计假设和适用条件是否明确？

**如任何一项为"否"，自动进入研究流程**。

---

### 2. 搜索调研集成

使用 searxng 搜索相关技术文档：

```bash
# 搜索统计模型
uv run scripts/searxng.py search "{模型名称} python implementation" -n 20

# 搜索算法实现
uv run scripts/searxng.py search "{算法名称} algorithm python tutorial" -n 20

# 搜索官方文档
uv run scripts/searxng.py search "site:scipy.org {模型名称}" -n 10
uv run scripts/searxng.py search "site:statsmodels.org {模型名称}" -n 10
```

**搜索示例**：
- "Hierarchical Linear Modeling python statsmodels"
- "Granger Causality Test assumptions python"
- "Structural Equation Modeling python semopy"

---

### 3. 调研笔记生成

自动创建 `research_notes.md`：

```markdown
# 调研笔记：Hierarchical Linear Modeling

## 核心概念
- 定义：分层线性模型，用于分析嵌套数据
- 适用场景：学生嵌套在班级中，班级嵌套在学校中
- 统计假设：正态性、方差齐性、独立性

## Python 实现
- 推荐库：statsmodels
- 安装：pip install statsmodels
- 基本用法：
  ```python
  from statsmodels.regression.mixed_linear_model import MixedLM
  model = MixedLM(endog, exog, groups, exog_re)
  result = model.fit()
  ```

## 关键参数
- endog: 因变量
- exog: 固定效应自变量
- groups: 分组变量
- exog_re: 随机效应自变量

## 参考资料
- statsmodels 官方文档：{链接}
- 教程：{链接}
```

---

### 4. MVP 验证

在写完整代码前，先编写最小可运行示例：

```python
# mvp_test.py
"""最小可运行示例 - 验证对方法的理解"""
import numpy as np
from statsmodels.regression.mixed_linear_model import MixedLM

# 生成简单测试数据
np.random.seed(42)
n_groups = 10
n_per_group = 20
groups = np.repeat(range(n_groups), n_per_group)
X = np.random.randn(n_groups * n_per_group, 2)
y = X[:, 0] * 2 + np.random.randn(n_groups * n_per_group) * 0.1

# 拟合并验证
model = MixedLM(y, X, groups=groups)
result = model.fit()
print(f"R² = {result.rsquared:.3f}")

# 预期：R² ≈ 0.8+（因为数据是线性生成的）
```

**验证标准**：
- ✅ MVP 能成功运行
- ✅ 结果符合预期（如 R²接近 0.8+）
- ✅ 无错误或警告

---

### 5. 研究报告标注

在最终分析报告中标注研究过程：

```markdown
## 方法论补充说明

**研究过程**：
本分析使用的分层线性模型在初始阶段不熟悉，通过以下步骤确保正确实现：

1. **文献调研**：搜索并阅读了 5 篇教程和官方文档
2. **MVP 验证**：先用简单数据验证理解正确
3. **代码审查**：对照官方示例检查实现

**参考资料**：
1. statsmodels 官方文档：https://www.statsmodels.org/stable/mixed_linear.html
2. Hierarchical Linear Modeling 教程：{链接}

**置信度**：高（MVP 验证通过 + 对照官方示例）
```

---

## 🛠️ 研究辅助工具

### research_search.py 脚本

```python
#!/usr/bin/env python3
"""研究辅助搜索工具"""

import subprocess
import json

def search_research_topic(topic: str, output_file: str = "research_notes.md"):
    """搜索并整理调研结果"""
    
    queries = [
        f"{topic} python implementation",
        f"{topic} tutorial example",
        f"{topic} assumptions requirements",
        f"site:scipy.org {topic}",
        f"site:statsmodels.org {topic}",
    ]
    
    results = []
    for query in queries:
        cmd = ["uv", "run", "scripts/searxng.py", "search", query, "-n", "10", "--format", "json"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            results.extend(json.loads(result.stdout))
    
    notes = generate_research_notes(topic, results[:20])
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(notes)
    
    print(f"调研笔记已保存：{output_file}")
    return output_file
```

**使用示例**：
```bash
python scripts/research_search.py "Hierarchical Linear Modeling"
# 输出：research_notes.md
```

---

## 📋 研究质量检查清单

在开始写代码前，确认：

- [ ] 已搜索至少 3 个可靠来源（官方文档、教程、论文）
- [ ] 已理解方法的统计假设和适用条件
- [ ] 已理解关键参数和它们的含义
- [ ] 已编写 MVP 并验证通过
- [ ] 已记录参考资料链接
- [ ] 已在报告中标注研究过程

**如任何一项未完成，返回研究流程**。

---

## 🧪 测试用例

### 用例 11：研究先行流程（不熟悉的方法）
- **输入**: `analysis_type: hierarchical_linear_modeling`
- **预期**: 生成 research_notes.md + mvp_test.py + 完整代码
- **状态**: ⏳ 待测试

### 用例 12：研究辅助搜索工具
- **输入**: `python research_search.py "Granger Causality Test"`
- **预期**: research_notes.md 包含至少 5 个结果
- **状态**: ⏳ 待测试

### 用例 13：MVP 验证流程
- **场景 A**: 理解正确 → R² ≈ 0.9+ → 继续
- **场景 B**: 理解错误 → R² < 0.5 → 返回研究
- **状态**: ⏳ 待测试

### 用例 14：研究报告标注
- **预期**: 报告中标注研究过程和参考资料
- **状态**: ⏳ 待测试

### 用例 15：知识缺口识别
- **场景 A**: 熟悉方法 → 跳过研究
- **场景 B**: 不熟悉方法 → 触发研究
- **状态**: ⏳ 待测试

---

## 📊 文件变更

| 文件 | 变更 | 大小 |
|------|------|------|
| `SKILL.md` | 添加研究先行流程 | +231 行 |
| `examples/TEST_CASES_RESEARCH.md` | 新增 5 个测试用例 | 4,257 字节 |
| `RESEARCH_FIRST_FEATURE.md` | 新增（本文档） | - |

**SKILL.md 总计**: 1,690 行，48KB

---

## 🎯 使用场景

### 场景 1：新的统计模型
```
用户：帮我用分层线性模型分析学生成绩数据
评估：模型不熟悉 → 触发研究流程
行动：
1. 搜索 "Hierarchical Linear Modeling python statsmodels"
2. 生成 research_notes.md
3. 编写 MVP 验证
4. 编写完整代码
5. 报告中标注研究过程
```

### 场景 2：新算法实现
```
用户：实现 Granger 因果检验算法
评估：算法不熟悉 → 触发研究流程
行动：
1. 搜索 "Granger Causality Test python"
2. 生成 research_notes.md
3. 编写 MVP 验证
4. 编写完整代码
```

### 场景 3：熟悉的方法
```
用户：帮我做相关性分析
评估：熟悉（Pearson 相关） → 跳过研究流程
行动：直接编写完整代码
```

---

## ✅ 优势

### 1. 诚实面对知识局限
- 不假装懂不懂的方法
- 先学习再实现，保证质量

### 2. 可追溯的研究过程
- 调研笔记记录学习过程
- 参考资料便于审查

### 3. MVP 验证确保理解正确
- 避免一知半解就写代码
- 用小数据验证理解

### 4. 透明的置信度标注
- 在报告中标注研究过程
- 让用户了解实现可靠性

---

## 🚀 后续优化

### 短期（可选）
- [ ] 创建 research_search.py 脚本模板
- [ ] 添加更多搜索关键词模板
- [ ] 集成到 Prose 工作流

### 中期（可选）
- [ ] 自动识别知识缺口（LLM 评估）
- [ ] 调研笔记自动生成
- [ ] MVP 代码模板库

### 长期（可选）
- [ ] 建立方法知识库
- [ ] 积累 MVP 验证案例
- [ ] 机器学习推荐可靠来源

---

**功能状态**: ✅ 完成，可以测试  
**版本**: v2.3.0  
**日期**: 2026-04-30
