#!/usr/bin/env python3
"""
Research Assistant Cloud SDK
封装 paper-agent server 当前暴露的全部 paper 工具接口。
"""

import os
import sys
import json
import time
import uuid
import argparse
import http.client
import mimetypes
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

# 共享常量统一从 cloud_common 导入，避免与 check_quota.py 漂移
sys.path.insert(0, str(Path(__file__).parent))
from cloud_common import (  # noqa: E402
    DEFAULT_BASE_URL,
    SDK_TIMEOUT,
    ErrorReason,
)

# 兜底 UTF-8 输出（Windows PowerShell 默认 codepage 可能不是 65001，
# 导致打印含中文 / emoji 的响应时 UnicodeEncodeError）
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


class PaperAgentError:
    """
    server 业务错误码常量（向后兼容别名，新代码请直接使用 cloud_common.ErrorReason）。

    服务端在响应 `reason` 字段透传；`code` 字段是 HTTP 风格状态码（400/403/502...），
    多个不同业务错误可能共享同一个 code，请用 reason 做精确路由。

    所有常量均引用 ErrorReason 的同名属性，单一真相源在 cloud_common.py。
    """
    POINTS_ACCOUNT_NOT_FOUND   = ErrorReason.POINTS_ACCOUNT_NOT_FOUND
    POINTS_ACCOUNT_FROZEN      = ErrorReason.POINTS_ACCOUNT_FROZEN
    INSUFFICIENT_POINTS        = ErrorReason.INSUFFICIENT_POINTS
    POINTS_CONSUME_LOCK_FAILED = ErrorReason.POINTS_CONSUME_LOCK_FAILED
    PAPER_CAPABILITY_FAILED    = ErrorReason.PAPER_CAPABILITY_FAILED
    PAPER_INVALID_PARAMS       = ErrorReason.PAPER_INVALID_PARAMS
    INVALID_USER               = ErrorReason.INVALID_USER
    # 顺带补齐：原 PaperAgentError 没有 API_KEY_INVALID
    API_KEY_INVALID            = ErrorReason.API_KEY_INVALID


