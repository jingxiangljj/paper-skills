#!/usr/bin/env python3

"""

ingest_batch.py - knowledge-builder 批量摄入辅助脚本

用法:

  --prepare   : 锁检查+幂等过滤+paper_id分配+文本提取 -> 输出 ingest_plan.json

  --finalize  : 读取 ingest_results.json -> 写文件/更新索引/生成HTML/进度/释放锁

"""

import argparse, json, os, re, sys, io, time

from datetime import datetime

from pathlib import Path

# 强制 stdout 为 UTF-8，防止 Windows GBK 环境下 JSON 输出乱码

# 仅在直接运行时（非 importlib 加载）才替换 stdout，防止测试中多次加载导致 I/O 错误

if hasattr(sys.stdout, 'buffer') and not isinstance(sys.stdout, io.TextIOWrapper):

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

elif hasattr(sys.stdout, 'buffer') and isinstance(sys.stdout, io.TextIOWrapper) and sys.stdout.encoding.lower().replace('-','') != 'utf8':

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# WORKSPACE: 脚本所在目录的上级（scripts/ 的父目录）

WORKSPACE   = Path(__file__).resolve().parent.parent

BASE_DIR    = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".research-assistant"

SCRIPTS_DIR = Path(__file__).resolve().parent

# ── helpers ────────────────────────────────────────────────────────────────

def proj_wiki(project_id: str) -> Path:

    """Return the user-level Wiki root.

    project_id is still accepted for CLI/API compatibility and progress logging,

    but knowledge-builder writes long-lived Wiki pages at user scope.

    """

    return BASE_DIR / "user" / "wiki"

def _heartbeat_write(wiki: Path, project_id: str, stage: str,

                     ok: int, total: int, current: str, elapsed: float = 0.0):

    """

    写 ingest_heartbeat.json，包含当前进度供 LLM/用户随时 read 查询。

    格式：

      stage       : prepare | finalize | done

      ok          : 已完成论文数

      total       : 本批总数

      pct         : 百分比 (0-100)

      current     : 正在处理的 paper_id

      elapsed_s   : 已用秒数

      eta_s       : 预估剩余秒数（线性估算，prepare 阶段为 null）

      updated_at  : ISO 时间戳

      status_line : 人类可读摘要

    """

    pct = round(ok / total * 100, 1) if total > 0 else 0

    if stage == "finalize" and ok > 0 and elapsed > 0:

        avg = elapsed / ok

        eta = round(avg * (total - ok))

    else:

        eta = None

    if stage == "done":

        status_line = f"✅ 完成 {ok}/{total} 篇，共用时 {round(elapsed)}s"

    elif stage == "prepare":

        status_line = f"⏳ 准备阶段：发现 {total} 篇待摄入，等待 LLM 写作中…"

    else:

        eta_str = f"，预估剩余 {eta}s" if eta is not None else ""

        status_line = f"⚙️  写入中 {ok}/{total}（{pct}%）{eta_str} | 当前：{current}"

    hb = {

        "project_id": project_id,

        "stage": stage,

        "ok": ok,

        "total": total,

        "pct": pct,

        "current": current,

        "elapsed_s": round(elapsed, 1),

        "eta_s": eta,

        "updated_at": datetime.now().isoformat(timespec="seconds"),

        "status_line": status_line,

    }

    hb_file = wiki / "ingest_heartbeat.json"

    hb_file.write_text(json.dumps(hb, ensure_ascii=False, indent=2), encoding="utf-8")

def read_source_index(wiki: Path) -> dict:

    """返回 {归一化路径小写: paper_id}"""

    idx = {}

    f = wiki / "source_index.md"

    if not f.exists():

        return idx

    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():

        if "|" not in line:

            continue

        parts = [p.strip() for p in line.split("|")]

        if len(parts) < 4:

            continue

        pid, _, src = parts[1], parts[2], parts[3]

        if pid.startswith("paper_"):

            src_clean = src.strip("`").strip()

            if src_clean:

                idx[src_clean.lower()] = pid

    return idx

