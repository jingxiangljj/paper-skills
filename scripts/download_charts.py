#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
download_charts.py — 下载 draw_chart 返回的图片到项目本地 artifacts/charts/ 目录。

CDN URL 可能过期，本地持久化确保论文 PDF 不会 404。
落盘失败时不阻塞写作流程，调用方可回退使用原始 image_url。

Exit codes:
    0 = success (or idempotent skip)
    1 = download / network error (manifest still written with status=failed)
    2 = bad arguments
    3 = manifest write error
"""

import os
import sys
import json
import argparse
import tempfile
import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

# UTF-8 输出兜底（Windows PowerShell codepage 兼容）
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CHART_TYPE_EXT_MAP = {
    "AntV": ".png",
    "PlantUML": ".svg",
    "Infographic": ".png",
}

CONTENT_TYPE_EXT_MAP = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/svg+xml": ".svg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}

DOWNLOAD_TIMEOUT = 60  # seconds


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_project_root(project: str = None, project_root: str = None) -> Path:
    """Resolve project root directory from args."""
    if project_root:
        return Path(project_root).expanduser().resolve()
    if project:
        return Path("~/.research-assistant/projects").expanduser().resolve() / project
    return None


def _determine_extension(chart_type: str, content_type: str = None) -> str:
    """Determine file extension from Content-Type header, fallback to chart_type map."""
    if content_type:
        # Strip parameters like charset
        mime = content_type.split(";")[0].strip().lower()
        if mime in CONTENT_TYPE_EXT_MAP:
            return CONTENT_TYPE_EXT_MAP[mime]
    return CHART_TYPE_EXT_MAP.get(chart_type, ".png")


def _read_manifest(manifest_path: Path) -> list:
    """Read existing manifest or return empty list."""
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return []


def _write_manifest_atomic(manifest_path: Path, records: list) -> None:
    """Write manifest atomically via temp file + rename."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd = None
    tmp_path = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(manifest_path.parent),
            prefix="manifest_",
            suffix=".tmp",
        )
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            tmp_fd = None  # os.fdopen takes ownership
            json.dump(records, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, str(manifest_path))
    except Exception:
        # Clean up temp file on failure
        if tmp_fd is not None:
            os.close(tmp_fd)
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _find_existing_record(records: list, chart_id: str) -> dict:
    """Find existing record by chart_id."""
    for rec in records:
        if rec.get("chart_id") == chart_id:
            return rec
    return None


def _build_output(record: dict) -> str:
    """Build stdout output per protocol."""
    status = "OK" if record.get("download_status") == "ok" else "FAILED"
    line1 = f"DOWNLOAD_RESULT: {status}"
    payload = json.dumps(record, ensure_ascii=False, indent=2)
    return f"{line1}\n{payload}"


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def download_chart(
    project_root: Path,
    image_url: str,
    chart_id: str,
    chart_type: str,
    diagram_source_file: str = None,
    figure_description: str = None,
) -> int:
    """Download chart image and update manifest. Returns exit code."""

    # Validate URL
    parsed = urlparse(image_url)
    if not parsed.scheme or not parsed.netloc:
        print("DOWNLOAD_RESULT: FAILED")
        print(json.dumps({"error": "Invalid URL format", "url": image_url}, ensure_ascii=False))
        return 2

    charts_dir = project_root / "artifacts" / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = charts_dir / "manifest.json"

    # Read existing manifest
    records = _read_manifest(manifest_path)

    # Idempotency check
    existing = _find_existing_record(records, chart_id)
    if existing and existing.get("download_status") == "ok":
        local_path = existing.get("local_path")
        if local_path:
            full_local = project_root / local_path
            if full_local.exists():
                # Already downloaded, skip
                print(_build_output(existing))
                return 0

    # Timestamp for filename
    now = datetime.datetime.now()
    timestamp_file = now.strftime("%Y%m%d_%H%M%S")
    timestamp_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Read diagram source if provided
    diagram_source = None
    if diagram_source_file:
        src_path = Path(diagram_source_file).expanduser()
        if src_path.exists():
            try:
                with open(src_path, "r", encoding="utf-8") as f:
                    diagram_source = f.read()
            except OSError:
                pass

    # Attempt download
    download_status = "ok"
    local_rel_path = None
    exit_code = 0

    try:
        req = Request(image_url, method="GET")
        req.add_header("User-Agent", "paper-skills/download_charts 1.0")
        with urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp:
            content_type = resp.headers.get("Content-Type", "")
            ext = _determine_extension(chart_type, content_type)
            filename = f"{chart_id}_{chart_type}_{timestamp_file}{ext}"
            dest_path = charts_dir / filename
            data = resp.read()

        with open(dest_path, "wb") as f:
            f.write(data)

        local_rel_path = f"artifacts/charts/{filename}"

    except (URLError, HTTPError, OSError, TimeoutError) as e:
        download_status = "failed"
        exit_code = 1
        # Log error to stderr, don't block
        print(f"[download_charts] Download failed: {e}", file=sys.stderr)

    # Build record
    record = {
        "chart_id": chart_id,
        "source_url": image_url,
        "local_path": local_rel_path,
        "chart_type": chart_type,
        "diagram_source": diagram_source,
        "figure_description": figure_description,
        "downloaded_at": timestamp_iso,
        "download_status": download_status,
    }

    # Update manifest: replace existing record for same chart_id, or append
    if existing:
        records = [r for r in records if r.get("chart_id") != chart_id]
    records.append(record)

    try:
        _write_manifest_atomic(manifest_path, records)
    except Exception as e:
        print("DOWNLOAD_RESULT: FAILED")
        print(json.dumps({"error": f"Manifest write error: {e}"}, ensure_ascii=False))
        return 3

    # Output
    print(_build_output(record))
    return exit_code


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Download chart images from cloud API to local project artifacts."
    )
    parser.add_argument("--project", type=str, help="Project ID (resolves to ~/.research-assistant/projects/{project}/)")
    parser.add_argument("--project-root", type=str, help="Explicit project root path (overrides --project)")
    parser.add_argument("--image-url", type=str, required=True, help="Image URL to download")
    parser.add_argument("--chart-id", type=str, required=True, help="Unique chart identifier")
    parser.add_argument("--chart-type", type=str, required=True, choices=["AntV", "PlantUML", "Infographic"],
                        help="Chart type (determines default extension)")
    parser.add_argument("--diagram-source-file", type=str, default=None,
                        help="Path to diagram source file (echarts JSON, @startuml, etc.)")
    parser.add_argument("--figure-description", type=str, default=None,
                        help="Figure description text")

    args = parser.parse_args()

    # Resolve project root
    project_root = _resolve_project_root(args.project, args.project_root)
    if not project_root:
        print("DOWNLOAD_RESULT: FAILED")
        print(json.dumps({"error": "Must provide --project or --project-root"}, ensure_ascii=False))
        sys.exit(2)

    exit_code = download_chart(
        project_root=project_root,
        image_url=args.image_url,
        chart_id=args.chart_id,
        chart_type=args.chart_type,
        diagram_source_file=args.diagram_source_file,
        figure_description=args.figure_description,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
