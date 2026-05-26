#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generate_wiki_html.py v5 - 三层 Wiki 可视化 + 增强知识图谱 + 卡片/节点详情页"""
import argparse, json, os, re
from datetime import datetime
from pathlib import Path

Q = chr(34)

# ─── 数据加载 ─────────────────────────────────────────────────────────────────

def parse_frontmatter(text):
    fm = {}
    if text.startswith("---"):
        end = text.find("---", 3)
        if end != -1:
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    fm[k.strip()] = v.strip().strip(Q).strip("'")
    return fm

def get_section(text, name):
    m = re.search(r'##\s+' + re.escape(name) + r'\s*\n(.*?)(?=\n##|\Z)', text, re.DOTALL)
    return m.group(1).strip() if m else ""

def get_body_md(raw_text):
    """去掉 frontmatter，返回正文 Markdown（保留所有 ## 节）"""
    if raw_text.startswith("---"):
        end = raw_text.find("---", 3)
        if end != -1:
            return raw_text[end + 3:].lstrip("\n")
    return raw_text

def wikilinks(text):
    return re.findall(r'\[\[([^\]]+)\]\]', text)

def clean_list_fm(s):
    return [t.strip().strip(Q) for t in s.strip("[]").split(",") if t.strip()]

def load_papers(d):
    out = []
    for f in sorted(d.glob("paper_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        if not (fm.get("type") == "paper" or "paper_id" in fm):
            continue
        tldr = fm.get("tldr", "").strip()
        if not tldr:
            # 回退1: 优先从「关键发现」提取第一句(结论比问题更有信息量)
            kf_text = get_section(t, "关键发现")
            if kf_text:
                kf_first = kf_text.split("。")[0].split("\n")[0].strip().lstrip("- •")
                if len(kf_first) >= 15:
                    tldr = kf_first[:120]
            # 回退2: 从「研究问题」取第一句
            if not tldr:
                rq_text = get_section(t, "研究问题")
                if rq_text:
                    tldr = rq_text.split("。")[0].split("\n")[0].strip().lstrip("- •")[:120]
        try:
            importance = max(1, min(5, int(fm.get("importance", 3))))
        except (ValueError, TypeError):
            importance = 3
        out.append({
            "paper_id": fm.get("paper_id", f.stem),
            "title": fm.get("title", "(无标题)"),
            "authors": fm.get("authors", "").strip("[]").replace(Q,"").replace("'",""),
            "year": fm.get("year", ""),
            "source": fm.get("source", ""),
            "source_path": fm.get("source_path", ""),
            "quality": fm.get("quality", ""),
            "importance": importance,
            "tldr": tldr,
            "contribution_type": clean_list_fm(fm.get("contribution_type", "[]")),
            "methods": clean_list_fm(fm.get("methods", "[]")),
            "datasets": clean_list_fm(fm.get("datasets", "[]")),
            "code_url": fm.get("code_url", "").strip(),
            "topics": clean_list_fm(fm.get("topics", "[]")),
            "research_question": get_section(t, "研究问题"),
            "key_findings": get_section(t, "关键发现"),
            "limitations": get_section(t, "局限性"),
            "open_questions": get_section(t, "开放问题"),
            "core_concepts": wikilinks(get_section(t, "核心概念")),
            "_body_md": get_body_md(t),
            "_node_id": fm.get("paper_id", f.stem),
            "_node_type": "paper",
            "_node_title": fm.get("title", "(无标题)"),
        })
    return out

def load_concepts(d):
    out = []
    for f in sorted(d.glob("concept_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        name = fm.get("concept_name", f.stem.replace("concept_",""))
        rels_text = get_section(t, "与相关概念的关系")
        sources_text = get_section(t, "来源文献")
        summary = ""
        for line in t.splitlines():
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("---") and not s.startswith("-"):
                summary = s[:150]; break
        out.append({
            "id": f.stem,
            "name": name,
            "summary": summary,
            "definition": get_section(t, "定义")[:300],
            "role": get_section(t, "在领域中的作用")[:200],
            "sources": sources_text,
            "source_paper_ids": re.findall(r'(paper_\d+)', sources_text),
            "related": wikilinks(rels_text),
            "rels_text": rels_text[:400],
            "paper_ids": clean_list_fm(fm.get("related_papers", "[]")),
            "_body_md": get_body_md(t),
            "_node_id": f.stem,
            "_node_type": "concept",
            "_node_title": name,
        })
    return out

def load_ideas(d):
    STATUS_LABEL = {"proposed": "构想中", "in_progress": "进行中", "tested": "已测试",
                    "validated": "已验证", "failed": "已终止"}
    out = []
    for f in sorted(d.glob("idea_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        if not (fm.get("type") == "idea" or "idea_id" in fm):
            continue
        status = fm.get("status", "proposed").strip()
        try:
            priority = max(1, min(5, int(fm.get("priority", 3))))
        except (ValueError, TypeError):
            priority = 3
        try:
            novelty = max(1, min(5, int(fm.get("novelty_score", 0)))) if fm.get("novelty_score","").strip() else 0
        except (ValueError, TypeError):
            novelty = 0
        out.append({
            "idea_id":         fm.get("idea_id", f.stem),
            "title":           fm.get("title", "(无标题)"),
            "status":          status,
            "status_label":    STATUS_LABEL.get(status, status),
            "priority":        priority,
            "novelty_score":   novelty,
            "tags":            clean_list_fm(fm.get("tags", "[]")),
            "origin":          fm.get("origin", "").strip(),
            "target_venue":    fm.get("target_venue", "").strip(),
            "date_proposed":   fm.get("date_proposed", "").strip(),
            "motivation":           get_section(t, "研究动机")[:200] or get_section(t, "动机")[:200],
            "hypothesis":           get_section(t, "核心假设")[:200] or get_section(t, "假设")[:200],
            "approach":             get_section(t, "方法草图")[:200],
            "risks":                get_section(t, "风险")[:200],
            "pilot_result":         get_section(t, "初步结果")[:200],
            "lessons_learned":      get_section(t, "经验教训")[:200],
            "failure_reason":       fm.get("failure_reason", "").strip(),
            "date_resolved":        fm.get("date_resolved", "").strip(),
            "origin_papers":        clean_list_fm(fm.get("origin_papers", "[]")),
            "origin_concepts":      clean_list_fm(fm.get("origin_concepts", "[]")),
            "origin_gaps":          clean_list_fm(fm.get("origin_gaps", "[]")),
            "linked_experiments":   clean_list_fm(fm.get("linked_experiments", "[]")),
            "_body_md": get_body_md(t),
            "_node_id": fm.get("idea_id", f.stem),
            "_node_type": "idea",
            "_node_title": fm.get("title", "(无标题)"),
        })
    out.sort(key=lambda x: (x["status"] not in ("proposed","in_progress"), -x["priority"], -x["novelty_score"]))
    return out
def load_topics(d):
    out = []
    for f in sorted(d.glob("topic_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        name = fm.get("topic_name", f.stem.replace("topic_",""))
        ps = get_section(t, "关键论文")
        cs = get_section(t, "核心概念")
        out.append({
            "id": f.stem,
            "name": name,
            "overview": get_section(t, "概述")[:300],
            "papers": re.findall(r'\[\[(paper_[^\]]+)\]\]', ps),
            "concepts": re.findall(r'\[\[(concept_[^\]]+)\]\]', cs),
            "hot": get_section(t, "研究热点")[:400],
            "gap": get_section(t, "知识缺口"),
            "open_questions": get_section(t, "知识缺口"),  # alias for gap, used by drawer
            "summary": get_section(t, "概述")[:300],      # alias for overview, used by drawer
            "_body_md": get_body_md(t),
            "_node_id": f.stem,
            "_node_type": "topic",
            "_node_title": name,
        })
    return out

def load_methods(d):
    METHOD_TYPE_LABEL = {
        "architecture": "模型架构", "training": "训练方法", "inference": "推理方法",
        "evaluation": "评估方法", "data": "数据方法", "benchmark": "基准测试",
        "system": "系统方法", "optimization": "优化算法", "prompting": "提示方法",
        "protocol": "研究协议", "other": "其他"
    }
    out = []
    for f in sorted(d.glob("method_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        if not (fm.get("type") == "method" or "method_id" in fm):
            continue
        mtype = fm.get("method_type", "other").strip()
        out.append({
            "method_id":      fm.get("method_id", f.stem),
            "name":           fm.get("name", f.stem.replace("method_","")),
            "slug":           fm.get("slug", "").strip(),
            "method_type":    mtype,
            "type_label":     METHOD_TYPE_LABEL.get(mtype, mtype),
            "tags":           clean_list_fm(fm.get("tags", "[]")),
            "source_papers":  clean_list_fm(fm.get("source_papers", "[]")),
            "parent_methods": clean_list_fm(fm.get("parent_methods", "[]")),
            "child_methods":  clean_list_fm(fm.get("child_methods", "[]")),
            "code_repo":      fm.get("code_repo", "").strip(),
            "date_updated":   fm.get("date_updated", "").strip(),
            "background":     get_section(t, "问题背景")[:200],
            "mechanism":      get_section(t, "机制")[:300],
            "limitations":    get_section(t, "局限性")[:200],
            "tradeoff":       get_section(t, "权衡分析")[:200],
            "_body_md": get_body_md(t),
            "_node_id": fm.get("method_id", f.stem),
            "_node_type": "method",
            "_node_title": fm.get("name", f.stem.replace("method_","")),
        })
    return out

def load_experiments(d):
    STATUS_LABEL = {"planned": "计划中", "running": "进行中", "completed": "已完成", "abandoned": "已放弃"}
    OUTCOME_LABEL = {"succeeded": "验证假设✅", "failed": "推翻假设❌", "inconclusive": "不确定⚠️"}
    out = []
    for f in sorted(d.glob("experiment_*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(t)
        if not (fm.get("type") == "experiment" or "experiment_id" in fm):
            continue
        status = fm.get("status", "planned").strip()
        outcome = fm.get("outcome", "").strip()
        out.append({
            "experiment_id":   fm.get("experiment_id", f.stem),
            "title":           fm.get("title", "(无标题)"),
            "slug":            fm.get("slug", "").strip(),
            "status":          status,
            "status_label":    STATUS_LABEL.get(status, status),
            "linked_idea":     fm.get("linked_idea", "").strip(),
            "hypothesis":      fm.get("hypothesis", "").strip(),
            "tags":            clean_list_fm(fm.get("tags", "[]")),
            "setup_model":     fm.get("setup_model", "").strip(),
            "setup_dataset":   fm.get("setup_dataset", "").strip(),
            "setup_hardware":  fm.get("setup_hardware", "").strip(),
            "setup_framework": fm.get("setup_framework", "").strip(),
            "setup_method":    fm.get("setup_method", "").strip(),
            "setup_data":      fm.get("setup_data", "").strip(),
            "setup_tool":      fm.get("setup_tool", "").strip(),
            "setup_location":  fm.get("setup_location", "").strip(),
            "study_type":      fm.get("study_type", "").strip(),
            "estimated_days":  fm.get("estimated_days", "").strip(),
            "metrics":         clean_list_fm(fm.get("metrics", "[]")),
            "baseline":        fm.get("baseline", "").strip(),
            "outcome":         outcome,
            "outcome_label":   OUTCOME_LABEL.get(outcome, ""),
            "key_result":      fm.get("key_result", "").strip(),
            "date_planned":    fm.get("date_planned", "").strip(),
            "date_completed":  fm.get("date_completed", "").strip(),
            "estimated_hours": fm.get("estimated_hours", "").strip(),
            "objective":       get_section(t, "目标")[:200],
            "results":         get_section(t, "结果")[:300],
            "analysis":        get_section(t, "分析")[:200],
            "followup":        get_section(t, "后续")[:150],
            "_body_md": get_body_md(t),
            "_node_id": fm.get("experiment_id", f.stem),
            "_node_type": "experiment",
            "_node_title": fm.get("title", "(无标题)"),
        })
    out.sort(key=lambda x: (x["status"] not in ("running","planned"), x["status"] != "running"))
    return out

def build_graph_data(concepts, topics, papers, ideas=None, methods=None, experiments=None):
    if ideas is None: ideas = []
    nodes = []
    edges = []
    seen_nodes = set()
    seen_edges = set()

    concept_name_to_id = {c["name"]: c["id"] for c in concepts}

    # 统计每个节点的度数(用于节点大小)
    degree = {}

    def add_edge(src, tgt, etype, label):
        eid = f"{src}~~{tgt}"
        rev = f"{tgt}~~{src}"
        if eid not in seen_edges and rev not in seen_edges:
            edges.append({"data": {"id": eid, "source": src, "target": tgt,
                                   "type": etype, "label": label}})
            seen_edges.add(eid)
            degree[src] = degree.get(src, 0) + 1
            degree[tgt] = degree.get(tgt, 0) + 1

    for c in concepts:
        degree[c["id"]] = degree.get(c["id"], 0)
    for t in topics:
        degree[t["id"]] = degree.get(t["id"], 0)
    for p in papers:
        degree[p["paper_id"]] = degree.get(p["paper_id"], 0)

    for c in concepts:
        for rel in c["related"]:
            tgt = rel if rel.startswith("concept_") else concept_name_to_id.get(rel)
            if tgt and tgt in {c2["id"] for c2 in concepts}:
                add_edge(c["id"], tgt, "related", "关联")

    topic_name_map = {t["name"]: t["id"] for t in topics}
    for t in topics:
        for cid in t["concepts"]:
            if any(c["id"] == cid for c in concepts):
                add_edge(t["id"], cid, "topic_concept", "包含")

    for p in papers:
        # 论文 → 话题
        for tname in p.get("topics", []):
            tid = topic_name_map.get(tname)
            if tid:
                add_edge(p["paper_id"], tid, "paper_topic", "属于")
        # 论文 → 核心概念(从 paper_md 的 [[]] 提取,支持带前缀山类型)
        # 格式:[[concept_xxx|introduces]] [[concept_yyy|extends]] [[concept_zzz]](默认 uses)
        _etype_map = {"introduces": "提出", "uses": "应用", "extends": "扩展", "critiques": "批评"}
        _etype_color_key = {"introduces": "paper_introduces", "uses": "paper_uses",
                            "extends": "paper_extends", "critiques": "paper_critiques"}
        for cref in p.get("core_concepts", []):
            # 判断是否带 | 类型标注
            if "|" in cref:
                cref_id, etype = cref.split("|", 1)
                etype = etype.strip().lower()
            else:
                cref_id, etype = cref, "uses"
            etype = etype if etype in _etype_map else "uses"
            cid = cref_id if cref_id.startswith("concept_") else concept_name_to_id.get(cref_id)
            if cid and any(c["id"] == cid for c in concepts):
                add_edge(p["paper_id"], cid, _etype_color_key[etype], _etype_map[etype])

    # 构建节点(含度数)
    for c in concepts:
        d = degree.get(c["id"], 0)
        nodes.append({"data": {
            "id": c["id"], "label": c["name"][:16] + ("..." if len(c["name"]) > 16 else ""), "fullLabel": c["name"], "type": "concept",
            "degree": d,
            "summary": c["summary"][:120],
            "definition": c["definition"][:200],
            "role": c["role"][:150],
            "sources": c["sources"][:100],
            "source_paper_ids": c["source_paper_ids"],
        }})
    for t in topics:
        d = degree.get(t["id"], 0)
        nodes.append({"data": {
            "id": t["id"], "label": t["name"][:16] + ("..." if len(t["name"]) > 16 else ""), "fullLabel": t["name"], "type": "topic",
            "degree": d,
            "summary": t["overview"][:120],
            "papers": t["papers"],
            "concepts": [c.replace("concept_","") for c in t["concepts"]],
        }})
    for p in papers:
        d = degree.get(p["paper_id"], 0)
        nodes.append({"data": {
            "id": p["paper_id"],
            "label": p["title"][:28] + ("..." if len(p["title"]) > 28 else ""),
            "fullTitle": p["title"],
            "type": "paper",
            "degree": d,
            "summary": p.get("research_question","")[:120],
            "authors": p.get("authors",""),
            "year": str(p.get("year","")),
            "core_concepts": p.get("core_concepts",[]),
        }})


    for idea in ideas:
        iid = idea["idea_id"]
        degree[iid] = degree.get(iid, 0)
        for cid in idea.get("origin_concepts", []):
            if any(c["id"] == cid for c in concepts):
                add_edge(iid, cid, "idea_concept", "来源概念")
        for pid in idea.get("origin_papers", []):
            if any(p["paper_id"] == pid for p in papers):
                add_edge(iid, pid, "idea_paper", "受启发")
        for gid in idea.get("origin_gaps", []):
            if any(c["id"] == gid for c in concepts) or any(t["id"] == gid for t in topics):
                add_edge(iid, gid, "idea_gap", "填补缺口")
        d = degree.get(iid, 0)
        nodes.append({"data": {
            "id":           iid,
            "label":        idea["title"][:22] + ("..." if len(idea["title"]) > 22 else ""),
            "fullLabel":    idea["title"],
            "type":         "idea",
            "degree":       d,
            "status":       idea["status"],
            "status_label": idea["status_label"],
            "summary":      idea.get("motivation", "")[:120],
            "hypothesis":   idea.get("hypothesis", "")[:120],
            "priority":     idea["priority"],
            "novelty_score": idea["novelty_score"],
        }})

    # 方法页节点和边
    if methods is None: methods = []
    for m in methods:
        mid = m["method_id"]
        degree[mid] = degree.get(mid, 0)
        # 方法 → 来源论文
        for pid in m.get("source_papers", []):
            if any(p["paper_id"] == pid for p in papers):
                add_edge(mid, pid, "method_paper", "来自")
        # 方法 → 父方法
        for pmid in m.get("parent_methods", []):
            if any(m2["method_id"] == pmid for m2 in methods):
                add_edge(pmid, mid, "method_parent", "子方法")
        d = degree.get(mid, 0)
        nodes.append({"data": {
            "id":          mid,
            "label":       m["name"][:20] + ("..." if len(m["name"]) > 20 else ""),
            "fullLabel":   m["name"],
            "type":        "method",
            "degree":      d,
            "method_type": m["method_type"],
            "type_label":  m["type_label"],
            "summary":     m.get("background", "")[:120],
            "mechanism":   m.get("mechanism", "")[:150],
            "limitations": m.get("limitations", "")[:120],
            "code_repo":   m.get("code_repo", ""),
        }})

    # 实验页节点和边
    if experiments is None: experiments = []
    for e in experiments:
        eid = e["experiment_id"]
        degree[eid] = degree.get(eid, 0)
        # 实验 → 关联想法
        lid = e.get("linked_idea", "")
        if lid and any(i["idea_id"] == lid for i in ideas):
            add_edge(eid, lid, "exp_idea", "验证")
        d = degree.get(eid, 0)
        nodes.append({"data": {
            "id":            eid,
            "label":         e["title"][:22] + ("..." if len(e["title"]) > 22 else ""),
            "fullLabel":     e["title"],
            "type":          "experiment",
            "degree":        d,
            "status":        e["status"],
            "status_label":  e["status_label"],
            "outcome":       e.get("outcome", ""),
            "outcome_label": e.get("outcome_label", ""),
            "summary":       e.get("hypothesis", "")[:120],
            "key_result":    e.get("key_result", "")[:150],
            "linked_idea":   lid,
        }})

    return nodes, edges

# ─── CSS ─────────────────────────────────────────────────────────────────────

CSS = """
/* ── 全局基础── */
*{box-sizing:border-box;margin:0;padding:0}
:root{
  --primary:#615fff;--border:#e4e4e7;--foreground:#171717;--card:#ffffff;
  --secondary:#f4f4f5;--secondary-fg:#52525c;--muted-fg:#828287;
  --wiki-paper:#4361ee;--wiki-concept:#9b5de5;--wiki-topic:#00b4d8;
  --shadow:0 1.5px 5px rgba(63,63,70,.06),0 1px 1px rgba(63,63,70,.06);
  --radius-xl:27.2px;--radius-md:19.2px;--radius-full:9999px;
}
body{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei','Segoe UI',Roboto,sans-serif;background:#f6f6fb;color:var(--foreground);min-width:960px}
a{color:inherit;text-decoration:none}
/* ── 页头 ── */
.header{background:var(--card);border-bottom:1px solid var(--border);padding:16px 24px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.header h1{font-size:1rem;font-weight:600;color:var(--foreground)}
.stats{display:flex;gap:8px;flex-wrap:wrap}
.stat{background:var(--secondary);border-radius:var(--radius-full);padding:3px 12px;font-size:.78rem;color:var(--secondary-fg)}
.stat b{color:var(--primary);font-weight:600}
/* ── 工具栏 / Tab ── */
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:12px 24px;background:var(--card);border-bottom:1px solid var(--border)}
.toolbar-left{display:flex;align-items:center;gap:4px;flex:1;flex-wrap:wrap}
.toolbar-right{display:flex;align-items:center;gap:8px;flex-shrink:0}
.search-bar{width:240px;padding:6px 14px;border:1px solid var(--border);border-radius:var(--radius-md);font-size:.88rem;outline:none;background:var(--card);transition:border-color .15s,box-shadow .15s}
.search-bar:focus{border-color:var(--primary);box-shadow:0 0 0 3px rgba(97,95,255,.12)}
/* 分段选择器风格 Tab */
.tabs{display:inline-flex;align-items:center;gap:4px;padding:4px;border-radius:var(--radius-md);background:var(--secondary);flex-shrink:0}
.tab-btn{padding:4px 14px;border:none;background:transparent;cursor:pointer;font-size:.84rem;color:var(--secondary-fg);font-weight:600;border-radius:17.2px;opacity:.56;transition:.15s;white-space:nowrap}
.tab-btn.active{background:var(--card);color:var(--secondary-fg);opacity:1;box-shadow:var(--shadow)}
/* ── 筛选栏 ── */
.filters{display:flex;gap:6px;flex-wrap:wrap;padding:10px 24px;background:var(--card);border-bottom:1px solid var(--border)}
.filter-btn{padding:0 14px;min-height:28px;border:1px solid var(--border);border-radius:var(--radius-full);background:var(--card);cursor:pointer;font-size:.8rem;color:var(--secondary-fg);transition:.15s;white-space:nowrap}
.filter-btn.active{background:var(--primary);color:#fff;border-color:var(--primary)}

/* ── 卡片网格 ── */
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px;padding:16px 24px 24px}
.card{background:var(--card);border-radius:var(--radius-xl);padding:16px;border:1px solid var(--border);border-top:2px solid var(--primary);box-shadow:none;transition:box-shadow .18s,transform .18s;min-width:0;word-break:break-word;overflow-wrap:break-word;cursor:pointer;display:grid;align-content:start;gap:10px}
.card:hover{box-shadow:0 4px 16px rgba(63,63,70,.10);transform:translateY(-2px)}
.card.hidden{display:none}
.card.paper-card{border-top-color:var(--wiki-paper)}
.card.concept-card{border-top-color:var(--wiki-concept)}
.card.topic-card{border-top-color:var(--wiki-topic)}
.card.idea-card{border-top-color:#f97316}
.card.method-card{border-top-color:#2563eb}
.card.experiment-card{border-top-color:#059669}
/* ── 卡片内部布局 ── */
.card-top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.badge{font-size:.72rem;padding:0 10px;min-height:22px;display:inline-flex;align-items:center;border-radius:var(--radius-full);font-weight:600;white-space:nowrap}
.badge-paper{background:color-mix(in srgb,var(--wiki-paper) 12%,#fff);color:var(--wiki-paper)}
.badge-concept{background:color-mix(in srgb,var(--wiki-concept) 12%,#fff);color:var(--wiki-concept)}
.badge-topic{background:color-mix(in srgb,var(--wiki-topic) 12%,#fff);color:var(--wiki-topic)}
.badge-idea{background:#fff7ed;color:#ea580c}
.badge-method{background:#eff6ff;color:#2563eb}
.badge-experiment{background:#ecfdf5;color:#059669}
.card-id{color:color-mix(in srgb,var(--muted-fg) 44%,#fff);font-size:.72rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card-title{font-size:15px;font-weight:600;line-height:24px;color:var(--foreground);overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.card-sub{color:var(--muted-fg);font-size:12px;line-height:16px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.card-source{color:var(--muted-fg);font-size:.72rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%;display:block}
/* tldr 引语框 —— 对齐 wiki-card-quote */
.card-tldr{font-size:13px;color:var(--secondary-fg);line-height:20px;padding-left:10px;border-left:2px solid color-mix(in srgb,var(--wiki-concept) 56%,#fff);overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical}
/* 重要性星级 */
.imp-row{display:flex;align-items:center;gap:6px}
.stars{letter-spacing:1px;font-size:.82rem}
.imp-1 .stars{color:#d1d5db}.imp-2 .stars{color:#93c5fd}.imp-3 .stars{color:#fbbf24}.imp-4 .stars{color:#f97316}.imp-5 .stars{color:#ef4444}
.imp-chip{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;border-radius:var(--radius-full);font-size:.68rem;font-weight:600;white-space:nowrap}
.imp-chip-1{background:var(--secondary);color:var(--secondary-fg)}
.imp-chip-2{background:#dbeafe;color:#1e40af}
.imp-chip-3{background:#fef9c3;color:#a16207}
.imp-chip-4{background:#fed7aa;color:#c2410c}
.imp-chip-5{background:#fecaca;color:#b91c1c}
/* 平铺小标签 */
.contrib-tag{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;background:#f0fdf4;color:#166534;border-radius:var(--radius-full);font-size:.68rem;font-weight:600;white-space:nowrap}
.method-tag{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;background:#eff6ff;color:#1e40af;border-radius:var(--radius-full);font-size:.68rem;white-space:nowrap}
.code-link{font-size:.72rem;color:var(--primary);text-decoration:none;display:inline-flex;align-items:center;gap:3px}
.code-link:hover{text-decoration:underline}
.quality-badge{font-size:.65rem;font-weight:700;padding:1px 6px;border-radius:var(--radius-full)}
.quality-A{background:#dcfce7;color:#166534}.quality-B{background:#fef9c3;color:#854d0e}.quality-C{background:var(--secondary);color:var(--secondary-fg)}.quality-F{background:#fee2e2;color:#991b1b}
/* 章节标题 / 正文 */
.sl{font-size:.7rem;font-weight:600;color:var(--wiki-paper);letter-spacing:.02em;text-transform:uppercase;margin-top:6px}
.sb{font-size:13px;color:var(--secondary-fg);line-height:20px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical}
/* Tags 行 */
.tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px}
.tag{border-radius:var(--radius-full);padding:0 10px;min-height:24px;display:inline-flex;align-items:center;font-size:.72rem;cursor:pointer;transition:opacity .15s;white-space:nowrap}
.tag:hover{opacity:.75}
.tag-topic{background:color-mix(in srgb,var(--wiki-paper) 10%,#fff);color:var(--wiki-paper)}
.tag-concept{background:color-mix(in srgb,var(--wiki-concept) 10%,#fff);color:var(--wiki-concept)}
.tag-paper{background:color-mix(in srgb,var(--wiki-topic) 10%,#fff);color:var(--wiki-topic)}
/* 无结果 */
.no-result{text-align:center;color:var(--muted-fg);padding:60px 24px;grid-column:1/-1;font-size:.93rem;border:1px dashed var(--border);border-radius:var(--radius-xl);background:color-mix(in srgb,#fff 90%,var(--secondary))}
/* 构想卡犹质 */
.idea-status{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;border-radius:var(--radius-full);font-size:.68rem;font-weight:600;white-space:nowrap}
.idea-status-proposed{background:#fef9c3;color:#a16207}
.idea-status-in_progress{background:#dbeafe;color:#1d4ed8}
.idea-status-tested{background:#d1fae5;color:#065f46}
.idea-status-validated{background:#dcfce7;color:#166534}
.idea-status-failed{background:#fee2e2;color:#991b1b}
.idea-priority{display:inline-flex;align-items:center;gap:3px;font-size:.78rem;letter-spacing:1px}
.idea-priority-high{color:#ef4444}.idea-priority-mid{color:#f97316}.idea-priority-low{color:#9ca3af}
.novelty-chip{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;border-radius:var(--radius-full);font-size:.68rem;font-weight:600;background:#fef3c7;color:#b45309;white-space:nowrap}
.venue-chip{display:inline-flex;align-items:center;padding:0 8px;min-height:20px;border-radius:var(--radius-full);font-size:.68rem;background:#f0f9ff;color:#0369a1;border:1px solid #bae6fd;white-space:nowrap}
/* 知识缺口 checklist */
.gap-list{list-style:none;padding:0;margin:0}
.gap-list li{display:flex;align-items:flex-start;gap:6px;font-size:13px;color:var(--secondary-fg);line-height:1.5;padding:2px 0}
.gap-check{width:13px;height:13px;border:1.5px solid color-mix(in srgb,var(--wiki-concept) 56%,#fff);border-radius:3px;flex-shrink:0;margin-top:2px;background:#faf5ff}
.gap-list li span{overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.footer{text-align:center;color:var(--muted-fg);font-size:.76rem;padding:20px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px;padding:0 16px 20px}
.card{background:#fff;border-radius:12px;padding:16px;box-shadow:0 2px 8px rgba(0,0,0,.06);transition:.18s;border-left:3px solid transparent;min-width:0;word-break:break-word;overflow-wrap:break-word}
.card:hover{box-shadow:0 5px 18px rgba(0,0,0,.12);transform:translateY(-2px)}
.card.hidden{display:none}
.card.paper-card{border-left-color:#4361ee}
.card.concept-card{border-left-color:#7b2d8b}
.card.topic-card{border-left-color:#0096c7}
.card-top{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:7px}
.badge{font-size:.7rem;padding:2px 8px;border-radius:10px;font-weight:600;white-space:nowrap}
.badge-paper{background:#eef2ff;color:#4361ee}
.badge-concept{background:#f5e8ff;color:#7b2d8b}
.badge-topic{background:#e0f5ff;color:#0096c7}
.card-id{color:#bbb;font-size:.74rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:120px}
.card-title{font-size:.97rem;font-weight:700;line-height:1.4;margin-bottom:4px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.card-sub{color:#777;font-size:.8rem;margin-bottom:3px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-all}
.card-source{color:#999;font-size:.74rem;font-style:italic;margin-bottom:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%;display:block;cursor:default}
.card-tldr{font-size:.85rem;color:#1f2937;line-height:1.55;margin-bottom:8px;padding:6px 10px;background:#faf5ff;border-left:3px solid #a855f7;border-radius:0 6px 6px 0;overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical}
.imp-row{display:flex;align-items:center;gap:6px;margin-bottom:5px}
.stars{letter-spacing:1px;font-size:.84rem}
.imp-1 .stars{color:#d1d5db}
.imp-2 .stars{color:#93c5fd}
.imp-3 .stars{color:#fbbf24}
.imp-4 .stars{color:#f97316}
.imp-5 .stars{color:#ef4444}
.imp-chip{display:inline-block;padding:1px 7px;border-radius:999px;font-size:.68rem;font-weight:700;white-space:nowrap}
.imp-chip-1{background:#f1f5f9;color:#64748b}
.imp-chip-2{background:#dbeafe;color:#1e40af}
.imp-chip-3{background:#fef9c3;color:#a16207}
.imp-chip-4{background:#fed7aa;color:#c2410c}
.imp-chip-5{background:#fecaca;color:#b91c1c}
.contrib-tag{display:inline-block;background:#f0fdf4;color:#166534;border:1px solid #bbf7d0;border-radius:999px;font-size:.68rem;padding:1px 7px;margin:2px 2px 0 0;font-weight:600;white-space:nowrap}
.method-tag{display:inline-block;background:#eff6ff;color:#1e40af;border:1px solid #bfdbfe;border-radius:999px;font-size:.68rem;padding:1px 7px;margin:2px 2px 0 0;white-space:nowrap}
.code-link{font-size:.74rem;color:#6366f1;text-decoration:none;display:inline-flex;align-items:center;gap:3px;margin-top:4px}
.code-link:hover{text-decoration:underline}
.quality-badge{font-size:.65rem;font-weight:700;padding:1px 5px;border-radius:5px;margin-left:4px}
.quality-A{background:#dcfce7;color:#166534}.quality-B{background:#fef9c3;color:#854d0e}.quality-C{background:#f1f5f9;color:#64748b}.quality-F{background:#fee2e2;color:#991b1b}
.sl{font-size:.68rem;font-weight:700;color:#4361ee;text-transform:uppercase;margin-top:8px;margin-bottom:2px}
.sb{font-size:.81rem;color:#555;line-height:1.5;overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical}
.tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}
.tag{border-radius:12px;padding:2px 9px;font-size:.71rem;cursor:pointer;transition:.15s}
.tag:hover{opacity:.75}
.tag-topic{background:#eef2ff;color:#4361ee}
.tag-concept{background:#f5e8ff;color:#7b2d8b}
.tag-paper{background:#e0f5ff;color:#0096c7}
.no-result{text-align:center;color:#aaa;padding:50px;grid-column:1/-1;font-size:1rem}
.card.idea-card{border-left-color:#f97316}
.badge-idea{background:#fff7ed;color:#c2410c}
.idea-status{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.68rem;font-weight:700;white-space:nowrap}
.idea-status-proposed{background:#fef9c3;color:#a16207}
.idea-status-in_progress{background:#dbeafe;color:#1d4ed8}
.idea-status-tested{background:#d1fae5;color:#065f46}
.idea-status-validated{background:#dcfce7;color:#166534}
.idea-status-failed{background:#fee2e2;color:#991b1b}
.idea-priority{display:inline-flex;align-items:center;gap:3px;font-size:.78rem;letter-spacing:1px}
.idea-priority-high{color:#ef4444}
.idea-priority-mid{color:#f97316}
.idea-priority-low{color:#94a3b8}
.novelty-chip{display:inline-block;padding:1px 7px;border-radius:999px;font-size:.68rem;font-weight:700;background:#fef3c7;color:#b45309;white-space:nowrap}
.venue-chip{display:inline-block;padding:1px 7px;border-radius:999px;font-size:.68rem;background:#f0f9ff;color:#0369a1;border:1px solid #bae6fd;white-space:nowrap}.gap-list{list-style:none;padding:0;margin:0}
.gap-list li{display:flex;align-items:flex-start;gap:6px;font-size:.81rem;color:#555;line-height:1.5;padding:2px 0}
.gap-check{width:14px;height:14px;border:1.5px solid #c084dc;border-radius:3px;flex-shrink:0;margin-top:2px;background:#faf5ff}
.gap-list li span{overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.footer{text-align:center;color:#ccc;font-size:.76rem;padding:16px}

/* ── 详情页覆盖层 ── */
#detail-page{display:none;position:fixed;inset:0;z-index:9999;background:#f6f6fb;overflow-y:auto;padding:0}
#detail-page.open{display:block}
.dp-header{position:sticky;top:0;z-index:10;background:var(--card);border-bottom:1px solid var(--border);padding:12px 24px;display:flex;align-items:center;gap:12px;box-shadow:var(--shadow)}
.dp-back{padding:0 14px;min-height:32px;border:1px solid var(--border);border-radius:var(--radius-md);background:var(--card);cursor:pointer;font-size:.84rem;color:var(--foreground);font-weight:600;transition:.15s;flex-shrink:0}
.dp-back:hover{background:var(--secondary)}
.dp-type-badge{font-size:.72rem;padding:0 10px;min-height:22px;display:inline-flex;align-items:center;border-radius:var(--radius-full);font-weight:600;flex-shrink:0}
.dp-title{font-size:1rem;font-weight:600;color:var(--foreground);flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dp-body{max-width:860px;margin:28px auto;padding:0 24px 60px}
.dp-body h1,.dp-body h2,.dp-body h3{color:var(--foreground);line-height:1.4;margin:20px 0 8px}
.dp-body h2{font-size:1.05rem;border-bottom:1px solid var(--border);padding-bottom:6px;font-weight:600}
.dp-body h3{font-size:.95rem;color:var(--secondary-fg)}
.dp-body p{line-height:1.75;color:var(--secondary-fg);margin-bottom:10px;font-size:.93rem}
.dp-body ul,.dp-body ol{padding-left:1.4em;margin-bottom:10px}
.dp-body li{line-height:1.7;color:var(--secondary-fg);font-size:.93rem}
.dp-body code{background:var(--secondary);border-radius:4px;padding:1px 5px;font-size:.85em;color:var(--secondary-fg)}
.dp-body pre{background:#1e293b;border-radius:12px;padding:14px 18px;overflow-x:auto;margin-bottom:14px}
.dp-body pre code{background:none;color:#e2e8f0;font-size:.83em}
.dp-body blockquote{border-left:3px solid color-mix(in srgb,var(--primary) 30%,#fff);padding-left:14px;color:var(--muted-fg);margin:10px 0}
.dp-body table{width:100%;border-collapse:collapse;margin-bottom:14px;font-size:.87rem}
.dp-body th{background:var(--secondary);text-align:left;padding:6px 12px;border:1px solid var(--border);font-weight:600}
.dp-body td{padding:6px 12px;border:1px solid var(--border)}
.dp-body a.wikilink{color:var(--wiki-concept);text-decoration:underline;cursor:pointer}
.dp-body a.wikilink:hover{color:var(--primary)}

/* ── 知识图谱面板 ── */
#graph-panel{display:none;flex-direction:column;padding:0;height:calc(100vh - 220px);min-height:500px}
#graph-panel.active{display:flex}
.graph-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 16px;background:#fff;border-bottom:1px solid #e4e4e7}
.gbtn{padding:4px 12px;border:1px solid #e4e4e7;border-radius:17px;background:#fff;cursor:pointer;font-size:.8rem;color:#52525c;font-weight:500;transition:.15s;min-height:28px}
.gbtn.active,.gbtn:hover{background:#615fff;color:#fff;border-color:#615fff}
.graph-search{width:160px;padding:4px 12px;border:1px solid #e4e4e7;border-radius:19px;font-size:.82rem;outline:none;min-height:28px}
.graph-search:focus{border-color:#615fff;box-shadow:0 0 0 2px rgba(97,95,255,.15)}
.graph-legend{display:flex;flex-wrap:wrap;gap:8px;margin-left:auto;align-items:center}
.legend-item{display:flex;align-items:center;gap:4px;font-size:.72rem;color:#828287;white-space:nowrap}
.legend-dot{width:9px;height:9px;border-radius:50%;flex-shrink:0}
/* 图谱主体区：画布 + 右侧抽屉横向排列 */
.graph-body{display:flex;flex:1;overflow:hidden;border-top:1px solid #e4e4e7}
.cy-wrap{position:relative;flex:1;background:#f4f4f5;overflow:hidden;transition:flex .25s ease}
#cy{position:absolute;inset:0}
#cy-tooltip{display:none;position:absolute;z-index:999;background:rgba(255,255,255,.97);color:#171717;padding:8px 10px;border-radius:4px;font-size:.8rem;max-width:260px;pointer-events:none;line-height:1.5;box-shadow:0 1.5px 5px rgba(63,63,70,.08),0 1px 1px rgba(63,63,70,.06);border:1px solid #e4e4e7}
/* ── 图谱右侧节点抽屉 ── */
#graph-drawer{width:0;min-width:0;flex-shrink:0;background:#fff;border-left:1px solid #e4e4e7;overflow:hidden;display:flex;flex-direction:column;transition:width .25s ease,min-width .25s ease}
#graph-drawer.open{width:340px;min-width:280px}
.gd-header{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid #e4e4e7;background:#fafafa;flex-shrink:0}
.gd-type-badge{font-size:.7rem;padding:2px 9px;border-radius:9999px;font-weight:600;line-height:1.6}
.gd-close{background:none;border:none;cursor:pointer;font-size:1.1rem;color:#828287;padding:2px 6px;border-radius:6px;line-height:1;transition:.15s}
.gd-close:hover{background:#f4f4f5;color:#171717}
.gd-body{flex:1;overflow-y:auto;padding:16px}
.gd-title{font-size:.98rem;font-weight:700;color:#171717;margin-bottom:10px;line-height:1.4}
.gd-card-content{font-size:.84rem;color:#52525c;line-height:1.65}
.gd-card-content .tag{display:inline-block;font-size:.7rem;padding:1px 8px;border-radius:9999px;margin:2px 3px 2px 0;font-weight:500}
.gd-card-content .tag-topic{background:#e0f5ff;color:#0096c7}
.gd-card-content .tag-concept{background:#f5e8ff;color:#7b2d8b}
.gd-card-content .tag-idea{background:#fff7ed;color:#c2410c}
.gd-card-content .tag-method{background:#eff6ff;color:#1d4ed8}
.gd-card-content .gd-section{margin-bottom:10px}
.gd-card-content .gd-section-label{font-size:.72rem;font-weight:700;color:#a1a1aa;text-transform:uppercase;letter-spacing:.04em;margin-bottom:3px}
.gd-footer{flex-shrink:0;padding:12px 16px;border-top:1px solid #e4e4e7;background:#fafafa}
.gd-detail-btn{display:block;width:100%;padding:9px 0;background:#615fff;color:#fff;border:none;border-radius:10px;font-size:.88rem;font-weight:600;cursor:pointer;text-align:center;transition:.15s}
.gd-detail-btn:hover{background:#4f4edb}
.gd-imp{font-size:.82rem;color:#f59e0b;margin-bottom:8px;letter-spacing:.05em}
.gd-sec-body{font-size:.83rem;color:#52525c;line-height:1.6}
.gd-tags{margin-top:3px;display:flex;flex-wrap:wrap;gap:3px}
"""

# ─── 工具函数 + 卡片 HTML ─────────────────────────────────────────────────────

def esc(s):
    return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace('"',"&quot;")

def paper_card(p, concept_name_map):
    topics_html = "".join(f'<span class="tag tag-topic">{esc(t)}</span>' for t in p.get("topics",[]))
    concept_tags = ""
    for cref in p.get("core_concepts", []):
        cname = concept_name_map.get(cref, cref.replace("concept_",""))
        concept_tags += f'<span class="tag tag-concept" onclick="highlightNode(\'{esc(cref)}\')" title="查看概念">{esc(cname)}</span>'
    imp = p.get("importance", 3)
    imp_labels = {1: "参考", 2: "背景", 3: "相关", 4: "重要", 5: "核心"}
    imp_chip_html = f'<span class="imp-chip imp-chip-{imp}">{imp_labels.get(imp, imp)}</span>'
    stars_html = '<span class="stars">' + '★' * imp + '☆' * (5 - imp) + '</span>'
    contrib_html = "".join(f'<span class="contrib-tag">{esc(ct)}</span>' for ct in p.get("contribution_type",[]))
    method_html  = "".join(f'<span class="method-tag">{esc(m)}</span>' for m in p.get("methods",[]))
    meta_tags = contrib_html + method_html
    q = p.get("quality", "")
    quality_html = f'<span class="quality-badge quality-F">⚠️ 提取失败</span>' if q == "F" else ""
    tldr = p.get("tldr", "")
    tldr_html = f'<div class="card-tldr" title="{esc(tldr)}">💡 {esc(tldr)}</div>' if tldr else ""
    lim = esc(p.get("limitations", "")[:200])
    lim_html = f'<div class="sl">局限性</div><div class="sb">{lim}</div>' if lim and lim != "-" else ""
    oq = esc(p.get("open_questions", "")[:200])
    oq_html = f'<div class="sl">开放问题</div><div class="sb">{oq}</div>' if oq and oq != "-" else ""
    code_url = p.get("code_url", "")
    code_html = f'<a class="code-link" href="{esc(code_url)}" target="_blank">💻 代码</a>' if code_url else ""
    _sp = p.get("source_path", "")
    if _sp:
        import os as _os
        _sp_clean = _sp.replace("\\\\", "\\")  # 还原 frontmatter 转义的 \\\\ → \\
        _fname = _os.path.basename(_sp_clean)
        src_html = f'<div class="card-source" title="{esc(_sp_clean)}">📁 {esc(_fname)}</div>'
    else:
        src_html = ""
    rq = esc(p.get("research_question","-")[:200])
    kf = esc(p.get("key_findings","-")[:260])
    return (
        f'<div class="card paper-card" data-kind="paper" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-topics="{esc(" ".join(p.get("topics",[])))}"'
        f' data-search="{esc(p.get("title",""))} {esc(p.get("authors",""))} {esc(p.get("research_question",""))}"'
        f' id="card-{esc(p.get("paper_id",""))}">'
        f'<div class="card-top"><span class="badge badge-paper">论文</span>'
        f'{quality_html}'
        f'<span class="card-id">{esc(p.get("paper_id",""))}</span></div>'
        f'<div class="card-title">{esc(p.get("title","(无标题)"))}</div>'
        f'<div class="card-sub">{esc(p.get("authors",""))} · {esc(str(p.get("year","")))} · {esc(p.get("source",""))}</div>'
        f'<div class="imp-row imp-{imp}">{stars_html}{imp_chip_html}</div>'
        f'{tldr_html}'
        f'{src_html}'
        f'{"<div class=tags style=margin-bottom:6px>" + meta_tags + "</div>" if meta_tags else ""}'
        f'<div class="sl">研究问题</div><div class="sb">{rq}</div>'
        f'<div class="sl">关键发现</div><div class="sb">{kf}</div>'
        f'{lim_html}'
        f'{oq_html}'
        f'{"<div class=sl>关联概念</div><div class=tags>" + concept_tags + "</div>" if concept_tags else ""}'
        f'{code_html}'
        f'<div class="tags" style="margin-top:6px">{topics_html}</div>'
        f'</div>'
    )


def concept_card(c):
    related_html = "".join(f'<span class="tag tag-concept" onclick="highlightNode(\'{esc(r)}\')">{esc(r.replace("concept_",""))}</span>' for r in c.get("related",[]))
    # 来源论文 tag
    src_tags = "".join(
        f'<span class="tag tag-paper" onclick="scrollToCard(\'card-{esc(pid)}\')">{esc(pid)}</span>'
        for pid in c.get("source_paper_ids", [])
    )
    return (
        f'<div class="card concept-card" data-kind="concept" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-topics=""'
        f' id="card-{esc(c.get("id",""))}"'
        f' data-search="{esc(c.get("name",""))} {esc(c.get("summary",""))} {esc(c.get("definition",""))}">'
        f'<div class="card-top"><span class="badge badge-concept">概念</span>'
        f'<span class="card-id">{esc(c.get("id",""))}</span></div>'
        f'<div class="card-title">{esc(c.get("name",""))}</div>'
        f'<div class="sl">定义</div><div class="sb">{esc(c.get("definition","-")[:200])}</div>'
        f'<div class="sl">在领域中的作用</div><div class="sb">{esc(c.get("role","-"))}</div>'
        f'{"<div class=sl>关联概念</div><div class=tags>" + related_html + "</div>" if related_html else ""}'
        f'{"<div class=sl>来源论文</div><div class=tags>" + src_tags + "</div>" if src_tags else ""}'
        f'</div>'
    )

def idea_card(idea):
    status   = idea.get("status", "proposed")
    priority = idea.get("priority", 3)
    novelty  = idea.get("novelty_score", 0)
    STATUS_COLOR = {
        "proposed":    ("#f97316", "#fff7ed"),
        "in_progress": ("#0891b2", "#ecfeff"),
        "tested":      ("#7c3aed", "#faf5ff"),
        "validated":   ("#059669", "#ecfdf5"),
        "failed":      ("#dc2626", "#fef2f2"),
    }
    sc, sbg = STATUS_COLOR.get(status, ("#6b7280", "#f9fafb"))
    if priority >= 4:   pri_cls, pri_icon = "high", "🔥"
    elif priority >= 3: pri_cls, pri_icon = "mid",  "⚡"
    else:               pri_cls, pri_icon = "low",  "💤"
    pri_html     = f'<span class="idea-priority idea-priority-{pri_cls}" title="优先级 {priority}/5">{pri_icon} P{priority}</span>'
    novelty_html = f'<span class="novelty-chip" title="新颖度">✨N{novelty}</span>' if novelty else ""
    venue        = idea.get("target_venue", "")
    venue_html   = f'<span class="venue-chip">🎯 {esc(venue)}</span>' if venue else ""
    op_tags = "".join(
        f'<span class="tag tag-paper" onclick="scrollToCard(\'card-{esc(p)}\')">{esc(p)}</span>'
        for p in idea.get("origin_papers", [])
    )
    oc_tags = "".join(
        f'<span class="tag tag-concept" onclick="highlightNode(\'{esc(c)}\')">{esc(c.replace("concept_",""))}</span>'
        for c in idea.get("origin_concepts", [])
    )
    og_tags = "".join(
        f'<span class="tag" style="background:#fef9c3;color:#854d0e"'
        f' onclick="scrollToCard(\'card-{esc(g)}\')" title="知识缺口">⚠ {esc(g.replace("concept_","").replace("topic_",""))}</span>'
        for g in idea.get("origin_gaps", [])
    )
    exp_tags = "".join(
        f'<span class="tag" style="background:#ecfdf5;color:#065f46"'
        f' onclick="scrollToCard(\'card-{esc(e)}\')" title="关联实验">🧪 {esc(e)}</span>'
        for e in idea.get("linked_experiments", [])
    )
    tags_html = "".join(
        f'<span class="tag" style="background:#fff7ed;color:#c2410c">{esc(t)}</span>'
        for t in idea.get("tags", [])[:5]
    )
    motivation      = esc(idea.get("motivation",      "-")[:180])
    hypothesis      = esc(idea.get("hypothesis",      "-")[:220])
    approach        = esc(idea.get("approach",        "")[:180])
    risks           = esc(idea.get("risks",           "")[:180])
    pilot_result    = esc(idea.get("pilot_result",    "")[:200])
    lessons_learned = esc(idea.get("lessons_learned", "")[:200])
    failure_reason  = esc(idea.get("failure_reason",  ""))
    date_str = esc(idea.get("date_proposed", ""))
    if idea.get("date_resolved"):
        date_str += f' → {esc(idea["date_resolved"])}'
    return (
        f'<div class="card idea-card" data-kind="idea" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-status="{esc(status)}"'
        f' id="card-{esc(idea.get("idea_id",""))}"'
        f' data-search="{esc(idea.get("title",""))} {esc(idea.get("origin",""))} {esc(idea.get("motivation",""))}">'
        f'<div class="card-top">'
        f'<span class="badge" style="background:{sbg};color:{sc};font-weight:700">💡 {esc(idea.get("status_label", status))}</span>'
        f'<span class="card-id">{esc(idea.get("idea_id",""))}</span></div>'
        f'<div class="card-title">{esc(idea.get("title","(无标题)"))}</div>'
        f'<div class="imp-row" style="gap:6px;margin-bottom:8px">{pri_html}{novelty_html}{venue_html}</div>'
        f'<div class="sl">研究动机</div><div class="sb">{motivation}</div>'
        f'<div class="sl">核心假设</div><div class="sb">{hypothesis}</div>'
        f'{"<div class=sl>方法草图</div><div class=sb>" + approach + "</div>" if approach and approach != "-" else ""}'
        f'{"<div class=sl>风险</div><div class=sb style=color:#b45309>" + risks + "</div>" if risks and risks != "-" else ""}'
        f'{"<div class=sl>初步结果</div><div class=sb style=color:#059669>" + pilot_result + "</div>" if pilot_result else ""}'
        f'{"<div class=sl>经验教训</div><div class=sb style=color:#7c3aed>" + lessons_learned + "</div>" if lessons_learned else ""}'
        f'{"<div class=sl style=color:#dc2626>失败原因</div><div class=sb style=color:#dc2626>" + failure_reason + "</div>" if failure_reason else ""}'
        f'{"<div class=sl>来源知识缺口</div><div class=tags>" + og_tags + "</div>" if og_tags else ""}'
        f'{"<div class=sl>来源论文</div><div class=tags>" + op_tags + "</div>" if op_tags else ""}'
        f'{"<div class=sl>来源概念</div><div class=tags>" + oc_tags + "</div>" if oc_tags else ""}'
        f'{"<div class=sl>关联实验</div><div class=tags>" + exp_tags + "</div>" if exp_tags else ""}'
        f'{"<div class=tags style=margin-top:6px>" + tags_html + "</div>" if tags_html else ""}'
        f'{"<div class=sl style=color:#94a3b8>时间</div><div class=sb style=color:#94a3b8>" + date_str + "</div>" if date_str else ""}'
        f'</div>'
    )
def _gap_checklist(gap_text):
    """将知识缺口文本渲染为 checkbox 任务列表 HTML"""
    if not gap_text or gap_text.strip() == "-":
        return '<div class="sb">-</div>'
    items = [line.lstrip("- •").strip() for line in gap_text.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    if not items:
        return f'<div class="sb">{esc(gap_text[:200])}</div>'
    html = '<ul class="gap-list">'
    for item in items:
        html += f'<li><span class="gap-check"></span><span>{esc(item)}</span></li>'
    html += '</ul>'
    return html

def method_card(m):
    mtype = m.get("method_type", "other")
    type_label = m.get("type_label", mtype)
    TYPE_COLOR = {"architecture":"#1d4ed8","training":"#7c3aed","inference":"#0891b2",
                  "evaluation":"#065f46","data":"#92400e","benchmark":"#9f1239",
                  "system":"#374151","optimization":"#b45309","prompting":"#6d28d9",
                  "protocol":"#0f766e","other":"#6b7280"}
    color = TYPE_COLOR.get(mtype, "#6b7280")
    code_html = (f'<a href="{esc(m["code_repo"])}" target="_blank" style="color:#4361ee;font-size:.78rem">🔗 代码仓库</a>'
                 if m.get("code_repo") else "")
    parent_tags = "".join(
        f'<span class="tag" style="background:#eff6ff;color:#1d4ed8" onclick="scrollToCard(\'card-{esc(pm)}\')" >↑{esc(pm)}</span>'
        for pm in m.get("parent_methods", [])
    )
    child_tags = "".join(
        f'<span class="tag" style="background:#f0fdf4;color:#166534" onclick="scrollToCard(\'card-{esc(cm)}\')" >↓{esc(cm)}</span>'
        for cm in m.get("child_methods", [])
    )
    paper_tags = "".join(
        f'<span class="tag tag-paper" onclick="scrollToCard(\'card-{esc(pid)}\')">{esc(pid)}</span>'
        for pid in m.get("source_papers", [])
    )
    tags_html = "".join(f'<span class="tag" style="background:#faf5ff;color:#7c3aed">{esc(t)}</span>'
                        for t in m.get("tags", [])[:4])
    background  = esc(m.get("background",  "-")[:160])
    mechanism   = esc(m.get("mechanism",   "-")[:200])
    limitations = esc(m.get("limitations", "")[:160])
    return (
        f'<div class="card method-card" data-kind="method" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-method-type="{esc(mtype)}"'
        f' id="card-{esc(m["method_id"])}"'
        f' data-search="{esc(m["name"])} {esc(type_label)} {esc(m.get("background",""))}">' 
        f'<div class="card-top"><span class="badge badge-method" style="background:#eff6ff;color:{color}">{esc(type_label)}</span>'
        f'<span class="card-id">{esc(m["method_id"])}</span></div>'
        f'<div class="card-title">{esc(m["name"])}</div>'
        f'<div class="sl">问题背景</div><div class="sb">{background}</div>'
        f'<div class="sl">机制</div><div class="sb">{mechanism}</div>'
        f'{"<div class=sl>局限性</div><div class=sb>" + limitations + "</div>" if limitations and limitations != "-" else ""}'
        f'{"<div class=sl>代码</div><div class=sb>" + code_html + "</div>" if code_html else ""}'
        f'{"<div class=sl>来源论文</div><div class=tags>" + paper_tags + "</div>" if paper_tags else ""}'
        f'{"<div class=sl>上位方法</div><div class=tags>" + parent_tags + "</div>" if parent_tags else ""}'
        f'{"<div class=sl>子方法/变体</div><div class=tags>" + child_tags + "</div>" if child_tags else ""}'
        f'{"<div class=tags style=margin-top:6px>" + tags_html + "</div>" if tags_html else ""}'
        f'</div>'
    )

def experiment_card(e):
    status = e.get("status", "planned")
    outcome = e.get("outcome", "")
    STATUS_COLOR = {"planned":"#64748b","running":"#0891b2","completed":"#059669","abandoned":"#dc2626"}
    OUTCOME_ICON = {"succeeded":"✅","failed":"❌","inconclusive":"⚠️"}
    scolor = STATUS_COLOR.get(status, "#64748b")
    outcome_html = (f'<span title="{esc(e.get("outcome_label",""))}" style="margin-left:4px">{OUTCOME_ICON.get(outcome,"")}</span>'
                    if outcome else "")
    linked_idea_html = (
        f'<span class="tag tag-paper" style="background:#fff7ed;color:#c2410c" onclick="scrollToCard(\'card-{esc(e["linked_idea"])}\')">🧠 {esc(e["linked_idea"])}</span>'
        if e.get("linked_idea") else ""
    )
    STUDY_TYPE_CN = {"literature":"文献研究","case_study":"案例分析","survey":"问卷/访谈","simulation":"模拟/仿真","field":"实地调研","mixed":"混合方法"}
    study_type_label = STUDY_TYPE_CN.get(e.get("study_type",""), e.get("study_type",""))
    setup_parts = []
    if e.get("setup_method"):    setup_parts.append(f'📋 {esc(e["setup_method"])}')
    elif e.get("setup_model"):   setup_parts.append(f'🤖 {esc(e["setup_model"])}')
    if e.get("setup_data"):      setup_parts.append(f'📊 {esc(e["setup_data"])}')
    elif e.get("setup_dataset"): setup_parts.append(f'📊 {esc(e["setup_dataset"])}')
    if e.get("setup_tool"):      setup_parts.append(f'🛠 {esc(e["setup_tool"])}')
    elif e.get("setup_hardware"):setup_parts.append(f'⚙️ {esc(e["setup_hardware"])}')
    if e.get("setup_location"):  setup_parts.append(f'📍 {esc(e["setup_location"])}')
    setup_html = "  ".join(setup_parts)
    metrics_html = "".join(f'<span class="tag" style="background:#f0fdf4;color:#166534">{esc(mt)}</span>' for mt in e.get("metrics",[])[:5])
    tags_html    = "".join(f'<span class="tag" style="background:#faf5ff;color:#7c3aed">{esc(t)}</span>' for t in e.get("tags",[])[:4])
    hypothesis  = esc(e.get("hypothesis","-")[:200])
    key_result  = esc(e.get("key_result","")[:200])
    objective   = esc(e.get("objective","")[:160])
    date_str    = esc(e.get("date_planned","")) + (" → " + esc(e["date_completed"]) if e.get("date_completed") else "")
    return (
        f'<div class="card experiment-card" data-kind="experiment" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-status="{esc(status)}"'
        f' id="card-{esc(e["experiment_id"])}"'
        f' data-search="{esc(e["title"])} {esc(e.get("hypothesis",""))} {esc(e.get("key_result",""))}">' 
        f'<div class="card-top"><span class="badge badge-experiment" style="background:#ecfdf5;color:{scolor}">'
        f'🧪 {esc(e.get("status_label",status))}{outcome_html}</span>'
        f'<span class="card-id">{esc(e["experiment_id"])}</span></div>'
        f'<div class="card-title">{esc(e["title"])}</div>'
        f'{"<div class=sl>目标</div><div class=sb>" + objective + "</div>" if objective and objective != "-" else ""}'
        f'<div class="sl">验证假设</div><div class="sb">{hypothesis}</div>'
        f'{"<div class=sl>研究类型</div><div class=sb style=font-size:.78rem>" + esc(study_type_label) + "</div>" if study_type_label else ""}'
        f'{"<div class=sl>实验设置</div><div class=sb style=font-size:.78rem>" + setup_html + "</div>" if setup_html else ""}'
        f'{"<div class=sl>评估指标</div><div class=tags>" + metrics_html + "</div>" if metrics_html else ""}'
        f'{"<div class=sl>关键结果</div><div class=sb style=color:#059669>" + key_result + "</div>" if key_result and key_result != "-" else ""}'
        f'{"<div class=sl>对应想法</div><div class=tags>" + linked_idea_html + "</div>" if linked_idea_html else ""}'
        f'{"<div class=sl>日期</div><div class=sb style=color:#94a3b8>" + date_str + (" · 预计" + esc(str(e.get("estimated_days",""))) + "天" if e.get("estimated_days") else "") + "</div>" if e.get("date_planned") else ""}'
        f'{"<div class=tags style=margin-top:6px>" + tags_html + "</div>" if tags_html else ""}'
        f'</div>'
    )

def topic_card(t):
    papers_html = "".join(f'<span class="tag tag-paper" onclick="scrollToCard(\'card-{esc(p)}\')">{esc(p)}</span>' for p in t.get("papers",[]))
    conc_html   = "".join(f'<span class="tag tag-concept" onclick="highlightNode(\'{esc(c)}\')">{esc(c.replace("concept_",""))}</span>' for c in t.get("concepts",[]))
    papers_count = len(t.get("papers", []))
    conc_count   = len(t.get("concepts", []))
    return (
        f'<div class="card topic-card" data-kind="topic" style="cursor:pointer" onclick="openDetailPage(this.id.replace(\'card-\',\'\'))" data-topics=""'
        f' data-papers-count="{papers_count}" data-conc-count="{conc_count}"'
        f' id="card-{esc(t.get("id",""))}"'
        f' data-search="{esc(t.get("name",""))} {esc(t.get("overview",""))}">'
        f'<div class="card-top"><span class="badge badge-topic">话题</span>'
        f'<span class="card-id">{esc(t.get("id",""))}</span></div>'
        f'<div class="card-title">{esc(t.get("name",""))}</div>'
        f'<div class="sl">概述</div><div class="sb">{esc(t.get("overview","-"))}</div>'
        f'<div class="sl">关键论文</div><div class="tags">{papers_html}</div>'
        f'<div class="sl">核心概念</div><div class="tags">{conc_html}</div>'
        f'<div class="sl">研究热点</div><div class="sb">{esc(t.get("hot","-"))}</div>'
        f'<div class="sl">知识缺口</div>{_gap_checklist(t.get("gap",""))}'
        f'</div>'
    )

# ─── 图谱 JS ──────────────────────────────────────────────────────────────────

GRAPH_JS = r"""
// ── 设计令牌（对标 Spark Web 设计系统）
const TYPE_COLOR = { concept:'#a855f7', topic:'#14b8a6', paper:'#6366f1', idea:'#f97316', method:'#2563eb', experiment:'#059669' };
const TYPE_LABEL = { concept:'概念', topic:'话题', paper:'论文', idea:'构想', method:'方法', experiment:'实验' };

// 节点三态颜色
const NODE_DEFAULT = {
  concept: { fill:'#f3e8ff', text:'#a855f7', border:'transparent', bw:0 },
  topic:   { fill:'#ccfbf1', text:'#14b8a6', border:'transparent', bw:0 },
  paper:   { fill:'#e0e7ff', text:'#6366f1', border:'transparent', bw:0 },
  idea:    { fill:'#ffedd5', text:'#f97316', border:'transparent', bw:0 },
  method:  { fill:'#dbeafe', text:'#2563eb', border:'transparent', bw:0 },
  experiment:{ fill:'#d1fae5', text:'#059669', border:'transparent', bw:0 },
};
const NODE_FOCUSED = {
  concept: { fill:'#9333ea', text:'#ffffff', border:'#9333ea', bw:2.5 },
  topic:   { fill:'#0d9488', text:'#ffffff', border:'#0d9488', bw:2.5 },
  paper:   { fill:'#4f46e5', text:'#ffffff', border:'#4f46e5', bw:2.5 },
  idea:    { fill:'#ea580c', text:'#ffffff', border:'#ea580c', bw:2.5 },
  method:  { fill:'#1d4ed8', text:'#ffffff', border:'#1d4ed8', bw:2.5 },
  experiment:{ fill:'#047857', text:'#ffffff', border:'#047857', bw:2.5 },
};
const NODE_RELATED = {
  concept: { fill:'#f3e8ff', text:'#9333ea', border:'#9333ea', bw:2 },
  topic:   { fill:'#ccfbf1', text:'#0d9488', border:'#0d9488', bw:2 },
  paper:   { fill:'#e0e7ff', text:'#4f46e5', border:'#4f46e5', bw:2 },
  idea:    { fill:'#ffedd5', text:'#ea580c', border:'#ea580c', bw:2 },
  method:  { fill:'#dbeafe', text:'#1d4ed8', border:'#1d4ed8', bw:2 },
  experiment:{ fill:'#d1fae5', text:'#047857', border:'#047857', bw:2 },
};

function nodeDefault(prop) {
  return ele => { const d = NODE_DEFAULT[ele.data('type')] || NODE_DEFAULT.concept; return d[prop] ?? 0; };
}
function nodeFocused(prop) {
  return ele => { const d = NODE_FOCUSED[ele.data('type')] || NODE_FOCUSED.concept; return d[prop] ?? 0; };
}
function nodeRelated(prop) {
  return ele => { const d = NODE_RELATED[ele.data('type')] || NODE_RELATED.concept; return d[prop] ?? 0; };
}

function buildStyle() {
  return [
    { selector: 'node', style: {
        'label': 'data(label)',
        'color': nodeDefault('text'),
        'font-size': 11,
        'font-family': '-apple-system,BlinkMacSystemFont,PingFang SC,Microsoft YaHei,Segoe UI,Roboto,sans-serif',
        'text-valign': 'center', 'text-halign': 'center',
        'text-wrap': 'wrap', 'text-max-width': 120,
        'shape': 'round-rectangle',
        'background-color': nodeDefault('fill'),
        'border-width': 0,
        'border-color': 'transparent',
        'width': 'label', 'height': 'label',
        'padding': '22px',
        'transition-property': 'background-color, border-color, color, opacity, border-width',
        'transition-duration': '0.2s',
    }},
    // 论文节点用椭圆
    { selector: 'node[type="paper"]',  style: { 'shape': 'ellipse', 'padding': '18px' }},
    // 话题节点加粗、略大
    { selector: 'node[type="topic"]',  style: { 'font-weight': 'bold', 'font-size': 12, 'padding': '24px' }},
    // 聚焦态（点击选中）
    { selector: 'node.focused', style: {
        'background-color': nodeFocused('fill'),
        'border-color':     nodeFocused('border'),
        'border-width':     nodeFocused('bw'),
        'color':            nodeFocused('text'),
    }},
    // 关联态（邻居高亮）
    { selector: 'node.related', style: {
        'background-color': nodeRelated('fill'),
        'border-color':     nodeRelated('border'),
        'border-width':     nodeRelated('bw'),
        'color':            nodeRelated('text'),
    }},
    { selector: 'node.faded',    style: { 'opacity': 0.10 }},
    { selector: 'node.searched', style: { 'border-color': '#f59e0b', 'border-width': 2.5, 'background-color': '#fef3c7', 'color': '#92400e' }},
    // 边
    { selector: 'edge', style: {
        'width': 1.5,
        'target-arrow-shape': 'triangle',
        'curve-style': 'bezier',
        'opacity': 0.62,
    }},
    { selector: 'edge[type="related"]',         style: { 'line-color':'#a855f7','target-arrow-color':'#a855f7','line-style':'dashed','width':1.5 }},
    { selector: 'edge[type="topic_concept"]',    style: { 'line-color':'#14b8a6','target-arrow-color':'#14b8a6','width':2.0 }},
    { selector: 'edge[type="paper_topic"]',      style: { 'line-color':'#6366f1','target-arrow-color':'#6366f1','opacity':0.75,'width':1.8 }},
    { selector: 'edge[type="paper_uses"]',       style: { 'line-color':'#f97316','target-arrow-color':'#f97316','width':1.6 }},
    { selector: 'edge[type="paper_introduces"]', style: { 'line-color':'#10b981','target-arrow-color':'#10b981','width':2.0 }},
    { selector: 'edge[type="paper_extends"]',    style: { 'line-color':'#f59e0b','target-arrow-color':'#f59e0b','width':1.6,'line-style':'dashed' }},
    { selector: 'edge[type="paper_critiques"]',  style: { 'line-color':'#ef4444','target-arrow-color':'#ef4444','width':1.6,'line-style':'dashed' }},
    { selector: 'edge[type="paper_concept"]',    style: { 'line-color':'#f97316','target-arrow-color':'#f97316','width':1.6 }},
    { selector: 'edge.faded',      style: { 'opacity': 0.04 }},
    { selector: 'edge.highlighted', style: { 'opacity': 1, 'width': 2.5 }},
  ];
}

let cy = null;
let currentFilter = 'all';

function initGraph(elements) {
  cy = cytoscape({
    container: document.getElementById('cy'),
    elements,
    style: buildStyle(),
    layout: {
      name: 'cose',
      animate: true, animationDuration: 700,
      nodeRepulsion: () => 9000,
      idealEdgeLength: () => 120,
      nodeOverlap: 20,
      componentSpacing: 60,
      padding: 50,
      randomize: false,
      coolingFactor: 0.95,
      minTemp: 1.0,
    },
    minZoom: 0.15, maxZoom: 4,
    wheelSensitivity: 0.3,
  });

  const tooltip = document.getElementById('cy-tooltip');
  const container = document.getElementById('cy');

  cy.on('mouseover', 'node', e => {
    if (!tooltip) return;
    const d = e.target.data();
    const typeLabel = TYPE_LABEL[d.type] || d.type;
    const typeColor = (TYPE_COLOR[d.type] || '#888');
    tooltip.innerHTML =
      `<div style="font-weight:600;color:#171717;font-size:.82rem;line-height:1.4;margin-bottom:2px">${d.fullTitle || d.fullLabel || d.label}</div>` +
      `<div style="color:${typeColor};font-size:.72rem;font-weight:600;margin-bottom:${d.summary?'4px':'0'}">${typeLabel}</div>` +
      (d.summary ? `<div style="color:#52525c;font-size:.76rem;line-height:1.45;margin-bottom:2px">${d.summary.slice(0,80)}${d.summary.length>80?'…':''}</div>` : '') +
      (d.degree ? `<div style="color:#828287;font-size:.7rem">连接数 ${d.degree}</div>` : '');
    tooltip.style.display = 'block';
  });
  cy.on('mousemove', e => {
    if (!tooltip || !container) return;
    const r = container.getBoundingClientRect();
    const oe = e.originalEvent;
    const x = oe.clientX - r.left, y = oe.clientY - r.top;
    tooltip.style.left = (x + 14) + 'px';
    tooltip.style.top  = (y - 8) + 'px';
  });
  cy.on('mouseout', 'node', () => { if (tooltip) tooltip.style.display = 'none'; });

  cy.on('tap', 'node', e => {
    if (tooltip) tooltip.style.display = 'none';
    const n = e.target;
    // 三态高亮：展开节点=focused，邻居=related，其他=faded
    cy.elements().removeClass('faded focused related highlighted');
    const neighbors = n.neighborhood();
    cy.elements().not(neighbors).not(n).addClass('faded');
    neighbors.nodes().addClass('related');
    neighbors.edges().addClass('highlighted');
    n.addClass('focused');
    // 打开右侧抽屉（不直接跳详情页）
    openGraphDrawer(n.data().id);
  });

  cy.on('tap', e => {
    if (e.target === cy) {
      cy.elements().removeClass('faded focused related highlighted searched');
      closeGraphDrawer();
    }
  });

  cy.on('taphold', 'node', e => {
    cy.elements().removeClass('faded focused related highlighted');
  });
}

function closeDetail() {
  // legacy stub — detail is now handled by openDetailPage / closeDetailPage
}

// ── 图谱右侧抽屉 ──
function openGraphDrawer(nodeId) {
  var item = (typeof DETAIL_DATA !== 'undefined') ? DETAIL_DATA[nodeId] : null;
  if (!item) { console.warn('drawer: no data for', nodeId); return; }

  // 类型徽章
  var badgeStyle = {
    paper:      'background:#eef2ff;color:#4361ee',
    concept:    'background:#f5e8ff;color:#7b2d8b',
    topic:      'background:#e0f5ff;color:#0096c7',
    idea:       'background:#fff7ed;color:#c2410c',
    method:     'background:#eff6ff;color:#1d4ed8',
    experiment: 'background:#ecfdf5;color:#059669'
  };
  var typeLabelCN = {paper:'论文', concept:'概念', topic:'话题', idea:'研究构想', method:'方法', experiment:'实验'};
  var badge = document.getElementById('gd-type-badge');
  badge.textContent = typeLabelCN[item.type] || item.type;
  badge.setAttribute('style', (badgeStyle[item.type] || '') + ';font-size:.7rem;padding:2px 9px;border-radius:9999px;font-weight:600;line-height:1.6');

  // 标题
  document.getElementById('gd-title').textContent = item.title || item.name || nodeId;

  // 内容：按类型渲染，与卡片字段完全一致
  document.getElementById('gd-content').innerHTML = _gdCardHtml(item);

  // 查看详情按钮
  var btn = document.getElementById('gd-detail-btn');
  btn.onclick = function() { openDetailPage(nodeId); };

  // 打开抽屉
  document.getElementById('graph-drawer').classList.add('open');
  setTimeout(function(){ if(cy) cy.resize(); }, 270);
}

// 按类型渲染卡片同款内容
function _gdCardHtml(item) {
  var h = '';
  var e = _escHtml;
  var sec = function(label, content) {
    if (!content || content === '-') return '';
    return '<div class="gd-section"><div class="gd-section-label">' + label + '</div><div class="gd-sec-body">' + content + '</div></div>';
  };
  var tags = function(arr, cls, fn) {
    if (!arr || !arr.length) return '';
    return '<div class="gd-tags">' + arr.map(function(v){ return '<span class="tag ' + cls + '">' + e(fn ? fn(v) : v) + '</span>'; }).join('') + '</div>';
  };

  if (item.type === 'paper') {
    var imp = item.importance || 3;
    var impLabels = {1:'参考',2:'背景',3:'相关',4:'重要',5:'核心'};
    var stars = '★'.repeat(imp) + '☆'.repeat(5-imp);
    h += '<div class="gd-imp">' + stars + ' <span style="font-size:.75rem;color:#52525c">' + (impLabels[imp]||'') + '</span></div>';
    if (item.authors) h += sec('作者', e(item.authors) + (item.year ? ' · ' + e(String(item.year)) : '') + (item.source ? ' · ' + e(item.source) : ''));
    if (item.tldr)    h += sec('TL;DR', e(item.tldr));
    if (item.research_question) h += sec('研究问题', e(String(item.research_question).slice(0,200)));
    if (item.key_findings)      h += sec('关键发现', e(String(item.key_findings).slice(0,260)));
    if (item.limitations)       h += sec('局限性', e(String(item.limitations).slice(0,200)));
    if (item.open_questions)    h += sec('开放问题', e(String(item.open_questions).slice(0,200)));
    if (item.topics && item.topics.length)        h += '<div class="gd-section"><div class="gd-section-label">话题</div>' + tags(item.topics,'tag-topic') + '</div>';
    if (item.core_concepts && item.core_concepts.length) h += '<div class="gd-section"><div class="gd-section-label">核心概念</div>' + tags(item.core_concepts,'tag-concept', function(c){ return typeof c==='object'?(c.name||c.id):String(c).replace('concept_',''); }) + '</div>';
    if (item.contribution_type && item.contribution_type.length) h += tags(item.contribution_type,'', function(v){return v;});
  } else if (item.type === 'concept') {
    if (item.definition) h += sec('定义', e(String(item.definition).slice(0,200)));
    if (item.role)       h += sec('在领域中的作用', e(item.role));
    if (item.related && item.related.length) h += '<div class="gd-section"><div class="gd-section-label">关联概念</div>' + tags(item.related,'tag-concept',function(r){return String(r).replace('concept_','');}) + '</div>';
    if (item.source_paper_ids && item.source_paper_ids.length) h += '<div class="gd-section"><div class="gd-section-label">来源论文</div>' + tags(item.source_paper_ids,'tag-paper') + '</div>';
  } else if (item.type === 'topic') {
    var topicSummary = item.overview || item.summary || '';
    if (topicSummary) h += sec('概述', e(String(topicSummary).slice(0,300)));
    var topicGap = item.gap || item.open_questions || '';
    if (topicGap) h += sec('知识缺口', e(String(topicGap).slice(0,200)));
    if (item.hot) h += sec('研究热点', e(String(item.hot).slice(0,200)));
    if (item.papers && item.papers.length) {
      var pTagsHtml = '<div class="gd-tags">' + item.papers.map(function(pid){
        return '<span class="tag tag-paper" style="cursor:pointer" onclick="scrollToCard(\'card-' + pid + '\')">' + e(pid) + '</span>';
      }).join('') + '</div>';
      h += '<div class="gd-section"><div class="gd-section-label">关联论文</div>' + pTagsHtml + '</div>';
    }
  } else if (item.type === 'idea') {
    var STATUS_COLOR_IDEA = {proposed:'#f97316',in_progress:'#0891b2',tested:'#7c3aed',validated:'#059669',failed:'#dc2626'};
    var sc = STATUS_COLOR_IDEA[item.status] || '#6b7280';
    if (item.status) h += '<div class="gd-imp"><span style="color:' + sc + ';font-weight:600">' + e(item.status_label || item.status) + '</span></div>';
    if (item.motivation)  h += sec('研究动机', e(String(item.motivation).slice(0,180)));
    if (item.hypothesis)  h += sec('核心假设', e(String(item.hypothesis).slice(0,220)));
    if (item.approach)    h += sec('方法草图', e(String(item.approach).slice(0,180)));
    if (item.pilot_result)h += sec('初步结果', e(String(item.pilot_result).slice(0,200)));
    if (item.origin_papers && item.origin_papers.length) h += '<div class="gd-section"><div class="gd-section-label">来源论文</div>' + tags(item.origin_papers,'tag-paper') + '</div>';
  } else if (item.type === 'method') {
    if (item.background)  h += sec('问题背景', e(String(item.background).slice(0,160)));
    if (item.mechanism)   h += sec('机制', e(String(item.mechanism).slice(0,200)));
    if (item.limitations) h += sec('局限性', e(String(item.limitations).slice(0,160)));
    if (item.source_papers && item.source_papers.length) h += '<div class="gd-section"><div class="gd-section-label">来源论文</div>' + tags(item.source_papers,'tag-paper') + '</div>';
    if (item.tags && item.tags.length) h += tags(item.tags.slice(0,4),'', function(v){return v;});
  } else if (item.type === 'experiment') {
    if (item.hypothesis)  h += sec('验证假设', e(String(item.hypothesis).slice(0,200)));
    if (item.key_result)  h += sec('关键结果', e(String(item.key_result).slice(0,200)));
    if (item.objective)   h += sec('目标', e(String(item.objective).slice(0,160)));
    if (item.status)      h += sec('状态', e(item.status_label || item.status));
  }

  return h || '<div style="color:#a1a1aa;font-size:.82rem">暂无内容</div>';
}

function closeGraphDrawer() {
  var drawer = document.getElementById('graph-drawer');
  drawer.classList.remove('open');
  if (cy) cy.elements().removeClass('faded focused related highlighted');
  setTimeout(function(){ if(cy) cy.resize(); }, 270);
}

function _escHtml(s) {
  if (!s) return '';
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function highlightNode(nodeId) {
  if (!cy) return;
  showTab('graph');
  const n = cy.$('#' + CSS.escape(nodeId));
  if (!n.length) return;
  cy.elements().removeClass('faded focused related highlighted searched');
  const neighbors = n.neighborhood();
  cy.elements().not(neighbors).not(n).addClass('faded');
  neighbors.nodes().addClass('related');
  neighbors.edges().addClass('highlighted');
  n.addClass('focused');
  cy.animate({ fit: { eles: neighbors.add(n), padding: 80 }, duration: 400 });
  openGraphDrawer(nodeId);
}

function applyLayout(name) {
  if (!cy) return;
  document.querySelectorAll('.gbtn[data-layout]').forEach(b => b.classList.remove('active'));
  const btn = document.querySelector(`.gbtn[data-layout="${name}"]`);
  if (btn) btn.classList.add('active');
  const cfgs = {
    'cose':   { name:'cose', animate:true, animationDuration:500,
                nodeRepulsion:()=>9000, idealEdgeLength:()=>120, nodeOverlap:20, padding:50 },
    'circle': { name:'circle', animate:true, padding:60 },
    'grid':   { name:'grid', animate:true, padding:60 },
    'concentric': { name:'concentric', animate:true, padding:60,
                    concentric: n => n.data('degree'), levelWidth: () => 2 },
  };
  cy.layout(cfgs[name] || cfgs['cose']).run();
}

function filterGraph(type) {
  if (!cy) return;
  currentFilter = type;
  document.querySelectorAll('.gbtn[data-gfilter]').forEach(b => b.classList.remove('active'));
  const btn = document.querySelector(`.gbtn[data-gfilter="${type}"]`);
  if (btn) btn.classList.add('active');
  cy.nodes().style('display', 'element');
  cy.edges().style('display', 'element');
  if (type !== 'all') {
    cy.nodes().filter(n => n.data('type') !== type).style('display','none');
    cy.edges().forEach(e => {
      if (e.source().style('display') === 'none' || e.target().style('display') === 'none')
        e.style('display','none');
    });
  }
  cy.fit(50);
}

function searchGraph(val) {
  if (!cy) return;
  cy.elements().removeClass('searched faded');
  if (!val.trim()) return;
  const q = val.toLowerCase();
  const matched = cy.nodes().filter(n => n.data('label').toLowerCase().includes(q));
  if (!matched.length) return;
  cy.nodes().not(matched).addClass('faded');
  cy.edges().addClass('faded');
  matched.addClass('searched');
  cy.animate({ fit: { eles: matched, padding: 80 }, duration: 400 });
}
"""

# ─── HTML 组装 ────────────────────────────────────────────────────────────────

def build_html(project_id, papers, concepts, topics, ideas=None, methods=None, experiments=None, nodes=None, edges=None):
    if ideas is None: ideas = []
    if methods is None: methods = []
    if experiments is None: experiments = []
    if nodes is None: nodes = []
    if edges is None: edges = []

    # --- detail data: id -> {title, type, body_md, ...fields} ---
    def _detail_entry(item, id_key, type_val, title_key):
        base = {
            "id":    item.get(id_key, ""),
            "type":  type_val,
            "title": item.get(title_key, ""),
            "body":  item.get("_body_md", ""),
        }
        # 把原始字段全量带入，供抽屉直接渲染卡片内容
        base.update({k: v for k, v in item.items() if k not in base})
        return base
    detail_list = (
        [_detail_entry(p, "paper_id",       "paper",      "title")  for p in papers]      +
        [_detail_entry(c, "id",             "concept",    "name")   for c in concepts]    +
        [_detail_entry(t, "id",             "topic",      "name")   for t in topics]      +
        [_detail_entry(i, "idea_id",        "idea",       "title")  for i in ideas]       +
        [_detail_entry(m, "method_id",      "method",     "name")   for m in methods]     +
        [_detail_entry(e, "experiment_id",  "experiment", "title")  for e in experiments]
    )
    detail_map = {d["id"]: d for d in detail_list}

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    all_topic_names = sorted(set(t for p in papers for t in p.get("topics", [])))
    concept_name_map = {c["id"]: c["name"] for c in concepts}

    paper_cards_html      = "\n".join(paper_card(p, concept_name_map) for p in papers)
    concept_cards_html    = "\n".join(concept_card(c) for c in concepts)
    topic_cards_html      = "\n".join(topic_card(t) for t in topics)
    idea_cards_html       = "\n".join(idea_card(i) for i in ideas)
    method_cards_html     = "\n".join(method_card(m) for m in methods)
    experiment_cards_html = "\n".join(experiment_card(e) for e in experiments)
    all_cards_raw = (paper_cards_html + "\n" + concept_cards_html + "\n" + topic_cards_html
                     + "\n" + idea_cards_html + "\n" + method_cards_html + "\n" + experiment_cards_html)
    # 转义 card 内容里的 { } 防止被外层 f-string 误解析
    all_cards = all_cards_raw.replace('{', '{{').replace('}', '}}')

    # 按 tab 分组的筛选配置(注入 JS)
    paper_filters   = [{"val": "all", "label": "全部话题"}] + [{"val": t, "label": t} for t in all_topic_names]
    concept_filters = [
        {"val": "all",      "label": "全部"},
    ]
    METHOD_TYPE_LABELS = ["architecture","training","inference","evaluation","data","benchmark","system","optimization","prompting","protocol","other"]
    method_type_names  = {"architecture":"模型架构","training":"训练方法","inference":"推理方法","evaluation":"评估方法","data":"数据方法","benchmark":"基准测试","system":"系统方法","optimization":"优化算法","prompting":"提示方法","protocol":"研究协议","other":"其他"}
    used_method_types  = sorted(set(m["method_type"] for m in methods))
    filter_data_json = json.dumps({
        "all":        [{"val": "all", "label": "全部"}],
        "paper":      paper_filters,
        "concept":    concept_filters,
        "topic":      [{"val": "all", "label": "全部"}],
        "idea":       [{"val": "all", "label": "全部"},
                       {"val": "active",    "label": "进行中"},
                       {"val": "proposed",  "label": "构想中"},
                       {"val": "validated", "label": "已验证"},
                       {"val": "failed",    "label": "已终止"}],
        "method":     [{"val": "all", "label": "全部类型"}] + [{"val": t, "label": method_type_names.get(t,t)} for t in used_method_types],
        "experiment": [{"val": "all",       "label": "全部"},
                       {"val": "planned",   "label": "计划中"},
                       {"val": "running",   "label": "进行中"},
                       {"val": "completed", "label": "已完成"},
                       {"val": "abandoned", "label": "已放弃"}],
    }, ensure_ascii=False)
    filter_btns = '<button class="filter-btn active" data-filter="all">全部</button>'
    graph_nodes_json = json.dumps(nodes, ensure_ascii=False)
    graph_edges_json = json.dumps(edges, ensure_ascii=False)

    detail_logic_js = '\nconst _TYPE_BADGE_STYLE = {\n  paper:      \'background:#eef2ff;color:#4361ee\',\n  concept:    \'background:#f5e8ff;color:#7b2d8b\',\n  topic:      \'background:#e0f5ff;color:#0096c7\',\n  idea:       \'background:#fff7ed;color:#c2410c\',\n  method:     \'background:#eff6ff;color:#1d4ed8\',\n  experiment: \'background:#ecfdf5;color:#059669\'\n};\nconst _TYPE_LABEL_CN = {\n  paper:\'论文\', concept:\'概念\', topic:\'话题\', idea:\'研究构想\', method:\'方法\', experiment:\'实验\'\n};\n\nfunction openDetailPage(nodeId) {\n  var item = DETAIL_DATA[nodeId];\n  if (!item) { console.warn(\'detail not found:\', nodeId); return; }\n\n  // wikilink 替换：[[id|label]] 或 [[id]]\n  var bodyMd = item.body || \'_(暂无内容)_\';\n  bodyMd = bodyMd.replace(/\\[\\[([^\\]|]+)(?:\\|([^\\]]+))?\\]\\]/g, function(_, id, label) {\n    var display = label || id;\n    return \'<a class="wikilink" onclick="openDetailPage(\\\'\' + id + \'\\\')">\' + display + \'</a>\';\n  });\n\n  var html = (typeof marked !== \'undefined\')\n    ? marked.parse(bodyMd)\n    : bodyMd.replace(/\\n/g, \'<br>\');\n\n  document.getElementById(\'dp-body\').innerHTML = html;\n  document.getElementById(\'dp-title\').textContent = item.title || nodeId;\n  var badge = document.getElementById(\'dp-type-badge\');\n  badge.textContent = _TYPE_LABEL_CN[item.type] || item.type;\n  badge.setAttribute(\'style\', _TYPE_BADGE_STYLE[item.type] || \'\');\n\n  document.getElementById(\'detail-page\').classList.add(\'open\');\n  document.getElementById(\'detail-page\').scrollTop = 0;\n  history.pushState({detailId: nodeId}, \'\', \'#/detail/\' + nodeId);\n}\n\nfunction closeDetailPage() {\n  document.getElementById(\'detail-page\').classList.remove(\'open\');\n  history.back();\n}\n\nwindow.addEventListener(\'popstate\', function(e) {\n  if (!e.state || !e.state.detailId) {\n    document.getElementById(\'detail-page\').classList.remove(\'open\');\n  }\n});\n'
    detail_map_json = json.dumps(detail_map, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>知识库 · {esc(project_id)}</title>
<style>{CSS}</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/cytoscape/3.28.1/cytoscape.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
</head>
<body>

<div class="header">
  <h1>📚 {esc(project_id)} 知识库</h1>
  <div class="stats">
    <span class="stat">论文&nbsp;<b>{len(papers)}</b></span>
    <span class="stat">概念&nbsp;<b>{len(concepts)}</b></span>
    <span class="stat">话题&nbsp;<b>{len(topics)}</b></span>
    <span class="stat">构想&nbsp;<b>{len(ideas)}</b></span>
    <span class="stat">方法&nbsp;<b>{len(methods)}</b></span>
    <span class="stat">实验&nbsp;<b>{len(experiments)}</b></span>
    <span class="stat">更新&nbsp;<b>{now}</b></span>
  </div>
</div>

<div class="toolbar">
  <div class="toolbar-left">
    <div class="tabs">
      <button class="tab-btn active" data-tab="graph"  onclick="showTab('graph')">🕸 知识图谱</button>
      <button class="tab-btn"        data-tab="paper"  onclick="showTab('paper')">论文 ({len(papers)})</button>
      <button class="tab-btn"        data-tab="concept" onclick="showTab('concept')">概念 ({len(concepts)})</button>
      <button class="tab-btn"        data-tab="topic"  onclick="showTab('topic')">话题 ({len(topics)})</button>
      <button class="tab-btn"        data-tab="idea"       onclick="showTab('idea')">研究构想 ({len(ideas)})</button>
      <button class="tab-btn"        data-tab="method"     onclick="showTab('method')">方法 ({len(methods)})</button>
      <button class="tab-btn"        data-tab="experiment" onclick="showTab('experiment')">实验 ({len(experiments)})</button>
    </div>
  </div>
  <div class="toolbar-right" id="toolbar-right">
    <input class="search-bar" id="search" type="text" placeholder="🔍 搜索…">
  </div>
</div>

<div id="graph-panel">
  <div class="graph-top">
    <button class="gbtn active" data-layout="cose" onclick="applyLayout('cose')">力导向</button>
    <button class="gbtn" data-layout="breadthfirst" onclick="applyLayout('breadthfirst')">层级</button>
    <button class="gbtn" data-layout="circle" onclick="applyLayout('circle')">环形</button>
    <button class="gbtn" data-layout="grid" onclick="applyLayout('grid')">网格</button>
    <button class="gbtn" onclick="cy&&cy.fit(50)">重置视图</button>
    <button class="gbtn" data-gfilter="all" onclick="filterGraph('all')">全部</button>
    <button class="gbtn" data-gfilter="concept" onclick="filterGraph('concept')">概念</button>
    <button class="gbtn" data-gfilter="topic" onclick="filterGraph('topic')">话题</button>
    <button class="gbtn" data-gfilter="paper" onclick="filterGraph('paper')">论文</button>
    <input class="graph-search" id="graph-search" placeholder="🔍 搜索节点…" oninput="searchGraph(this.value)">
    <div class="graph-legend">
      <span class="legend-item"><span class="legend-dot" style="background:#a855f7"></span>概念</span>
      <span class="legend-item"><span class="legend-dot" style="background:#14b8a6"></span>话题</span>
      <span class="legend-item"><span class="legend-dot" style="background:#6366f1;border-radius:2px"></span>论文</span>
      <span class="legend-item"><span class="legend-dot" style="background:#f97316"></span>构想</span>
      <span class="legend-item"><span class="legend-dot" style="background:#2563eb"></span>方法</span>
      <span class="legend-item"><span class="legend-dot" style="background:#059669"></span>实验</span>
    </div>
  </div>
  <div class="graph-body">
    <div class="cy-wrap">
      <div id="cy"></div>
      <div id="cy-tooltip"></div>
    </div>
    <div id="graph-drawer">
      <div class="gd-header">
        <span id="gd-type-badge" class="gd-type-badge"></span>
        <button class="gd-close" onclick="closeGraphDrawer()" title="关闭">×</button>
      </div>
      <div class="gd-body">
        <div id="gd-title" class="gd-title"></div>
        <div id="gd-content" class="gd-card-content"></div>
      </div>
      <div class="gd-footer">
        <button class="gd-detail-btn" id="gd-detail-btn" onclick="">查看详情</button>
      </div>
    </div>
  </div>
</div>


<div class="filters" id="filters-bar">{filter_btns}</div>

<div class="grid" id="grid">
{all_cards}
</div>
<div class="no-result hidden" id="no-result" style="display:none">没有找到匹配内容</div>

<div id="detail-page">
  <div class="dp-header">
    <button class="dp-back" onclick="closeDetailPage()">&#8592; 返回</button>
    <span id="dp-type-badge" class="dp-type-badge"></span>
    <span id="dp-title" class="dp-title"></span>
  </div>
  <div id="dp-body" class="dp-body"></div>
</div>
<div class="footer">spark-science-knowledge-builder v5 · {now}</div>

<script>
const FILTER_DATA = {filter_data_json};

function showTab(tab) {{
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  const gp = document.getElementById('graph-panel');
  const grid = document.getElementById('grid');
  const fb = document.getElementById('filters-bar');
  if (tab === 'graph') {{
    gp.classList.add('active');
    grid.style.display = 'none';
    fb.style.display = 'none';
    document.getElementById('no-result').classList.add('hidden');
    document.getElementById('no-result').style.display = 'none';
    if (!cy) {{ initGraph(GRAPH_ELEMENTS); }}
    else {{ cy.resize(); cy.fit(50); }}
  }} else {{
    gp.classList.remove('active');
    grid.style.display = '';
    fb.style.display = '';
    rebuildFilters(tab);
    renderCards(tab);
  }}
}}

const cards = [...document.querySelectorAll('.card')];
const noResult = document.getElementById('no-result');
let activeTab = 'all', activeFilter = 'all', searchVal = '';

// ── 筛选栏重建 ──────────────────────────────────────────────────────────────
function rebuildFilters(tab) {{
  const bar = document.getElementById('filters-bar');
  const defs = FILTER_DATA[tab] || FILTER_DATA['all'];
  // tab 只有一个选项("全部")时隐藏筛选栏
  if (defs.length <= 1) {{
    bar.style.display = 'none';
    activeFilter = 'all';
    return;
  }}
  bar.style.display = '';
  bar.innerHTML = defs.map((d, i) =>
    `<button class="filter-btn${{i === 0 ? ' active' : ''}}" data-filter="${{d.val}}">${{d.label}}</button>`
  ).join('');
  activeFilter = 'all';
}}

// ── 卡片过滤逻辑(按 tab 使用不同维度)────────────────────────────────────
function cardMatchesFilter(c, tab, filter) {{
  if (filter === 'all') return true;
  if (tab === 'paper') {{
    return (c.dataset.topics || '').includes(filter);
  }}
  if (tab === 'concept') {{
    if (filter === 'related')  return c.dataset.hasRelated === 'yes';
    if (filter === 'isolated') return c.dataset.hasRelated === 'no';
    if (filter === 'sourced')  return c.dataset.hasPapers  === 'yes';
    return true;
  }}
  if (tab === 'idea') {{
    if (filter === 'all') return true;
    if (filter === 'active') return c.dataset.status === 'proposed' || c.dataset.status === 'in_progress';
    return c.dataset.status === filter;
  }}
  if (tab === 'method') {{
    if (filter === 'all') return true;
    return (c.dataset.methodType || '') === filter;
  }}
  if (tab === 'experiment') {{
    if (filter === 'all') return true;
    return (c.dataset.status || '') === filter;
  }}
  return true;
}}

function renderCards(tab) {{
  activeTab = tab || activeTab;
  // graph tab 不使用卡片，直接隐藏 no-result
  if (activeTab === 'graph') {{
    noResult.classList.add('hidden');
    noResult.style.display = 'none';
    cards.forEach(c => c.classList.add('hidden'));
    return;
  }}
  // 先隐藏提示，避免闪烁
  noResult.classList.add('hidden');
  noResult.style.display = 'none';
  let total = 0; // 当前 tab 下理论上应有的卡片数
  let visible = 0;
  cards.forEach(c => {{
    const kind       = c.dataset.kind;
    const searchText = (c.dataset.search || c.textContent).toLowerCase();
    const tabOk      = activeTab === kind;
    const filterOk   = cardMatchesFilter(c, activeTab, activeFilter);
    const searchOk   = !searchVal || searchText.includes(searchVal);
    const show = tabOk && filterOk && searchOk;
    c.classList.toggle('hidden', !show);
    if (tabOk) total++;       // 属于当前 tab 的卡片总数
    if (show) visible++;
  }});
  // 只有当前 tab 确实有卡片、但被搜索/筛选过滤为0时，才显示提示
  if (total > 0 && visible === 0) {{
    noResult.classList.remove('hidden');
    noResult.style.display = '';
  }} else {{
    noResult.classList.add('hidden');
    noResult.style.display = 'none';
  }}
}}

document.getElementById('filters-bar').addEventListener('click', e => {{
  if (!e.target.classList.contains('filter-btn')) return;
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  e.target.classList.add('active');
  activeFilter = e.target.dataset.filter;
  renderCards();
}});

document.getElementById('search').addEventListener('input', e => {{
  searchVal = e.target.value.toLowerCase();
  renderCards();
}});

function scrollToCard(id) {{
  const el = document.getElementById(id);
  if (!el) return;
  // 切换到对应 tab
  const kind = el.dataset.kind;
  showTab(kind || 'all');
  setTimeout(() => {{
    el.scrollIntoView({{behavior:'smooth', block:'center'}});
    el.style.boxShadow = '0 0 0 3px #f9c74f';
    setTimeout(() => el.style.boxShadow = '', 1800);
  }}, 100);
}}

function highlightNode(nodeId) {{
  scrollToCard('card-' + nodeId);
}}

const GRAPH_ELEMENTS = {{
  nodes: {graph_nodes_json},
  edges: {graph_edges_json}
}};
{GRAPH_JS}

// ── 详情页数据 ──
const DETAIL_DATA = {detail_map_json};

// 页面初始化:默认显示知识图谱
showTab('graph');
</script>
<script>""" + detail_logic_js + """</script>
</body>
</html>"""


def main():
    parser = argparse.ArgumentParser(description="生成三层 Wiki HTML + 增强知识图谱 v4")
    parser.add_argument("--project", required=True)
    parser.add_argument("--no-canvas", action="store_true")
    parser.add_argument("--base-dir", default=str(Path.home() / ".research-assistant"))
    args = parser.parse_args()

    base_dir = Path(args.base_dir)
    wiki_dir = base_dir / "user" / "wiki"
    if not wiki_dir.exists():
        wiki_dir = base_dir / "projects" / args.project / "wiki"
    if not wiki_dir.exists():
        print(json.dumps({"success": False, "error": f"Wiki dir not found: {wiki_dir}"}))
        return

    papers      = load_papers(wiki_dir)
    concepts    = load_concepts(wiki_dir)
    topics      = load_topics(wiki_dir)
    ideas       = load_ideas(wiki_dir)
    methods     = load_methods(wiki_dir)
    experiments = load_experiments(wiki_dir)

    nodes, edges = build_graph_data(concepts, topics, papers, ideas, methods, experiments)
    html = build_html(args.project, papers, concepts, topics, ideas, methods, experiments, nodes=nodes, edges=edges)

    out = wiki_dir / "index.html"
    out.write_text(html, encoding="utf-8")
    print(f"Generated: {out}")

    canvas_out = None
    if not args.no_canvas:
        canvas_dir = Path(os.environ.get("USERPROFILE", str(Path.home()))) / \
            ".openclaw" / "canvas" / "documents" / f"wiki_{args.project}"
        canvas_dir.mkdir(parents=True, exist_ok=True)
        canvas_out = canvas_dir / "index.html"
        canvas_out.write_text(html, encoding="utf-8")
        print(f"Canvas:    {canvas_out}")

    print(json.dumps({
        "success": True, "papers": len(papers), "concepts": len(concepts),
        "topics": len(topics), "ideas": len(ideas), "methods": len(methods), "experiments": len(experiments),
        "graph_nodes": len(nodes), "graph_edges": len(edges),
        "wiki_html": str(out), "canvas_html": str(canvas_out) if canvas_out else ""
    }, ensure_ascii=False))

if __name__ == "__main__":
    main()