def next_paper_id(wiki: Path) -> str:

    f = wiki / "source_index.md"

    if not f.exists():

        return "paper_001"

    nums = re.findall(r"paper_(\d+)", f.read_text(encoding="utf-8", errors="replace"))

    return f"paper_{(max(int(n) for n in nums) + 1):03d}" if nums else "paper_001"

def extract_text(fp: Path) -> tuple[str, str]:

    """返回 (text[:8000], quality)"""

    try:

        suf = fp.suffix.lower()

        if suf == ".pdf":

            import fitz

            doc = fitz.open(str(fp))

            text = "\n".join(page.get_text() for page in doc)

        elif suf == ".docx":

            from docx import Document

            doc = Document(str(fp))

            text = "\n".join(p.text for p in doc.paragraphs)

        else:

            text = fp.read_text(encoding="utf-8", errors="replace")

        q = "F" if len(text.strip()) < 100 else "B"

        return text[:8000], q

    except Exception as e:

        return f"[EXTRACT ERROR: {e}]", "F"

def check_lock(proj_root: Path) -> str | None:

    """返回 None=可继续, str=错误信息"""

    lock = proj_root / ".ingest.lock"

    if not lock.exists():

        return None

    try:

        data = json.loads(lock.read_text(encoding="utf-8"))

        locked_at = datetime.fromisoformat(data.get("locked_at", "2000-01-01T00:00:00"))

        age_min = (datetime.now() - locked_at).total_seconds() / 60

        if age_min < 30:

            return f"项目正在被另一摄入任务占用（锁定于 {data['locked_at']}），请等待或手动删除 .ingest.lock"

        lock.unlink()

        return None

    except Exception:

        lock.unlink()

        return None

def write_lock(proj_root: Path):

    lock = proj_root / ".ingest.lock"

    lock.write_text(json.dumps({

        "locked_at": datetime.now().isoformat(timespec="seconds"),

        "agent": "spark-science-knowledge-builder",

        "ttl_minutes": 30

    }, ensure_ascii=False), encoding="utf-8")

def release_lock(proj_root: Path):

    lock = proj_root / ".ingest.lock"

    if lock.exists():

        lock.unlink()

# ── --prepare ──────────────────────────────────────────────────────────────

def cmd_prepare(args):

    project_id = args.project

    files_raw  = args.files  # 逗号分隔路径字符串，或 @filelist

    wiki = proj_wiki(project_id)

    wiki.mkdir(parents=True, exist_ok=True)

    proj_root = wiki

    # 解析文件列表（--folder 与 --files 互斥）

    if args.folder and files_raw.strip():

        print(json.dumps({"error": "--folder 与 --files 互斥，不可同时使用"}, ensure_ascii=False))

        sys.exit(1)

    if args.folder:

        folder = Path(args.folder)

        # 递归扫描：包含所有子文件夹，直到没有文件夹为止

        paths = sorted(

            f for f in folder.rglob("*")

            if f.is_file() and f.suffix.lower() in (".pdf", ".docx", ".txt", ".md")

        )

    elif files_raw.startswith("@"):

        listfile = Path(files_raw[1:])

        paths = [Path(l.strip()) for l in listfile.read_text(encoding="utf-8").splitlines() if l.strip()]

    elif files_raw:

        paths = [Path(p.strip()) for p in files_raw.split("||")]

    else:

        print(json.dumps({"error": "必须提供 --folder 或 --files 参数"}, ensure_ascii=False))

        sys.exit(1)

    # 锁检查

    err = check_lock(proj_root)

    if err:

        print(json.dumps({"error": err}, ensure_ascii=False))

        sys.exit(1)

    write_lock(proj_root)

    # 读现有 source_index

    existing = read_source_index(wiki)

    plan = {"project_id": project_id, "items": [], "skipped": []}

    for fp in paths:

        fp = fp.resolve()

        norm = str(fp).lower()

        if norm in existing:

            plan["skipped"].append({

                "path": str(fp),

                "reason": f"已摄入为 {existing[norm]}"

            })

            continue

        # 分配 paper_id（每次重新读，保证串行安全）

        pid = next_paper_id(wiki)

        # 占位登记（防止同批次重复编号）

        _append_source_index_placeholder(wiki, pid, fp)

        text, quality = extract_text(fp)

        plan["items"].append({

            "paper_id": pid,

            "source_path": str(fp),

            "text": text,

            "quality": quality,

            "filename": fp.name

        })

    # 统计摄入后总篇数（历史已有 + 本批新增），供 LLM 判断是否触发话题页

    existing_paper_count = len(read_source_index(wiki))  # 含本批占位行

    plan["total_papers_after"] = existing_paper_count

    plan["topic_threshold"] = 5

    plan["trigger_topic"] = existing_paper_count >= 5

    # 写 ingest_plan.json 到 wiki/

    plan_file = wiki / "ingest_plan.json"

    plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # 写 manifest（分片模式的完整性锚点）

    manifest = {

        "project_id": project_id,

        "paper_ids":  [i["paper_id"] for i in plan["items"]],

        "skipped":    plan["skipped"],

        "created_at": datetime.now().isoformat(timespec="seconds"),

    }

    (wiki / "ingest_results_manifest.json").write_text(

        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"

    )

    # 写进度

    _progress_write(project_id, "ingest", "in_progress")

    # 初始化心跳文件

    _heartbeat_write(wiki, project_id, stage="prepare", ok=0, total=len(plan["items"]), current="")

    out = {

        "plan_file": str(plan_file),

        "to_ingest": len(plan["items"]),

        "skipped": len(plan["skipped"]),

        "items": [{"paper_id": i["paper_id"], "filename": i["filename"], "quality": i["quality"]}

                  for i in plan["items"]],

        "skipped_detail": plan["skipped"]

    }

    print(json.dumps(out, ensure_ascii=False, indent=2))

