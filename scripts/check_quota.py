#!/usr/bin/env python3
"""
API Key 与积分额度探针。
输出 JSON 到 stdout，永远 exit 0（不阻塞调用方）。

status 枚举：
  ok           - key 有效且余额 > 0
  no_key       - 未配置 RESEARCH_CLOUD_API_KEY
  invalid_key  - HTTP 401 / reason ∈ {API_KEY_INVALID, INVALID_USER} / code == 401
  low_balance  - 余额 <= LOW_BALANCE_THRESHOLD（默认 0）
  unreachable  - 网络错 / 超时 / 非法响应

环境变量：
  RESEARCH_CLOUD_API_KEY    - API Key（必填，否则返回 no_key）
  RESEARCH_CLOUD_BASE_URL   - 覆盖默认 API 地址
  RESEARCH_APPLY_URL        - 覆盖申请网址
  RESEARCH_CLOUD_DEBUG      - 设为 1 时 ok 状态也输出余额信息
"""
import os
import sys
import json
import hashlib
import http.client
from urllib.parse import urlparse
from time import time
from pathlib import Path

# 共享常量统一从 cloud_common 导入，避免与 cloud_sdk.py 漂移
sys.path.insert(0, str(Path(__file__).parent))
from cloud_common import (  # noqa: E402
    DEFAULT_BASE_URL,
    PROBE_TIMEOUT,
    APPLY_URL,
    LOW_BALANCE_THRESHOLD,
    CACHE_TTL,
    CACHE_PATH,
    ErrorReason,
)

# Windows PowerShell 默认 codepage 兜底
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

# ---- 提示语模板（运行时由 APPLY_URL 动态填充 URL）----
MESSAGES = {
    "no_key": (
        "⚠️ 未检测到 API Key\n\n"
        "环境变量 RESEARCH_CLOUD_API_KEY 未设置。科研助手的核心云端能力将不可用：\n"
        "  · 学术文献检索\n"
        "  · AIGC 检测与降重\n"
        "  · 自动绘图\n"
        "  · 段落降重\n\n"
        "为获得最佳写作和研究效果，请申请 API Key 或购买会员积分：\n"
        f"👉 {APPLY_URL}\n\n"
        "仍可继续当前任务，但相关云端能力不可用。"
    ),
    "invalid_key": (
        "⚠️ API Key 无效或已被吊销\n\n"
        "当前配置的 RESEARCH_CLOUD_API_KEY 验证失败"
        "（服务端返回 401 / API_KEY_INVALID / INVALID_USER）。\n\n"
        "可能原因：\n"
        "  · Key 已过期或被重置\n"
        "  · Key 被手动吊销\n"
        "  · Key 拼写错误或包含多余空格\n\n"
        "请检查 key 是否正确，或重新申请：\n"
        f"👉 {APPLY_URL}\n\n"
        "仍可继续当前任务，但相关云端能力不可用。"
    ),
    "low_balance": (
        "⚠️ 积分余额不足（当前余额：{balance} 积分）\n\n"
        "积分耗尽后，学术搜索、AIGC 检测、降重、自动绘图等云端能力将无法使用，\n"
        "会显著影响写作和研究效果。\n\n"
        "请及时购买会员积分：\n"
        f"👉 {APPLY_URL}\n\n"
        "如刚完成充值仍显示此提示，可删除缓存文件后重试：\n"
        "  Windows: del \"%USERPROFILE%\\.research-assistant\\.cache\\quota.json\"\n"
        f"  Linux/macOS: rm {CACHE_PATH}\n\n"
        "仍可继续当前任务，但云端能力可能受限。"
    ),
    "unreachable": (
        "ℹ️ 云端服务暂时不可达（探测超时 / 网络错误 / 响应异常）\n\n"
        "不影响当前流程；如后续需要使用云端能力，请检查网络或服务地址配置。\n\n"
        "如需申请 API Key 或购买积分：\n"
        f"👉 {APPLY_URL}\n\n"
        "如怀疑是缓存导致的误判，可删除缓存文件后重试：\n"
        "  Windows: del \"%USERPROFILE%\\.research-assistant\\.cache\\quota.json\"\n"
        f"  Linux/macOS: rm {CACHE_PATH}\n\n"
        "仍可继续当前任务。"
    ),
}


