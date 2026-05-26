# 页面模板 - spark-science-knowledge-builder

## 论文页 paper_xxx.md

```markdown
---
type: paper
paper_id: paper_001
title: "论文标题"
authors: ["作者1"]
year: 2023
source: "期刊/会议"
source_path: "<path/to/file.pdf>"
topics: ["主题1"]
methods: ["方法1"]
datasets: []
contribution_type: ["method"]  # 封闭枚举： method / survey / benchmark / theory / analysis / application / system / position
quality: "A"
importance: 3  # 1–5 星，见下方评定标准
tldr: "一句话总结（≤80字，优先写结论/方法贡献，而非问题陈述；主动句式）"
code_url: ""  # 可选
status: "complete"
---

# 论文摘要：{标题}

## 基本信息
- 原始文件：`路径`

## 研究问题
## 主要方法
## 关键发现
## 局限性
## 开放问题
## 核心概念
- [[concept_xxx|introduces]]  # 关系类型：introduces / uses / extends / critiques
```

**tldr 写作原则**：
- ✅ 优先写**核心贡献或关键结论**，而非问题描述（OmegaWiki 同规范）
- ✅ 主动句式：「提出了 X，在 Y 上提升 Z%」而非「本文研究了…」
- ✅ ≤80字，一句话，不加主语「本文/作者」
- ❌ 不要：「本文研究了…问题，现有方法存在…缺陷」（这是问题，不是贡献）
- 若 frontmatter 缺失 tldr，HTML 生成器会自动从「关键发现」首句回退提取

**quality**（文本提取质量）：A=核心直接相关 / B=支撑间接相关 / C=背景参考 / F=提取失败

**importance**（论文星级，1–5 星）：

| 星级 | 适用条件 | 典型情形 |
|---|---|---|
| ⭐⭐⭐⭐⭐ 5 | 领域奠基性工作，被大量后续研究引用，直接定义了核心概念或方法 | 开创性论文、综述旗舰文、重大 benchmark |
| ⭐⭐⭐⭐ 4 | 重要推进，在主流方向上有显著创新或实验突破，值得精读 | 一线会议/期刊主流论文、对比基线的直接竞争者 |
| ⭐⭐⭐ 3 | 有参考价值，方法或结论与本研究有关联，可选读 | 改进型工作、子问题专项研究 |
| ⭐⭐ 2 | 边缘相关，背景知识或对比参考用，不需精读 | 早期工作、间接相关领域迁移应用 |
| ⭐ 1 | 几乎无直接相关性，仅作引用存档 | 误纳入的文献、关联极弱的背景文 |

> **评定原则**：星级反映对**当前研究项目**的重要程度，不是论文的绝对学术地位。同一篇论文在不同项目中可能得分不同。

---

## 概念页 concept_xxx.md

```markdown
---
type: concept
concept_name: "概念名"
maturity: active         # stable / active / emerging / deprecated
first_introduced: "2024 (作者姓)"  # 最早出现该概念的论文年份
related_papers: ["paper_001"]
---


# 概念名

{一句话定义，≤50字}

## 定义
## 与相关概念的关系
- 区别于 [[concept_yyy]]：差异
- 上位于 [[concept_zzz]]：包含关系
## 在领域中的作用
## 来源文献
paper_001（作者，年份）
```

**规范**：正文≤400字（不含「来源文献」）；禁止"本文认为"等过渡语；关系必须用 `[[]]` 显式写入

---

## 话题页 topic_xxx.md（≥5篇时创建）

```markdown
---
type: topic
topic_name: "话题名"
related_papers: ["paper_001"]
related_concepts: ["concept_xxx"]
---

# 话题：{名称}

## 概述
## 关键论文
- [[paper_001]] - 作者 年份：贡献
## 核心概念
- [[concept_xxx]] - 与本话题的关系
## 研究热点
## 知识缺口
```

---

## source_index.md 格式

```markdown
| paper_id | 标题 | 原始路径 | 摄入时间 |
|---|---|---|---|
| paper_001 | 标题A | `<path/to/file.pdf>` | 2026-04-23 |
```

---

## 方法页 method_xxx.md

```markdown
---
type: method
method_id: method_xxx
name: "方法名"
method_type: protocol   # architecture(模型架构) / training(训练方法) / inference(推理方法) / evaluation(评估)
                        # data(数据方法) / benchmark(基准测试) / system(系统) / optimization(优化算法)
                        # prompting(提示方法) / protocol(研究协议) / other(其他，兜底)
tags: []
source_papers: ["paper_001"]
parent_methods: []
child_methods: []
date_updated: YYYY-MM-DD
---

# 方法名

{一句话描述，≤60字}

## 问题背景

该方法针对的核心问题或研究缺口是什么？与已有方法相比，解决了什么不足？（≤150字）

## 机制

方法的核心工作原理、关键步骤或算法逻辑。（≤200字）

## 局限性

已知局限或适用边界。（可选，≤150字）

## 关联论文
- [[paper_001]]

## 上下层方法

> 待补充：父方法 / 子方法 / 变体。
```

**写作规范**：
- `问题背景`：聚焦"为什么需要这个方法"，不重复论文摘要
- `机制`：用主动句描述核心步骤，技术方法侧重算法逻辑，研究方法侧重操作流程
- `局限性`：若无明确局限可省略或留"待补充"
- 正文（不含"关联论文"）总字数 ≤ 500字

---

## 研究构想页 idea_xxx.md

```markdown
---
type: idea
idea_id: idea_001
title: "研究构想标题"
status: proposed          # proposed / in_progress / tested / validated / failed
priority: 3               # 1–5，5=最高优先级
novelty_score: 0          # 1–5，0=未评分；评分后填写
tags: ["标签1", "标签2"]
origin: "来源描述（如：来自 paper_xxx 和 concept_yyy 的交叉研究缺口）"
origin_papers: ["paper_001"]    # 触发该构想的论文
origin_concepts: ["concept_xxx"] # 触发该构想的概念
origin_gaps: []           # 触发该构想的知识缺口（concept_xxx / topic_xxx）
target_venue: ""          # 目标投稿会议（如 ICML 2026），未定时留空
pilot_result: ""          # 初步验证结果（可留空）
failure_reason: ""        # status=failed 时必填，记录失败原因
date_proposed: "YYYY-MM-DD"
---

## 研究动机
描述驱动该构想的知识缺口或问题，用 [[paper_xxx]] / [[concept_xxx]] 引用相关实体。

## 核心假设
1–2 句话陈述可验证的核心命题。越具体越好，应包含可量化的预期效果。

## 方法草图
3–5 句描述提出的方法思路，引用相关概念 [[concept_xxx]] 或论文方法。

## 新颖性论证
为何该构想新颖？与最相近的已有工作有何关键区别？

## 风险
- 主要可行性风险（高/中/低）
- 数据/计算/时间约束
```

**status 生命周期**：proposed → in_progress → 	ested → alidated / ailed

**触发时机**：
- 摄入 ≥3 篇相关论文后，LLM 从知识缺口自动提炼（可选）
- 用户主动描述研究构想时手动创建

**与论文/概念的关联**：
- origin_papers：触发该构想的论文 → HTML 卡片中渲染为可点击 chip，图谱中生成「受启发」边
- origin_concepts：触发该构想的概念 → 图谱中生成「来源概念」边