def _append_source_index_placeholder(wiki: Path, pid: str, fp: Path):

    """在 source_index.md 写占位行，防止同批次编号碰撞"""

    si = wiki / "source_index.md"

    if not si.exists():

        si.write_text("# 原始文档路径索引\n\n| paper_id | 标题 | 原始路径 | 摄入时间 |\n|---|---|---|---|\n",

                      encoding="utf-8")

    row = f"| {pid} | (pending) | `{str(fp)}` | {datetime.now().strftime('%Y-%m-%d')} |\n"

    with si.open("a", encoding="utf-8") as f:

        f.write(row)

def _progress_write(project_id: str, stage: str, status: str):

    try:

        import subprocess

        prog = SCRIPTS_DIR / "progress.py"

        subprocess.run([sys.executable, str(prog), "write",

                        f"--project={project_id}", f"--stage={stage}", f"--status={status}"],

                       capture_output=True)

    except Exception:

        pass

# ── --finalize ─────────────────────────────────────────────────────────────

def _load_results(wiki: Path) -> dict:

    """

    加载摄入结果，支持两种模式（向后兼容）：

    模式A - 分片模式（新）：

      存在 ingest_results_manifest.json 时，逐一读取

      ingest_result_{paper_id}.json 并合并，同时做完整性校验。

    模式B - 单文件模式（旧）：

      直接读取 ingest_results.json。

    返回合并后的 results dict，结构与原 ingest_results.json 相同。

    """

    manifest_file = wiki / "ingest_results_manifest.json"

    # ── 模式A：分片 ──

    if manifest_file.exists():

        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

        expected_ids  = manifest.get("paper_ids", [])

        project_id    = manifest.get("project_id", "")

        # 完整性校验：检查每个分片是否都存在

        missing = []

        for pid in expected_ids:

            shard = wiki / f"ingest_result_{pid}.json"

            if not shard.exists():

                missing.append(pid)

        if missing:

            raise FileNotFoundError(

                f"分片不完整，以下论文尚未写入结果文件（请先完成 Step B 写作）："

                f" {', '.join(missing)}"

            )

        # 合并所有分片

        merged_items   = []

        merged_topics  = []

        merged_skipped = manifest.get("skipped", [])

        seen_topics    = set()

        for pid in expected_ids:

            shard_file = wiki / f"ingest_result_{pid}.json"

            shard = json.loads(shard_file.read_text(encoding="utf-8"))

            # 校验 paper_id 一致性

            if shard.get("paper_id") != pid:

                raise ValueError(

                    f"分片文件 ingest_result_{pid}.json 中 paper_id 字段"

                    f" '{shard.get('paper_id')}' 与预期 '{pid}' 不符"

                )

            merged_items.append(shard)

            # 合并话题页（去重，以 filename 为键）

            for t in shard.get("topics", []):

                fname = t.get("filename", "")

                if fname and fname not in seen_topics:

                    merged_topics.append(t)

                    seen_topics.add(fname)

        return {

            "project_id": project_id,

            "items":      merged_items,

            "topics":     merged_topics,

            "skipped":    merged_skipped,

            "_shard_mode": True,          # 内部标记，供清理时识别

            "_expected_ids": expected_ids,

        }

    # ── 模式B：单文件（向后兼容）──

    results_file = wiki / "ingest_results.json"

    if not results_file.exists():

        raise FileNotFoundError(

            "ingest_results.json 不存在。"

            "请写入 LLM 生成结果（单文件或分片均可）。"

        )

    return json.loads(results_file.read_text(encoding="utf-8"))