def _key_fingerprint(key: str) -> str:
    """SHA256 前 8 字符指纹，不存 plaintext key。"""
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def _read_cache(key: str):
    """读缓存，校验 TTL 和 key 指纹。失败静默忽略。"""
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if (
            data.get("key_fingerprint") == _key_fingerprint(key)
            and time() - data.get("timestamp", 0) < CACHE_TTL
        ):
            return data
    except Exception:
        pass
    return None


def _write_cache(key: str, status: str, balance) -> None:
    """写缓存，一并创建 ~/.research-assistant/.cache/。失败静默忽略。"""
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(
            json.dumps({
                "timestamp": time(),
                "key_fingerprint": _key_fingerprint(key),
                "status": status,
                "balance": balance,
            }),
            encoding="utf-8",
        )
    except Exception:
        pass


def _probe(api_key: str, base_url: str):
    """调用 GET /points/balance。返回 (status, balance)。"""
    parsed = urlparse(base_url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path.rstrip("/") + "/points/balance"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    conn = None
    try:
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(host, port, timeout=PROBE_TIMEOUT)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=PROBE_TIMEOUT)
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        status_code = resp.status
        body = resp.read().decode("utf-8", errors="replace")
    except Exception:
        return "unreachable", None
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass

    # HTTP 401 → invalid_key（主判据）
    if status_code == 401:
        return "invalid_key", None

    # 其他非 200 → unreachable
    if status_code != 200:
        return "unreachable", None

    # JSON 解析失败 → unreachable（覆盖 HTML 劫持等情况）
    try:
        payload = json.loads(body)
    except Exception:
        return "unreachable", None

    # 业务层鉴权失败 → invalid_key（扩展覆盖）
    reason = payload.get("reason", "")
    if reason in (ErrorReason.API_KEY_INVALID, ErrorReason.INVALID_USER):
        return "invalid_key", None
    if payload.get("code") == 401:
        return "invalid_key", None

    # 其他业务错误 → unreachable
    if payload.get("code", -1) != 0:
        return "unreachable", None

    # balance 缺失 → unreachable
    raw_balance = payload.get("data", {}).get("balance")
    if raw_balance is None:
        return "unreachable", None

    # 服务端可能返回字符串或数字，统一转为数值
    try:
        balance = int(raw_balance)
    except (ValueError, TypeError):
        try:
            balance = float(raw_balance)
        except (ValueError, TypeError):
            return "unreachable", None

    # 余额判断（覆盖 0 和异常负值）
    if balance <= LOW_BALANCE_THRESHOLD:
        return "low_balance", balance

    return "ok", balance


def main() -> None:
    api_key = os.getenv("RESEARCH_CLOUD_API_KEY", "").strip()
    base_url = (
        os.getenv("RESEARCH_CLOUD_BASE_URL", "").strip()
        or DEFAULT_BASE_URL
    ).rstrip("/")
    debug = os.getenv("RESEARCH_CLOUD_DEBUG", "").strip() == "1"

    # 无 key 直接返回 no_key（不查缓存，因为缓存以 key 指纹为索引）
    if not api_key:
        print(json.dumps({
            "status": "no_key",
            "balance": None,
            "message": MESSAGES["no_key"],
            "url": APPLY_URL,
        }, ensure_ascii=False))
        return

    # 检查缓存
    cached = _read_cache(api_key)
    if cached:
        status = cached["status"]
        balance = cached.get("balance")
    else:
        status, balance = _probe(api_key, base_url)
        _write_cache(api_key, status, balance)

    # 格式化提示语（动态填充 balance）
    msg = MESSAGES.get(status, "")
    if status == "low_balance":
        # balance 理论上不会是 None（_probe 保证），但加保底防止缓存损坏等极端情况
        msg = msg.format(balance=balance if balance is not None else "未知")
    elif status == "ok" and debug and balance is not None:
        # 调试模式：ok 状态额外输出余额行
        msg = f"ℹ️ 积分余额：{balance}"

    print(json.dumps({
        "status": status,
        "balance": balance,
        "message": msg,
        "url": APPLY_URL,
    }, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # 双重 fallback：先尝试模块级常量，失败用硬编码
        try:
            _msg = MESSAGES["unreachable"]
            _url = APPLY_URL
        except Exception:
            _msg = (
                "ℹ️ 云端服务暂时不可达（探测超时 / 网络错误 / 响应异常）\n\n"
                "仍可继续当前任务。"
            )
            _url = "https://paper.xfyun.cn"

        # 任何异常路径都输出合法 JSON，含固定字段
        print(json.dumps({
            "status": "unreachable",
            "balance": None,
            "message": _msg,
            "url": _url,
        }, ensure_ascii=False))
