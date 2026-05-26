# spark-science-extractor

研究元数据事后抽取 Skill，负责将论文写作过程中产生的隐含知识（审稿意见、实验数据、方法经验）结构化沉淀到 `~/.research-assistant/user/knowledge_base/`。

## 触发方式

**方式一：自然语言 / `/extract` 前缀**

```
/extract review --project=proj_001
/extract experiment --project=proj_001
/extract idea --project=proj_001
/extract method --project=proj_001
/extract all --project=proj_001
/extract aggregate
/extract status
/extract show ec_sub1_rv1_c1
/extract grep "方法论"
/extract gc --project=proj_001
```

**方式二：直接调用 prose**

```
/prose run workflows/extract_knowledge.prose
```

## 典型工作流

1. 用 `spark-science-reviewer` 完成审稿 → 审稿报告末尾提示 `/extract review`
2. 用户输入 `/extract review --project=proj_001`
3. extractor 拆分审稿意见为原子 → 展示预览 → 用户确认 → 写入 knowledge_base
4. 积累多轮后，`/extract aggregate` 归纳跨项目模式
5. 下一篇论文写作时，researcher 可查询 knowledge_base 中的模式和教训

## 文件清单

| 文件 | 职责 |
|------|------|
| `skills/spark-science-extractor/SKILL.md` | Agent 角色定义 + prompt 模板 |
| `workflows/extract_knowledge.prose` | 流程编排（分流 + 阶段管理） |
| `tools/extract_ops.py` | 确定性抽取主工具（15 个子命令） |
| `scripts/aggregate_patterns.py` | 跨项目模式聚合 |
| `runtime/schema/extraction.yaml` | 4 个实体 + pattern 的 schema |
| `tests/test_extract_ops_*.py` | 测试（3 个文件，13 个用例） |

## 运行测试

```bash
python tests/test_extract_ops_basic.py
python tests/test_extract_ops_aggregation.py
python tests/test_extract_ops_gc.py
```