def cmd_finalize(args):

    project_id = args.project

    wiki = proj_wiki(project_id)

    proj_root = wiki

    try:

        results = _load_results(wiki)

    except FileNotFoundError as e:

        print(json.dumps({"error": str(e)}, ensure_ascii=False))

        sys.exit(1)

    except ValueError as e:

        print(json.dumps({"error": f"分片校验失败：{e}"}, ensure_ascii=False))

        sys.exit(1)

    items   = results.get("items", [])

    skipped = results.get("skipped", [])

    stats = {"ok": 0, "fail": 0, "skip": len(skipped)}

    new_papers   = []

    new_concepts = []

    new_methods  = []

    total_items = len(items)

    finalize_start = time.time()

    for item in items:

        pid      = item["paper_id"]

        paper_md = item.get("paper_md", "")

        concepts = item.get("concepts", [])  # [{name, filename, content, exists}]

        if not paper_md:

            stats["fail"] += 1

            _heartbeat_write(wiki, project_id, stage="finalize",

                             ok=stats["ok"], total=total_items, current=pid,

                             elapsed=time.time()-finalize_start)

            continue

        # 写论文页

        paper_file = wiki / f"{pid}.md"

        paper_file.write_text(paper_md, encoding="utf-8")

        new_papers.append(pid)

        stats["ok"] += 1

        # 刷新心跳

        _heartbeat_write(wiki, project_id, stage="finalize",

                         ok=stats["ok"], total=total_items, current=pid,

                         elapsed=time.time()-finalize_start)

        # 更新 source_index 占位行 -> 真实标题

        title = _extract_title(paper_md)

        _patch_source_index(wiki, pid, title)

        # 写/追加概念页

        for c in concepts:

            cfile = wiki / c["filename"]

            if c.get("exists"):

                # 追加来源文献行

                if not cfile.exists():

                    print(json.dumps({"warn": f"{c['filename']} 标记为 exists=true 但文件不存在，改为新建"}, ensure_ascii=False))

                    content = c.get("content", "")

                    if content:

                        cfile.write_text(content, encoding="utf-8")

                    stats["fail"] += 1

                    continue

                existing_text = cfile.read_text(encoding="utf-8", errors="replace")

                append_line   = c.get("append_line", "")

                # 修复#3: 无论 append_line 是否已追加，都尝试 patch related_papers（幂等）

                patched_text = _patch_related_papers_fm(existing_text, pid)

                if append_line and append_line not in existing_text:

                    # 追加来源文献行到「来源文献」章节末尾

                    patched_text = _append_to_sources_section(patched_text, append_line)

                if patched_text != existing_text:

                    cfile.write_text(patched_text, encoding="utf-8")

                    existing_text = patched_text

                # 修复#2: 在旧概念页「与相关概念的关系」中追加新概念的反向 wikilink

                _patch_related_concepts(wiki, cfile, c.get("filename", ""), concepts, item)

            else:

                cfile.write_text(c.get("content", ""), encoding="utf-8")

            if c["filename"] not in new_concepts:

                new_concepts.append(c["filename"])

        # 写方法页（Fix B3：原先 finalize 完全未处理 methods 字段）

        for m in item.get("methods", []):

            mfname = m.get("filename", "")

            if not mfname:

                continue

            mfile = wiki / mfname

            if m.get("exists"):

                if not mfile.exists():

                    content = m.get("content", "")

                    if content:

                        mfile.write_text(content, encoding="utf-8")

                    continue

                # 追加来源论文 id 到 source_papers frontmatter（幂等）

                existing = mfile.read_text(encoding="utf-8", errors="replace")

                patched  = _patch_source_papers_fm(existing, pid)

                if patched != existing:

                    mfile.write_text(patched, encoding="utf-8")

            else:

                mfile.write_text(m.get("content", ""), encoding="utf-8")

            if mfname not in new_methods:

                new_methods.append(mfname)

    # 写话题页（若有）；修复#1: 同时更新已有话题页的关键论文列表

    new_paper_ids = [item["paper_id"] for item in items if item.get("paper_md")]

    _update_existing_topics(wiki, new_paper_ids, results)

    for t in results.get("topics", []):

        fname   = t.get("filename", "")

        content = t.get("content", "")

        if fname and content:

            (wiki / fname).write_text(content, encoding="utf-8")

            if fname not in new_concepts:

                new_concepts.append(fname)

    # 更新 index.md（去重追加）

    _update_index_md(wiki, results)

    html_err = ''

    # 生成 HTML

    try:

        import subprocess

        gen = SCRIPTS_DIR / "generate_wiki_html.py"

        r = subprocess.run(

            [sys.executable, str(gen), f"--project={project_id}",

             f"--base-dir={BASE_DIR}"],

            capture_output=True, text=True, encoding="utf-8", errors="replace"

        )

        html_ok = r.returncode == 0

        html_err = (r.stderr or r.stdout or '').strip()[-300:] if not html_ok else ''

    except Exception as e:

        html_ok = False

        html_err = str(e)[-300:]

    # 心跳：完成

    _heartbeat_write(wiki, project_id, stage="done",

                     ok=stats["ok"], total=total_items, current="",

                     elapsed=time.time()-finalize_start)

    # 写摄入报告

    total = stats["ok"] + stats["fail"] + stats["skip"]

    report = (

        f"# 摄入报告 - {project_id}\n"

        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}\n"

        f"本批摄入：{total} 篇（成功 {stats['ok']} / 跳过 {stats['skip']} / 失败 {stats['fail']}）\n\n"

        f"新增论文页：{', '.join(new_papers) or '无'}\n"

        f"新增/更新概念页：{', '.join(new_concepts) or '无'}\n"

        f"新增/更新方法页：{', '.join(new_methods) or '无'}\n"

        f"HTML 生成：{'✅' if html_ok else '❌'}\n"

    )

    if skipped:

        report += "\n跳过（重复）：\n" + "".join(f"- {s['path']} → {s['reason']}\n" for s in skipped)

    (wiki / "ingest_report.md").write_text(report, encoding="utf-8")

    # 进度 done

    _progress_write(project_id, "ingest", "done")

    # 释放锁

    release_lock(proj_root)

    # 清理临时文件（含分片模式的所有分片文件）

    for tmp in [wiki / "ingest_plan.json", wiki / "ingest_results.json",

                wiki / "ingest_results_manifest.json"]:

        if tmp.exists():

            tmp.unlink()

    # 清理分片文件

    if results.get("_shard_mode"):

        for pid in results.get("_expected_ids", []):

            shard = wiki / f"ingest_result_{pid}.json"

            if shard.exists():

                shard.unlink()

    print(json.dumps({

        "success": True,

        "stats": stats,

        "new_papers": new_papers,

        "new_concepts": new_concepts,

        "new_methods": new_methods,

        "html": html_ok,

        "html_error": html_err

    }, ensure_ascii=False, indent=2))