class ResearchCloudSDK:
    """paper-agent server SDK；覆盖全部 10 个 paper 工具接口。
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = SDK_TIMEOUT,
    ):
        """
        Args:
            api_key: 用户在 paper-agent 注册后拿到的 pa_xxx 个人 key（key 即身份）。
                     未提供时从 RESEARCH_CLOUD_API_KEY 读取。
                     **每个用户一把独立的 key**：不同用户共享同一把 key 等于共享账户，
                     扣费会全部计到 key 对应的 user_id 头上。
            base_url: paper-agent server 地址（含 /paper_agent_v2/api/v1 前缀）。
            timeout: 单次请求超时（秒），默认 SDK_TIMEOUT（180s，对齐 server 端 3min 上限）。
        """
        self.api_key = api_key or os.getenv("RESEARCH_CLOUD_API_KEY")
        if not self.api_key:
            raise ValueError(
                "API key is required. Set RESEARCH_CLOUD_API_KEY or pass api_key."
            )

        self.base_url = (
            base_url
            or os.getenv("RESEARCH_CLOUD_BASE_URL")
            or DEFAULT_BASE_URL
        ).rstrip("/")
        self.timeout = timeout

    # ------------------------------------------------------------------
    # 内部：统一请求 / 响应处理
    # ------------------------------------------------------------------

    def _request(
        self,
        endpoint: str,
        data: Dict[str, Any],
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        统一请求方法。

        - 包裹 base.uid / base.request_id（trace）/ base.idempotency_key（业务幂等键）
        - 解析 kratos 响应 {code, message, data} 为 {success, result/error/code}
        - HTTP 200 + code != 0 视为业务错误

        语义说明（2026-05 server 端调整）：

          - request_id：**纯追踪 ID**。server 不再用它做扣分幂等，传不传都不影响计费；
            SDK 默认生成 UUID 落到日志里方便排查。
          - idempotency_key：**显式幂等键**。传 → server 用作 hold BizID，同 key 重发命中同一 hold
            （上次失败 release 后可重试、上次成功 confirmed 会返 POINTS_DUPLICATE_REQUEST）；
            不传 → server 端每次调用生成独立 UUID，调用相互独立、不会撞旧记录。

          网络抖动重试 / 客户端超时复发想要"不重复扣分"时显式传 idempotency_key；
          普通调用直接留空即可。
        """
        url = f"{self.base_url}/{endpoint}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ResearchAssistant-OpenClaw-Plugin/1.0",
        }

        base_block: Dict[str, Any] = {
            "request_id": request_id or str(uuid.uuid4()),
        }
        if idempotency_key:
            base_block["idempotency_key"] = idempotency_key
        body = {
            "base": base_block,
            **data,
        }
        body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return self._dispatch_http(url, body_bytes, headers)

    def _request_multipart(
        self,
        endpoint: str,
        file_path: str,
        file_name: str,
        extra_fields: Dict[str, str],
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Multipart 上传（/aigc-file-reduce / /aigc-detect 的本地文件路径）。

        server upload_http.go 把 idempotency_key / file_name / file_type_hint 当
        平铺 form 字段读，不嵌套在 base 下；request_id 同样作为顶层 form 字段透传。
        相比 JSON + base64 路径，multipart 没有 33% 的体积膨胀，是大文件首选。
        """
        p = Path(file_path)
        file_bytes = p.read_bytes()
        actual_name = file_name or p.name
        mime = mimetypes.guess_type(actual_name)[0] or "application/octet-stream"

        boundary = f"----PaperAgentSDK{uuid.uuid4().hex}"
        b = boundary.encode("ascii")
        fields: Dict[str, str] = {
            "request_id": request_id or str(uuid.uuid4()),
            "file_name": actual_name,
        }
        if idempotency_key:
            fields["idempotency_key"] = idempotency_key
        for k, v in extra_fields.items():
            if v:
                fields[k] = v

        parts: List[bytes] = []
        for k, v in fields.items():
            parts.append(
                b"--" + b + b"\r\n"
                b'Content-Disposition: form-data; name="' + k.encode("ascii") + b"\"\r\n\r\n"
                + str(v).encode("utf-8") + b"\r\n"
            )
        parts.append(
            b"--" + b + b"\r\n"
            b'Content-Disposition: form-data; name="file"; filename="'
            + actual_name.encode("utf-8") + b"\"\r\n"
            b"Content-Type: " + mime.encode("ascii") + b"\r\n\r\n"
        )
        parts.append(file_bytes)
        parts.append(b"\r\n--" + b + b"--\r\n")
        body_bytes = b"".join(parts)

        url = f"{self.base_url}/{endpoint}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "ResearchAssistant-OpenClaw-Plugin/1.0",
        }
        return self._dispatch_http(url, body_bytes, headers)

    def _dispatch_http(
        self,
        url: str,
        body_bytes: bytes,
        headers: Dict[str, str],
    ) -> Dict[str, Any]:
        """HTTP 发包 + kratos 响应壳解析，JSON / multipart 共用。"""
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=self.timeout)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=self.timeout)

        try:
            conn.request("POST", path, body=body_bytes, headers=headers)
            response = conn.getresponse()
            status_code = response.status
            response_bytes = response.read()
        except Exception as e:
            return {"success": False, "error": f"network error: {e}"}
        finally:
            conn.close()

        # kratos 业务错（INSUFFICIENT_POINTS 等）会返 HTTP 400 + JSON body 带
        # {code, reason, message}；要先尝试解 JSON，再回落到 HTTP 状态码，否则
        # 调用方拿不到 reason 没法路由。
        try:
            payload = json.loads(response_bytes.decode("utf-8"))
        except Exception:
            payload = None

        if isinstance(payload, dict) and "code" in payload:
            code = payload.get("code", -1)
            if code == 0:
                return {"success": True, "result": payload.get("data", {})}
            return {
                "success": False,
                "code": code,
                "reason": payload.get("reason", ""),  # 字符串常量，对应 PaperAgentError
                "error": payload.get("message", "unknown error"),
            }

        if status_code == 401:
            return {"success": False, "error": "auth failed (invalid or revoked api_key)"}
        return {"success": False, "error": f"HTTP {status_code}: {response_bytes[:200].decode('utf-8', errors='replace')}"}

    # ------------------------------------------------------------------
    # 工具方法（与 server paper.proto 一一对应）
    # ------------------------------------------------------------------

    def search_papers(
        self,
        query: str,
        platform: str = "",
        max_results: int = 10,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        统一论文搜索：通过 platform 选择数据源。

        Args:
            query: 关键词
            platform: 数据源（all / openalex / pubmed / biorxiv / medrxiv / doaj / iacr）；
                      传 "all" 时上游会聚合所有源的结果；留空时由 server 网关使用默认源（当前默认 OpenAlex）
            max_results: 最大返回条数
            request_id: 可选追踪 ID（不传则随机 UUID）；纯日志用，不再影响计费幂等
            idempotency_key: 可选显式幂等键；需要"网络重发不重复扣分"时显式传同一个 key
        Returns 成功时 result: {session_id, papers: [{title, authors, abstract, url, published, platform}]}
        """
        return self._request(
            "paper/search",
            {"query": query, "platform": platform, "max_results": max_results},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def search_academic_papers(
        self,
        query: str,
        max_results: int = 10,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        学术检索（内部学术库）。

        Args:
            query: 关键词
            max_results: 最大返回条数
            request_id: 可选追踪 ID；不影响计费幂等
            idempotency_key: 可选显式幂等键
        Returns 成功时 result: {session_id, papers: [{title, authors, abstract, url, published, platform}]}
        """
        return self._request(
            "paper/academic-search",
            {"query": query, "max_results": max_results},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def deaigc(
        self,
        content: str,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        段落降 AIGC。

        Args:
            content: 待降重的文本段
            request_id: 可选追踪 ID；不影响计费幂等
            idempotency_key: 可选显式幂等键
        Returns 成功时 result: {session_id, content}
        """
        return self._request(
            "paper/deaigc",
            {"content": content},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def reduce_repetition(
        self,
        paper_part: str,
        similar_text: str,
        preceding_text: str = "",
        following_text: str = "",
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        段落降重。

        Args:
            paper_part: 待降重的段落
            similar_text: 相似/原文内容
            preceding_text: 可选；上一段。喂给上游做段间衔接，缺省时不传。
            following_text: 可选；下一段。同上。
            request_id: 可选追踪 ID；不影响计费幂等
            idempotency_key: 可选显式幂等键
        Returns 成功时 result: {session_id, content}
        """
        body: Dict[str, Any] = {
            "paper_part": paper_part,
            "similar_text": similar_text,
        }
        if preceding_text:
            body["preceding_text"] = preceding_text
        if following_text:
            body["following_text"] = following_text
        return self._request(
            "paper/reduce-repetition",
            body,
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def draw_chart(
        self,
        agent_user_input: str,
        chart_type: str = "AntV",
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        聚合绘图（route: agg_drawing）。

        Args:
            agent_user_input: 上游入参，自由拼装；既可以是纯自然语言绘图需求，
                也可以把 markdown 表格 / 结构化数据嵌进去。**与下游 inputs 1:1**，
                不要再单独拆 markdown_table / task_description——server 已 reserved 旧字段。
            chart_type: 必填，必须是 ``PlantUML`` / ``AntV`` / ``Infographic`` 之一；
                server 网关在调用 dify 之前提前校验，传其它值会立刻返回
                ``PAPER_INVALID_PARAMS``。
            request_id: 可选追踪 ID；不影响计费幂等
            idempotency_key: 可选显式幂等键
        Returns 成功时 result:
            {session_id, image_url, diagram_source, figure_description}
            - image_url: 生成图的 SVG/PNG URL
            - diagram_source: 图源码（PlantUML 的 @startuml.../AntV spec JSON 等）
            - figure_description: 图说明文本
        """
        return self._request(
            "paper/draw-chart",
            {
                "agent_user_input": agent_user_input,
                "chart_type": chart_type,
            },
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def reduce_file_aigc(
        self,
        file_url: Optional[str] = None,
        file_name: str = "",
        *,
        file_path: Optional[str] = None,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        文档级降 AIGC（整篇文档）。

        Args:
            file_url: 文档已存在的公网 URL；走 JSON 透传，server 不重复下载。
            file_name: 文件名（保留扩展名）；file_path 缺省时从路径推断。
            file_path: 本地文件路径；直接 multipart 上传到端点（端点原生支持）。
            request_id: 可选追踪 ID；不影响计费幂等。
            idempotency_key: 可选显式幂等键。
        file_url / file_path **二选一**：skill 本地拿到文档时用 file_path，已有
        公网 URL 时传 file_url。
        Returns 成功时 result: {session_id, success, object_url, file_name, error_message}
        """
        return self._call_file_endpoint(
            "paper/aigc-file-reduce",
            file_url=file_url,
            file_name=file_name,
            file_path=file_path,
            extra_fields={},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def detect_aigc(
        self,
        file_url: Optional[str] = None,
        file_name: str = "",
        file_type_hint: str = "",
        *,
        file_path: Optional[str] = None,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        AIGC 率检测（整篇文档）。

        Args:
            file_url: 文档已存在的公网 URL；走 JSON 透传。
            file_name: 文件名；file_path 缺省时从路径推断。
            file_type_hint: 必填；文件类型提示（如 "PDF" / "Word" / "TXT"）。
                上游 prod_aigc_rate 强制要求，空值会被 server 直接 400。
            file_path: 本地文件路径；直接 multipart 上传到端点（端点原生支持，
                与 reduce_file_aigc 对称）。
            request_id: 可选追踪 ID；不影响计费幂等。
            idempotency_key: 可选显式幂等键。
        file_url / file_path **二选一**。
        Returns 成功时 result: {session_id, success, html_url, pdf_url, result, report_id}
        """
        if not file_type_hint:
            raise ValueError("file_type_hint is required (e.g. 'PDF' / 'Word' / 'TXT')")
        return self._call_file_endpoint(
            "paper/aigc-detect",
            file_url=file_url,
            file_name=file_name,
            file_path=file_path,
            extra_fields={"file_type_hint": file_type_hint},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def _call_file_endpoint(
        self,
        endpoint: str,
        *,
        file_url: Optional[str],
        file_name: str,
        file_path: Optional[str],
        extra_fields: Dict[str, str],
        request_id: Optional[str],
        idempotency_key: Optional[str],
    ) -> Dict[str, Any]:
        """
        /aigc-file-reduce 和 /aigc-detect 的统一分发：

          - file_url → JSON 透传给 server，由 server 决定是否下载
          - file_path → 直接 multipart 到该端点（server 两端都原生支持）

        file_url / file_path 互斥；不再提供 base64 JSON 路径，因为 multipart 没有
        33% 体积膨胀，是上传字节的唯一首选。
        """
        if (file_url is None) == (file_path is None):
            raise ValueError("exactly one of file_url / file_path is required")

        if file_url is not None:
            if not file_name:
                raise ValueError("file_name is required when using file_url")
            body: Dict[str, Any] = {"file_url": file_url, "file_name": file_name}
            body.update(extra_fields)
            return self._request(
                endpoint,
                body,
                request_id=request_id,
                idempotency_key=idempotency_key,
            )

        return self._request_multipart(
            endpoint,
            file_path=file_path,
            file_name=file_name,
            extra_fields=extra_fields,
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def generate_summary_keywords(
        self,
        messages: List[Dict[str, str]],
        model: str = "",
        temperature: float = 0.0,
        max_tokens: int = 0,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        摘要 + 关键词生成（Chat Completions 风格）。

        Args:
            messages: [{"role": "system|user|assistant", "content": "..."}, ...]
            model: 可选；指定下游模型，留空走 server 默认
            temperature: 可选；0 表示不传给下游
            max_tokens: 可选；0 表示不传给下游
            request_id: 可选追踪 ID；不影响计费幂等
            idempotency_key: 可选显式幂等键
        Returns 成功时 result: {session_id, content}
        """
        body: Dict[str, Any] = {"messages": messages}
        if model:
            body["model"] = model
        if temperature:
            body["temperature"] = temperature
        if max_tokens:
            body["max_tokens"] = max_tokens
        return self._request(
            "paper/summary-keywords",
            body,
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def aggregate_search(
        self,
        keyword: str,
        limit: int = 10,
        session_id: str = "",
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        网页聚合搜索（不扣分）。

        Args:
            keyword: 关键词
            limit: 最大条数
            session_id: 可选；客户端会话 ID，server 透传给下游
            request_id: 可选追踪 ID；本接口不扣分，仅用于日志关联
            idempotency_key: 不扣分接口理论上无需幂等键；保留位让 SDK 接口形状统一
        Returns 成功时 result: {session_id, documents: [{title, url, summary, content}]}
        """
        body: Dict[str, Any] = {"keyword": keyword, "limit": limit}
        if session_id:
            body["session_id"] = session_id
        return self._request(
            "paper/aggregate-search",
            body,
            request_id=request_id,
            idempotency_key=idempotency_key,
        )

    def fetch_url(
        self,
        url: str,
        request_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        网页抓取（不扣分）。

        Args:
            url: 待抓取的 URL
            request_id: 可选追踪 ID；本接口不扣分，仅用于日志关联
            idempotency_key: 不扣分接口理论上无需幂等键；保留位让 SDK 接口形状统一
        Returns 成功时 result: {session_id, status_code, url, content}
        """
        return self._request(
            "paper/fetch-url",
            {"url": url},
            request_id=request_id,
            idempotency_key=idempotency_key,
        )


# ---------------------------------------------------------------------------
# Retry helper
# ---------------------------------------------------------------------------

# DEFAULT_RETRYABLE_REASONS：server 端语义上"同 idempotency_key 直接重试"安全的 reason 集合。
#
# - PAPER_CAPABILITY_FAILED：远端 paper-cloud 工具或网关失败，server 已 ReleaseHold。
# - POINTS_CONSUME_LOCK_FAILED：redis 锁抢占失败，瞬时；同 key 再来一遍即可。
# - HTTP_*：基础设施层瞬时错；server 已经把 hold 释放（capErr）。
#
# 显式不在重试名单内的：
#   - INSUFFICIENT_POINTS / POINTS_ACCOUNT_FROZEN / API_KEY_INVALID / INVALID_USER：
#     都是"无论重试多少次都会失败"的状态，直接抛给调用方。
#   - PAPER_INVALID_PARAMS：参数错，重试白浪费。
#   - POINTS_DUPLICATE_REQUEST：server 已确认上次扣分成功，再重试只会继续 409；
#     由 helper 单独 short-circuit，不走 retryable 名单。
DEFAULT_RETRYABLE_REASONS: Tuple[str, ...] = (
    ErrorReason.PAPER_CAPABILITY_FAILED,
    ErrorReason.POINTS_CONSUME_LOCK_FAILED,
    "HTTP_GET_ERROR",
    "HTTP_POST_ERROR",
    "HTTP_DELETE_ERROR",
)


def call_with_retry(
    fn: Callable[..., Dict[str, Any]],
    *args: Any,
    idempotency_key: Optional[str] = None,
    max_attempts: int = 3,
    backoff_base: float = 1.0,
    backoff_cap: float = 30.0,
    retryable_reasons: Tuple[str, ...] = DEFAULT_RETRYABLE_REASONS,
    sleep: Callable[[float], None] = time.sleep,
    **kwargs: Any,
) -> Dict[str, Any]:
    """
    SDK 工具方法的指数退避重试 helper。

    用法::

        resp = call_with_retry(
            sdk.detect_aigc,
            file_path="paper.pdf",
            file_type_hint="PDF",
        )
        # resp["_meta"]["idempotency_key"] 拿出来跟你的 task 一起落盘，
        # 下次跨进程重试时回传同一 key 即可"接着上次"。

    Args:
        fn: SDK 实例方法，如 ``sdk.search_papers``。helper 会以 ``**kwargs`` 注入
            ``idempotency_key``，所以 fn 必须接受这个关键字参数（所有 paper-agent
            SDK 工具方法都已对齐）。
        *args / **kwargs: 透传给 fn 的业务参数。
        idempotency_key: 显式幂等键；不传时 helper 自动生成 UUID。**跨进程重试时
            必须显式传同一个 key**，否则会被 server 当成新逻辑请求重新扣分。
        max_attempts: 最大尝试次数（含第一次），默认 3。
        backoff_base / backoff_cap: 指数退避：第 n 次失败后 sleep
            ``min(cap, base * 2**n)`` 秒，n 从 0 开始。
        retryable_reasons: 命中其中之一的业务错误才会触发下一轮；其它直接返回。
        sleep: 注入点，便于测试。

    Returns:
        最后一次 SDK 响应。无论成功、用尽尝试、还是命中不可重试错误都会原样返回；
        额外塞一个 ``_meta`` 字段：

            {
                "_meta": {
                    "idempotency_key": "<helper 用过的 key>",
                    "attempts": <实际尝试次数>,
                }
            }

        遇到 ``POINTS_DUPLICATE_REQUEST`` 立刻停（详见模块顶部注释解释为什么）；
        ``_meta.attempts`` 反映实际发了几次请求。

    注意：本 helper 只覆盖进程内重试。跨进程 / 跨脚本"挑出失败 task 重跑"，
    调用方仍需把 ``idempotency_key`` 与 task 输入一起落盘，由调用方自己控制
    "下次启动时还要不要重试"。
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")

    key = idempotency_key or str(uuid.uuid4())
    kwargs["idempotency_key"] = key

    last_resp: Dict[str, Any] = {}
    for attempt in range(max_attempts):
        last_resp = fn(*args, **kwargs)
        if last_resp.get("success"):
            break

        reason = last_resp.get("reason", "")
        if reason == ErrorReason.POINTS_DUPLICATE_REQUEST:
            # server 端已确认上次扣分；本次没有再调远端、也没新扣分，但 SDK 拿不到
            # 上次的 result payload。调用方需要从本地缓存 / 上游 artifact 回放。
            break
        # 业务错误带明确 reason 但不在重试名单：参数 / 鉴权 / 余额类，不可重试。
        if reason and reason not in retryable_reasons:
            break
        # 已经是最后一次尝试，别再 sleep。
        if attempt + 1 >= max_attempts:
            break

        sleep(min(backoff_cap, backoff_base * (2 ** attempt)))

    last_resp["_meta"] = {
        "idempotency_key": key,
        "attempts": attempt + 1,
    }
    return last_resp


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Research Assistant Cloud SDK CLI")
    parser.add_argument(
        "command",
        choices=[
            "search_papers",
            "search_academic_papers",
            "deaigc",
            "reduce_repetition",
            "draw_chart",
            "reduce_file_aigc",
            "detect_aigc",
            "generate_summary_keywords",
            "aggregate_search",
            "fetch_url",
        ],
        help="paper-agent 工具命令",
    )
    parser.add_argument("--api-key", help="个人 pa_xxx key（或 RESEARCH_CLOUD_API_KEY 环境变量）；key 即身份")
    parser.add_argument(
        "--request-id",
        help="可选追踪 ID（默认随机 UUID）；纯日志用，不再参与计费幂等",
    )
    parser.add_argument(
        "--idempotency-key",
        help="可选显式幂等键；同一逻辑请求重试时复用同一个 key 以避免重复扣分（server 端 bizID）",
    )

    # 公共参数
    parser.add_argument("--query", help="搜索关键词")
    parser.add_argument("--max-results", type=int, default=10, help="最大返回条数")
    parser.add_argument(
        "--platform",
        default="",
        help="search_papers 数据源（all/openalex/pubmed/biorxiv/medrxiv/doaj/iacr）；all=聚合全部源；空=网关默认",
    )

    parser.add_argument("--content", help="待降 AIGC 的文本（deaigc）")
    parser.add_argument("--paper-part", help="待降重段落（reduce_repetition）")
    parser.add_argument("--similar-text", help="相似/原文（reduce_repetition）")

    parser.add_argument(
        "--agent-user-input",
        help="draw_chart 输入：自由文本，可嵌 markdown 表格 / 结构化数据",
    )
    parser.add_argument(
        "--chart-type",
        default="AntV",
        choices=["AntV", "PlantUML", "Infographic"],
        help="图表类型（draw_chart），必填三选一",
    )

    # 文档级 AIGC（reduce_file_aigc / detect_aigc）
    # --file-url 与 --file-path 二选一：拿到 URL 透传；拿到本地文件让 server 上传 OSS。
    parser.add_argument("--file-url", help="文件下载 URL（reduce_file_aigc / detect_aigc）")
    parser.add_argument("--file-path", help="本地文件路径，由 SDK 读盘后上传（reduce_file_aigc / detect_aigc）")
    parser.add_argument("--file-name", help="文件名；--file-path 缺省时从路径推断")
    parser.add_argument(
        "--file-type-hint",
        default="",
        help="可选文件类型提示（detect_aigc），如 PDF / DOCX",
    )

    # 摘要 + 关键词（generate_summary_keywords）
    parser.add_argument(
        "--messages",
        help='Chat 消息 JSON 数组（generate_summary_keywords），形如 \'[{"role":"user","content":"..."}]\'',
    )
    parser.add_argument(
        "--model", default="", help="可选下游模型（generate_summary_keywords）"
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="可选 temperature（generate_summary_keywords），0 表示不传",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=0,
        help="可选 max_tokens（generate_summary_keywords），0 表示不传",
    )

    # 聚合搜索 / 抓取
    parser.add_argument("--keyword", help="聚合搜索关键词（aggregate_search）")
    parser.add_argument(
        "--limit", type=int, default=10, help="聚合搜索条数（aggregate_search）"
    )
    parser.add_argument(
        "--session-id", default="", help="可选 session_id（aggregate_search）"
    )
    parser.add_argument("--url", help="待抓取 URL（fetch_url）")

    args = parser.parse_args()

    try:
        sdk = ResearchCloudSDK(api_key=args.api_key)

        if args.command == "search_papers":
            if not args.query:
                _fail("--query is required")
            result = sdk.search_papers(
                args.query,
                platform=args.platform,
                max_results=args.max_results,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "search_academic_papers":
            if not args.query:
                _fail("--query is required")
            result = sdk.search_academic_papers(
                args.query,
                max_results=args.max_results,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "deaigc":
            if not args.content:
                _fail("--content is required")
            result = sdk.deaigc(
                args.content,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "reduce_repetition":
            if not args.paper_part or not args.similar_text:
                _fail("--paper-part and --similar-text are required")
            result = sdk.reduce_repetition(
                args.paper_part,
                args.similar_text,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "draw_chart":
            if not args.agent_user_input:
                _fail("--agent-user-input is required")
            result = sdk.draw_chart(
                args.agent_user_input,
                chart_type=args.chart_type,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "reduce_file_aigc":
            if not args.file_url and not args.file_path:
                _fail("one of --file-url / --file-path is required")
            if args.file_url and args.file_path:
                _fail("--file-url and --file-path are mutually exclusive")
            if args.file_url and not args.file_name:
                _fail("--file-name is required when using --file-url")
            result = sdk.reduce_file_aigc(
                file_url=args.file_url,
                file_name=args.file_name or "",
                file_path=args.file_path,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "detect_aigc":
            if not args.file_url and not args.file_path:
                _fail("one of --file-url / --file-path is required")
            if args.file_url and args.file_path:
                _fail("--file-url and --file-path are mutually exclusive")
            if args.file_url and not args.file_name:
                _fail("--file-name is required when using --file-url")
            result = sdk.detect_aigc(
                file_url=args.file_url,
                file_name=args.file_name or "",
                file_type_hint=args.file_type_hint,
                file_path=args.file_path,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "generate_summary_keywords":
            if not args.messages:
                _fail("--messages is required (JSON array)")
            try:
                messages = json.loads(args.messages)
            except json.JSONDecodeError as e:
                _fail(f"--messages is not valid JSON: {e}")
            if not isinstance(messages, list) or not messages:
                _fail("--messages must be a non-empty JSON array")
            result = sdk.generate_summary_keywords(
                messages,
                model=args.model,
                temperature=args.temperature,
                max_tokens=args.max_tokens,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "aggregate_search":
            if not args.keyword:
                _fail("--keyword is required")
            result = sdk.aggregate_search(
                args.keyword,
                limit=args.limit,
                session_id=args.session_id,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        elif args.command == "fetch_url":
            if not args.url:
                _fail("--url is required")
            result = sdk.fetch_url(
                args.url,
                request_id=args.request_id,
                idempotency_key=args.idempotency_key,
            )

        print(json.dumps(result, ensure_ascii=False, indent=2))

    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


def _fail(msg: str) -> None:
    print(json.dumps({"success": False, "error": msg}, ensure_ascii=False))
    sys.exit(1)


if __name__ == "__main__":
    main()
