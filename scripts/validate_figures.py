"""validate_figures.py — 论文图片块校验工具。

用途：
    扫描论文 Markdown 草稿中的 Markdown 图片块（![alt](url) + **图 x-y 标题**），
    依据 runtime/schema/figure_schema.yaml 与 runtime/config/cdn_allowlist.yaml
    校验 caption 格式、章节编号连续性、URL 域名白名单与可达性。

输出协议：
    stdout 第一行：FIGURE_CHECK_RESULT: PASS | FAIL
    后续为详细违规清单。

Exit code：
    0 = 所有图片合规
    1 = 存在违规
    2 = 参数错误

用法：
    python scripts/validate_figures.py \\
        --paper path/to/paper_v1.md \\
        --schema runtime/schema/figure_schema.yaml \\
        --cdn-allowlist runtime/config/cdn_allowlist.yaml \\
        [--check-url-live] [--project-root path/]

注意：
    --check-url-live 默认关闭（审阅意见 5），仅在 CI / 发布前显式开启。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import URLError

import yaml

# 兜底 UTF-8 输出（Windows PowerShell 默认 codepage 可能不是 65001）
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


# 仓库根目录（用于解析默认路径）
ROOT = Path(__file__).resolve().parent.parent


# ============================================================================
# 正则模式
# ============================================================================

# Markdown 图片块：![alt](url)
IMAGE_BLOCK_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")

# 图标题：**图 x-y 标题文本**
CAPTION_PATTERN = re.compile(r"^\*\*图\s+(\d+)-(\d+)\s+(.+?)\*\*\s*$")

# 仅匹配 "图 x-y" 前缀（用于检测 caption 格式不规范，如 **图3-1** 无空格）
CAPTION_LOOSE_PATTERN = re.compile(r"^\*\*\s*图\s*\S")

# 章节标题检测
CHAPTER_HEADING_PATTERN = re.compile(
    r"^##\s+|^#\s+第\s*(\d+)\s*章"
)

# 从 ## 标题中提取章号（如 ## 3 xxx 或 ## 第3章）
CHAPTER_NUM_FROM_HEADING = re.compile(
    r"^(?:##\s+(\d+)[\.\s]|##\s+第\s*(\d+)\s*章|#\s+第\s*(\d+)\s*章)"
)

# HTML img 检测
HTML_IMG_PATTERN = re.compile(r"<img\s", re.IGNORECASE)

# URL 占位符关键词（小写匹配）
PLACEHOLDER_KEYWORDS = ("placeholder", "example.com", "todo", "[image]", "your-cdn")


# ============================================================================
# 数据结构
# ============================================================================

class Violation:
    """单条违规记录。"""

    def __init__(self, code: str, message: str, location: str = ""):
        self.code = code
        self.message = message
        self.location = location

    def format(self) -> str:
        loc = f" (位置：{self.location})" if self.location else ""
        return f"[{self.code}]{loc} {self.message}"


class FigureBlock:
    """解析出的一个图片块。"""

    def __init__(
        self,
        image_line: int,
        image_alt: str,
        image_url: str,
        caption_line: int | None,
        caption_chapter: int | None,
        caption_seq: int | None,
        caption_text: str | None,
        caption_raw: str | None,
        chapter_num: int | None,
    ):
        self.image_line = image_line
        self.image_alt = image_alt
        self.image_url = image_url
        self.caption_line = caption_line
        self.caption_chapter = caption_chapter
        self.caption_seq = caption_seq
        self.caption_text = caption_text
        self.caption_raw = caption_raw
        self.chapter_num = chapter_num


# ============================================================================
# 工具函数
# ============================================================================

def is_placeholder(url: str) -> bool:
    lowered = url.lower()
    return any(kw in lowered for kw in PLACEHOLDER_KEYWORDS)


def detect_chapters(lines: list[str]) -> list[tuple[int, int | None]]:
    """检测章节边界，返回 [(start_line_idx, chapter_num), ...]。"""
    chapters: list[tuple[int, int | None]] = []
    for idx, line in enumerate(lines):
        if not CHAPTER_HEADING_PATTERN.match(line):
            continue
        m = CHAPTER_NUM_FROM_HEADING.match(line)
        if m:
            num = int(m.group(1) or m.group(2) or m.group(3))
            chapters.append((idx, num))
        else:
            heading_match = re.match(r"^##\s+(\d+)", line)
            if heading_match:
                chapters.append((idx, int(heading_match.group(1))))
            else:
                inferred = (chapters[-1][1] + 1) if chapters and chapters[-1][1] is not None else None
                chapters.append((idx, inferred))
    return chapters


def get_chapter_for_line(line_idx: int, chapters: list[tuple[int, int | None]]) -> int | None:
    """给定行号，返回其所在章的章号。"""
    current_chapter: int | None = None
    for start, num in chapters:
        if start > line_idx:
            break
        current_chapter = num
    return current_chapter


def http_head_ok(url: str, timeout: float = 10.0) -> bool:
    """对外部 URL 发 HTTP HEAD，200/301/302 视为 OK。任何异常视为不可达。"""
    try:
        req = Request(url, method="HEAD")
        with urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            return status in (200, 301, 302)
    except (URLError, ValueError, TimeoutError, OSError):
        return False
    except Exception:
        return False


# ============================================================================
# 解析逻辑
# ============================================================================

def find_figures(
    lines: list[str],
    chapters: list[tuple[int, int | None]],
) -> tuple[list[FigureBlock], list[Violation]]:
    """从 markdown 行中提取所有图片块。

    返回 (figures, violations_for_caption_position)。caption-not-adjacent 类违规
    在解析阶段就标记，方便上下文定位。
    """
    figures: list[FigureBlock] = []
    pos_violations: list[Violation] = []
    n = len(lines)

    for idx, line in enumerate(lines):
        m = IMAGE_BLOCK_PATTERN.search(line)
        if not m:
            continue
        image_alt = m.group(1)
        image_url = m.group(2).strip()

        # 向下查找 caption（允许 0-1 个空行）
        caption_line: int | None = None
        caption_chapter: int | None = None
        caption_seq: int | None = None
        caption_text: str | None = None
        caption_raw: str | None = None

        # 跳过最多 1 个空行
        check_idx = idx + 1
        blanks = 0
        while check_idx < n and lines[check_idx].strip() == "":
            blanks += 1
            check_idx += 1
            if blanks > 1:
                break

        if check_idx < n and blanks <= 1:
            candidate = lines[check_idx].strip()
            cm = CAPTION_PATTERN.match(candidate)
            if cm:
                caption_line = check_idx
                caption_chapter = int(cm.group(1))
                caption_seq = int(cm.group(2))
                caption_text = cm.group(3).strip()
                caption_raw = candidate
            else:
                # 检查是否是格式不规范但意图为 caption 的行
                if CAPTION_LOOSE_PATTERN.match(candidate):
                    caption_line = check_idx
                    caption_raw = candidate
                else:
                    # 再向后扫一段，看图注是否被错位放置（允许在 5 行以内）
                    for look in range(check_idx, min(n, check_idx + 6)):
                        cand2 = lines[look].strip()
                        if CAPTION_PATTERN.match(cand2) or CAPTION_LOOSE_PATTERN.match(cand2):
                            pos_violations.append(Violation(
                                "E_CAPTION_NOT_ADJACENT",
                                f"图注位置距离图片过远（图片第 {idx + 1} 行，"
                                f"图注第 {look + 1} 行），中间不得有其他内容",
                                f"第 {idx + 1} 行",
                            ))
                            break

        chapter_num = get_chapter_for_line(idx, chapters)

        figures.append(FigureBlock(
            image_line=idx,
            image_alt=image_alt,
            image_url=image_url,
            caption_line=caption_line,
            caption_chapter=caption_chapter,
            caption_seq=caption_seq,
            caption_text=caption_text,
            caption_raw=caption_raw,
            chapter_num=chapter_num,
        ))

    return figures, pos_violations


# ============================================================================
# 校验逻辑
# ============================================================================

def load_allowlist(path: Path) -> tuple[list[str], list[Violation]]:
    """加载 cdn_allowlist.yaml，返回 (allowed_domains, 加载错误)。"""
    violations: list[Violation] = []
    if not path.exists():
        violations.append(Violation(
            "E_ALLOWLIST_MISSING",
            f"CDN 白名单文件不存在：{path}",
            str(path),
        ))
        return [], violations

    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        violations.append(Violation(
            "E_ALLOWLIST_PARSE",
            f"CDN 白名单 YAML 解析失败：{e}",
            str(path),
        ))
        return [], violations

    domains = data.get("allowed_domains") if isinstance(data, dict) else None
    if not isinstance(domains, list):
        violations.append(Violation(
            "E_ALLOWLIST_FORMAT",
            "CDN 白名单 allowed_domains 缺失或非数组",
            str(path),
        ))
        return [], violations

    return [str(d).strip() for d in domains if d], violations


def domain_in_allowlist(host: str, allowed: list[str]) -> bool:
    host = (host or "").lower()
    for d in allowed:
        d_low = d.lower()
        if host == d_low or host.endswith("." + d_low):
            return True
    return False


def validate_figures(
    lines: list[str],
    figures: list[FigureBlock],
    allowed_domains: list[str],
    check_url_live: bool,
    paper_path: Path,
    project_root: Path | None,
) -> list[Violation]:
    """对所有图片执行校验规则，返回违规列表。"""
    violations: list[Violation] = []

    # 规则：禁止 HTML <img> 标签
    for idx, line in enumerate(lines):
        if HTML_IMG_PATTERN.search(line):
            violations.append(Violation(
                "E_HTML_IMG_TAG",
                "禁止使用 HTML <img> 标签，请改用 Markdown ![](url) 语法",
                f"第 {idx + 1} 行",
            ))

    # 按章分组检查 seq 连续性
    chapter_seq_counters: dict[int, int] = {}

    # 本地文件解析根目录：
    #   - artifacts/charts/ 前缀（新约定）：相对 project_root；未传 --project-root 时，
    #     从 paper_path 推断（drafts/ → 项目根）
    #   - charts/ 前缀（老格式，向后兼容）：相对 paper_path.parent
    inferred_project_root = project_root if project_root else paper_path.parent.parent

    for fig in figures:
        loc = f"第 {fig.image_line + 1} 行"
        url = fig.image_url

        # 规则 1：必须有 caption
        if fig.caption_line is None:
            violations.append(Violation(
                "E_MISSING_CAPTION",
                f"图片下方缺少图注（格式：**图 x-y 标题**）：{url}",
                loc,
            ))
        else:
            # 规则 2a：caption 格式
            if fig.caption_chapter is None or fig.caption_seq is None:
                violations.append(Violation(
                    "E_INVALID_CAPTION_FORMAT",
                    f"图注格式不规范，应为 '**图 x-y 标题**'：{fig.caption_raw}",
                    f"第 {fig.caption_line + 1} 行",
                ))
            else:
                # 规则 2b：caption_text 长度
                if not fig.caption_text or len(fig.caption_text.strip()) < 2:
                    violations.append(Violation(
                        "E_CAPTION_TOO_SHORT",
                        f"图标题过短（至少 2 字符）：'{fig.caption_text}'",
                        f"第 {fig.caption_line + 1} 行",
                    ))

                # 规则 3：chapter_num 与所在章一致
                if fig.chapter_num is not None and fig.caption_chapter != fig.chapter_num:
                    violations.append(Violation(
                        "E_CHAPTER_NUM_MISMATCH",
                        f"图标题章号 ({fig.caption_chapter}) 与所在章 "
                        f"({fig.chapter_num}) 不一致",
                        f"第 {fig.caption_line + 1} 行",
                    ))

                # 规则 4：seq 连续性
                ch = fig.caption_chapter
                expected_seq = chapter_seq_counters.get(ch, 0) + 1
                if fig.caption_seq != expected_seq:
                    violations.append(Violation(
                        "E_SEQ_NUM_DISCONTINUOUS",
                        f"图 {ch}-{fig.caption_seq} 的序号不连续，"
                        f"期望 {ch}-{expected_seq}",
                        f"第 {fig.caption_line + 1} 行",
                    ))
                chapter_seq_counters[ch] = fig.caption_seq

        # 规则 5：URL 校验
        if not url:
            violations.append(Violation(
                "E_URL_PLACEHOLDER",
                "image_url 为空",
                loc,
            ))
            continue

        if is_placeholder(url):
            violations.append(Violation(
                "E_URL_PLACEHOLDER",
                f"image_url 是占位符或示例 URL：{url}",
                loc,
            ))
            continue

        if url.startswith("http://") or url.startswith("https://"):
            parsed = urlparse(url)
            host = parsed.hostname or ""
            if not domain_in_allowlist(host, allowed_domains):
                violations.append(Violation(
                    "E_URL_NOT_WHITELISTED",
                    f"image_url 域名 {host or '(未知)'} 不在 CDN 白名单内："
                    f"{url}",
                    loc,
                ))
                continue

            if check_url_live:
                if not http_head_ok(url):
                    violations.append(Violation(
                        "E_URL_NOT_REACHABLE",
                        f"image_url HTTP HEAD 不可达（非 200/301/302）：{url}",
                        loc,
                    ))
        elif url.startswith("artifacts/charts/"):
            # 新约定：相对 project_root
            if check_url_live:
                local_path = inferred_project_root / url
                if not local_path.exists():
                    violations.append(Violation(
                        "E_LOCAL_FILE_MISSING",
                        f"本地图片文件不存在：{local_path}",
                        loc,
                    ))
        elif url.startswith("charts/"):
            # 老格式（向后兼容）：相对论文父目录
            if check_url_live:
                local_path = paper_path.parent / url
                if not local_path.exists():
                    violations.append(Violation(
                        "E_LOCAL_FILE_MISSING",
                        f"本地图片文件不存在：{local_path}",
                        loc,
                    ))
        else:
            violations.append(Violation(
                "E_URL_NOT_WHITELISTED",
                f"image_url 协议或路径不被允许（必须 https:// 或 artifacts/charts/ 或 charts/）：{url}",
                loc,
            ))

    return violations


# ============================================================================
# 报告输出
# ============================================================================

def render_report(violations: list[Violation]) -> str:
    """生成校验报告。"""
    result = "FAIL" if violations else "PASS"
    lines_out: list[str] = [f"FIGURE_CHECK_RESULT: {result}"]

    if violations:
        lines_out.append("")
        lines_out.append(f"共 {len(violations)} 条违规：")
        lines_out.append("")
        for idx, v in enumerate(violations, start=1):
            lines_out.append(f"  [{idx}] {v.code}")
            if v.location:
                lines_out.append(f"      位置：{v.location}")
            lines_out.append(f"      说明：{v.message}")
            lines_out.append("")
    else:
        lines_out.append("")
        lines_out.append("所有图片校验通过。")

    return "\n".join(lines_out)


# ============================================================================
# 主流程
# ============================================================================

def main() -> int:
    parser = argparse.ArgumentParser(
        description="校验论文草稿中的图片块格式、编号与 URL 合法性"
    )
    parser.add_argument(
        "--paper",
        type=Path,
        required=True,
        help="论文 Markdown 文件路径",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=ROOT / "runtime" / "schema" / "figure_schema.yaml",
        help="figure_schema.yaml 路径（当前仅做存在性检查，校验规则已内置）",
    )
    parser.add_argument(
        "--cdn-allowlist",
        type=Path,
        default=ROOT / "runtime" / "config" / "cdn_allowlist.yaml",
        help="CDN 域名白名单 YAML 路径",
    )
    parser.add_argument(
        "--check-url-live",
        action="store_true",
        default=False,
        help="是否对外部 URL 发 HTTP HEAD、对本地路径做 os.path.exists 检查（默认关闭）",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="项目根目录（用于解析 artifacts/charts/ 本地相对路径；未传时从 paper 路径推断 paper.parent.parent）",
    )
    parser.add_argument(
        "--outline",
        type=Path,
        default=None,
        help="outline.json 路径（传入后对 needs_figure=true 的章节检查是否有图，缺图报 E_CHAPTER_NO_FIGURE）",
    )
    args = parser.parse_args()

    # 校验参数
    if not args.paper.exists():
        print(f"错误：论文文件不存在：{args.paper}", file=sys.stderr)
        return 2

    if args.schema and not args.schema.exists():
        print(f"错误：schema 文件不存在：{args.schema}", file=sys.stderr)
        return 2

    if not args.cdn_allowlist.exists():
        print(f"错误：CDN 白名单文件不存在：{args.cdn_allowlist}", file=sys.stderr)
        return 2

    if args.project_root and not args.project_root.exists():
        print(f"错误：project-root 目录不存在：{args.project_root}", file=sys.stderr)
        return 2

    # 读取论文
    text = args.paper.read_text(encoding="utf-8")
    lines = text.splitlines()

    # 加载 CDN 白名单
    allowed_domains, load_violations = load_allowlist(args.cdn_allowlist)

    # 解析章节
    chapters = detect_chapters(lines)

    # 解析图片块
    figures, pos_violations = find_figures(lines, chapters)

    # 校验
    violations = (
        load_violations
        + pos_violations
        + validate_figures(
            lines,
            figures,
            allowed_domains,
            args.check_url_live,
            args.paper,
            args.project_root,
        )
    )

    # ── 新增：outline 驱动的"章节必须有图"检查 ────────────────────────────
    if getattr(args, "outline", None) and args.outline.exists():
        try:
            import json as _json
            outline_data = _json.loads(args.outline.read_text(encoding="utf-8"))
            chapters_with_figures: set[int] = {
                fig.chapter_num for fig in figures if fig.chapter_num is not None
            }
            for ch in outline_data.get("chapters", []):
                hints = ch.get("multimodal_hints") or {}
                if hints.get("needs_figure"):
                    try:
                        ch_id = int(ch.get("chapter_id", ch.get("id", "-1")))
                    except (ValueError, TypeError):
                        continue
                    if ch_id not in chapters_with_figures:
                        violations.append(Violation(
                            "E_CHAPTER_NO_FIGURE",
                            (
                                f"第 {ch_id} 章（{ch.get('chapter_title', ch.get('title', ''))}）"
                                " outline 标注 needs_figure=true，但正文中未找到任何图块。"
                                " 请调用 draw_chart 生成图表后重新合稿。"
                            ),
                            f"章节 {ch_id}",
                        ))
        except Exception as e:
            print(f"[validate_figures] outline 读取失败（非阻断）：{e}", file=sys.stderr)
    # ── 检查结束 ────────────────────────────────────────────────────────────

    # 输出报告
    print(render_report(violations))
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