# ── 修复辅助函数 ────────────────────────────────────────────────────────────

def _patch_related_papers_fm(text: str, new_pid: str) -> str:

    """修复#3: 更新 frontmatter 的 related_papers 列表，幂等追加 new_pid"""

    def replacer(m):

        current = m.group(1).strip()

        # 解析现有列表

        pids = [p.strip() for p in current.strip('[]').split(',') if p.strip()]

        if new_pid not in pids:

            pids.append(new_pid)

        return f'related_papers: [{", ".join(pids)}]'

    return re.sub(r'related_papers:\s*\[([^\]]*)\]', replacer, text)

def _patch_source_papers_fm(text: str, new_pid: str) -> str:

    """Fix B3: 幂等更新方法页 frontmatter 的 source_papers 列表，追加 new_pid"""

    def replacer(m):

        current = m.group(1).strip()

        pids = [p.strip() for p in current.strip('[]').split(',') if p.strip()]

        if new_pid not in pids:

            pids.append(new_pid)

        joined = ", ".join(pids)

        return f"source_papers: [{joined}]"

    return re.sub(r'source_papers:\s*\[([^\]]*)\]', replacer, text)

def _append_to_sources_section(text: str, append_line: str) -> str:

    """将 append_line 追加到「来源文献」章节末尾（若不存在则追加到文末）"""

    if '## 来源文献' in text:

        # 找到来源文献章节末尾（下一个 ## 或文末）

        def replacer(m):

            section = m.group(0).rstrip()

            return section + '\n' + append_line + '\n'

        new_text = re.sub(

            r'## 来源文献.*?(?=\n## |\Z)',

            replacer, text, count=1, flags=re.DOTALL

        )

        return new_text

    return text.rstrip() + f'\n{append_line}\n'

def _patch_related_concepts(wiki: Path, cfile: Path, this_filename: str,

                             batch_concepts: list, current_item: dict):

    """Fix D5: 仅当已有概念页「与相关概念的关系」节中已包含新概念的引用时，

    才追加对应的反向 wikilink，避免向无关概念页注入噪声链接。"""

    if not cfile.exists():

        return

    text = cfile.read_text(encoding='utf-8', errors='replace')

    # 获取「与相关概念的关系」章节内容

    rel_section_match = re.search(

        r'## \u4e0e\u76f8\u5173\u6982\u5ff5\u7684\u5173\u7cfb.*?(?=\n## |\Z)',

        text, flags=re.DOTALL

    )

    if not rel_section_match:

        return  # 没有关系章节，跳过

    rel_section_text = rel_section_match.group(0)

    # 只处理本批 exists=False 的新概念，且排除自身

    new_concept_ids = [

        c['filename'].replace('.md', '')

        for c in batch_concepts

        if not c.get('exists') and c['filename'] != this_filename

    ]

    if not new_concept_ids:

        return

    changed = False

    for ncid in new_concept_ids:

        link = f'[[{ncid}]]'

        if link in text:

            continue  # 已存在，跳过

        # Fix D5: 仅当该概念已被已有概念页引用时才追加反向链接

        # 判断条件：新概念 id 或其短名出现在「与相关概念的关系」节中

        short_name = ncid.replace('concept_', '')

        if ncid not in rel_section_text and short_name not in rel_section_text:

            continue  # 无关联，不注入

        def replacer(m):

            section = m.group(0).rstrip()

            return section + '\n' + link + '\n'

        text = re.sub(

            r'## \u4e0e\u76f8\u5173\u6982\u5ff5\u7684\u5173\u7cfb.*?(?=\n## |\Z)',

            replacer, text, count=1, flags=re.DOTALL

        )

        changed = True

    if changed:

        cfile.write_text(text, encoding='utf-8')

def _update_existing_topics(wiki: Path, new_paper_ids: list, results: dict):

    """修复#1: 扫描已有话题页，将新论文 id 追加到「关键论文」区域（幂等）"""

    if not new_paper_ids:

        return

    # 收集本批新论文的 topic 标签（用于匹配话题页 topic_name）

    paper_topics: dict[str, list] = {}  # pid -> [topic_name, ...]

    for item in results.get('items', []):

        pid = item.get('paper_id')

        if not pid:

            continue

        pm = item.get('paper_md', '')

        m = re.search(r'^topics:\s*\[([^\]]*)\]', pm, re.MULTILINE)

        if m:

            names = [t.strip().strip("'\"")

                     for t in m.group(1).split(',') if t.strip()]

            paper_topics[pid] = names

    for topic_file in sorted(wiki.glob('topic_*.md')):

        ttext = topic_file.read_text(encoding='utf-8', errors='replace')

        # 读取话题名

        tm = re.search(r'^topic_name:\s*(.+)$', ttext, re.MULTILINE)

        topic_name = tm.group(1).strip().strip("'\"") if tm else topic_file.stem.replace('topic_', '')

        changed = False

        for pid in new_paper_ids:

            link = f'[[{pid}]]'

            if link in ttext:

                continue  # 已存在，跳过

            # 判断该论文是否与此话题相关（topics 字段包含话题名，或话题名包含在论文 topics 中）

            ptopics = paper_topics.get(pid, [])

            # 匹配策略：话题名与论文 topic 标签双向部分匹配。

            # 将论文和话题名均进行分词匹配：任意 2 个字连续出现则认为相关

            topic_stem = topic_file.stem.replace('topic_', '')

            # 提取关键词（去掉单字）做模糊匹配

            def _keywords(s):

                return set(s[i:i+2] for i in range(len(s)-1))

            topic_kw = _keywords(topic_name) | _keywords(topic_stem)

            relevant = any(

                _keywords(pt) & topic_kw

                for pt in ptopics

            )

            if not relevant:

                continue

            # 追加到「关键论文」章节末尾

            if '## 关键论文' in ttext:

                def replacer(m):

                    return m.group(0).rstrip() + '\n' + link + '\n'

                ttext = re.sub(

                    r'## 关键论文.*?(?=\n## |\Z)',

                    replacer, ttext, count=1, flags=re.DOTALL

                )

                changed = True

        if changed:

            topic_file.write_text(ttext, encoding='utf-8')

def _extract_title(paper_md: str) -> str:

    m = re.search(r'^title:\s*["\']?(.+?)["\']?\s*$', paper_md, re.MULTILINE)

    return m.group(1) if m else "(unknown)"

def _patch_source_index(wiki: Path, pid: str, title: str):

    si = wiki / "source_index.md"

    if not si.exists():

        return

    text = si.read_text(encoding="utf-8", errors="replace")

    text = re.sub(

        rf"(\| {re.escape(pid)} \| )\(pending\)( \|)",

        rf"\g<1>{title[:40]}\2",

        text

    )

    si.write_text(text, encoding="utf-8")

def _update_index_md(wiki: Path, results: dict):

    idx = wiki / "index.md"

    if not idx.exists():

        idx.write_text(

            "# Wiki 索引\n\n"

            "## 已收录文献\n\n"

            "| paper_id | 标题 | 作者 | 年份 |\n"

            "|---|---|---|---|\n\n"

            "## 概念页索引\n\n"

            "| 概念文件 | 概念名称 | 来源论文 |\n"

            "|---|---|---|\n\n"

            "## 话题页索引\n\n",

            encoding="utf-8"

        )

    text = idx.read_text(encoding="utf-8", errors="replace")

    # ── 追加论文行到「已收录文献」章节表格 ──

    paper_additions = []

    paper_section_match = re.search(r'## 已收录文献(.*?)(?=\n## |\Z)', text, re.DOTALL)

    paper_section_text = paper_section_match.group(1) if paper_section_match else ""

    for item in results.get("items", []):

        pid = item["paper_id"]

        if pid in paper_section_text:

            continue

        title  = _extract_title(item.get("paper_md", ""))

        year   = item.get("year", "")

        author = item.get("first_author", "")

        paper_additions.append(f"| {pid} | {title[:50]} | {author} | {year} |")

    if paper_additions:

        insert_row = "\n".join(paper_additions) + "\n"

        # 插入到「已收录文献」章节末、下一个 ## 之前

        text = re.sub(

            r'(## 已收录文献.*?)(\n## )',

            lambda m: m.group(1).rstrip() + "\n" + insert_row + m.group(2),

            text, count=1, flags=re.DOTALL

        )

        if paper_additions and insert_row not in text:

            # 没有下一节时，直接追加到文末

            text = text.rstrip() + "\n" + insert_row

    # ── 追加概念行到「概念页索引」章节表格 ──

    concept_additions = []

    for item in results.get("items", []):

        for c in item.get("concepts", []):

            fname = c.get("filename", "")

            if not fname:

                continue

            fname_no_ext = fname.replace(".md", "")

            # 幂等检测：检查概念文件名（不带 .md）是否已在「概念页索引」节中

            concept_section_match = re.search(r'## 概念页索引(.*?)(?=\n## |\Z)', text, re.DOTALL)

            if concept_section_match and fname_no_ext in concept_section_match.group(1):

                continue

            cname = c.get("name", fname_no_ext.replace("concept_", "").replace("_", " "))

            pid   = item["paper_id"]

            concept_additions.append(f"| {fname_no_ext} | {cname} | {pid} |")

    if concept_additions:

        insert_row = "\n".join(concept_additions) + "\n"

        text = re.sub(

            r'(## 概念页索引.*?)(\n## )',

            lambda m: m.group(1).rstrip() + "\n" + insert_row + m.group(2),

            text, count=1, flags=re.DOTALL

        )

        if insert_row not in text:

            text = text.rstrip() + "\n" + insert_row

    # ── 追加话题行到「话题页索引」章节（若本批有话题页）──

    topic_additions = []

    topic_section_match = re.search(r'## 话题页索引(.*?)(?=\n## |\Z)', text, re.DOTALL)

    topic_section_text = topic_section_match.group(1) if topic_section_match else ""

    for t in results.get("topics", []):

        fname = t.get("filename", "")

        if not fname or fname.replace(".md", "") in topic_section_text:

            continue

        tname = fname.replace("topic_", "").replace(".md", "").replace("_", " ")

        topic_additions.append(f"| {fname.replace('.md','')} | {tname} |")

    if topic_additions:

        insert_row = "\n".join(topic_additions) + "\n"

        text = text.rstrip() + "\n" + insert_row

    idx.write_text(text, encoding="utf-8")

# ── --list-plan ─────────────────────────────────────────────────────────────

def cmd_heartbeat(args):

    """打印当前摄入进度（供 LLM/用户随时查询）"""

    wiki = proj_wiki(args.project)

    hb_file = wiki / "ingest_heartbeat.json"

    if not hb_file.exists():

        print(json.dumps({"status": "no_heartbeat",

                          "message": "未找到心跳文件，可能尚未开始摄入或已清理完毕"}, ensure_ascii=False, indent=2))

        return

    data = json.loads(hb_file.read_text(encoding="utf-8"))

    print(json.dumps(data, ensure_ascii=False, indent=2))

def cmd_list_plan(args):

    wiki = proj_wiki(args.project)

    plan_file = wiki / "ingest_plan.json"

    if not plan_file.exists():

        print(json.dumps({"error": "ingest_plan.json 不存在，请先运行 --prepare"}, ensure_ascii=False))

        sys.exit(1)

    plan = json.loads(plan_file.read_text(encoding="utf-8"))

    print(json.dumps({

        "to_ingest": len(plan["items"]),

        "items": [{"paper_id": i["paper_id"], "filename": i["filename"], "text_preview": i["text"][:200]}

                  for i in plan["items"]],

        "skipped": plan["skipped"]

    }, ensure_ascii=False, indent=2))

# ── entry ───────────────────────────────────────────────────────────────────

def main():

    parser = argparse.ArgumentParser(description="knowledge-builder batch ingest helper")

    parser.add_argument("--project", required=True)

    sub = parser.add_subparsers(dest="cmd")

    p_prepare = sub.add_parser("prepare")

    p_prepare.add_argument("--files",  default="")

    p_prepare.add_argument("--folder", default="")

    sub.add_parser("list-plan")

    sub.add_parser("finalize")

    sub.add_parser("heartbeat")

    args = parser.parse_args()

    if args.cmd == "prepare":

        cmd_prepare(args)

    elif args.cmd == "list-plan":

        cmd_list_plan(args)

    elif args.cmd == "finalize":

        cmd_finalize(args)

    elif args.cmd == "heartbeat":

        cmd_heartbeat(args)

    else:

        parser.print_help()

if __name__ == "__main__":

    main()