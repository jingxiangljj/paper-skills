"""cloud_sdk.py 和 check_quota.py 的共享常量。

集中管理两个调用方共用的配置：API 地址、超时、错误 reason 名称、
申请网址、缓存配置等，避免漂移。

环境变量优先级：
- RESEARCH_CLOUD_BASE_URL    覆盖 DEFAULT_BASE_URL
- RESEARCH_APPLY_URL          覆盖 APPLY_URL
- RESEARCH_CLOUD_DEBUG=1      check_quota.py 在 ok 状态额外输出余额
"""
import os
from pathlib import Path


# ---- API 地址 ----
# 默认指向生产环境（paper.xfyun.cn）
# 自部署或调试 dev 环境时通过 RESEARCH_CLOUD_BASE_URL 环境变量覆盖
# /paper_agent_v2 前缀：paper-agent 微服务对外路由统一前缀，与 server proto
# (api/**/*.proto 的 google.api.http) 对齐；2026-05-22 起包含 paper tools。
DEFAULT_BASE_URL = "http://paper.xfyun.cn/paper_agent_v2/api/v1"

# ---- 超时配置 ----
PROBE_TIMEOUT = 3    # check_quota 用（秒）
SDK_TIMEOUT = 180    # cloud_sdk 用（秒，对齐 server 3min 上限）

# ---- 申请网址（支持环境变量覆盖，无需重新发版即可改 URL）----
APPLY_URL = os.getenv("RESEARCH_APPLY_URL", "https://paper.xfyun.cn")

# ---- 探针（check_quota.py）专用 ----
LOW_BALANCE_THRESHOLD = 0
CACHE_TTL = 300  # 秒（5 分钟）
CACHE_PATH = Path.home() / ".research-assistant" / ".cache" / "quota.json"


class ErrorReason:
    """Kratos 响应 reason 枚举（与 server proto 对齐）。

    单一真相源。`cloud_sdk.py` 中保留的 `PaperAgentError` 类通过
    引用本枚举的属性保持向后兼容，调用方代码无需改动。
    """
    POINTS_ACCOUNT_NOT_FOUND   = "POINTS_ACCOUNT_NOT_FOUND"     # 账户不存在
    POINTS_ACCOUNT_FROZEN      = "POINTS_ACCOUNT_FROZEN"        # 账户冻结，不要重试
    INSUFFICIENT_POINTS        = "INSUFFICIENT_POINTS"          # 积分不足，引导充值
    POINTS_CONSUME_LOCK_FAILED = "POINTS_CONSUME_LOCK_FAILED"   # 系统繁忙，同 idempotency_key 可重试
    POINTS_DUPLICATE_REQUEST   = "POINTS_DUPLICATE_REQUEST"     # 同 idempotency_key 上次已成功扣分；不要再次重试这个 key
    PAPER_CAPABILITY_FAILED    = "PAPER_CAPABILITY_FAILED"      # 下游能力失败，同 idempotency_key 可重试
    PAPER_INVALID_PARAMS       = "PAPER_INVALID_PARAMS"         # 参数非法，不要重试
    API_KEY_INVALID            = "API_KEY_INVALID"              # key 无效或被吊销
    INVALID_USER               = "INVALID_USER"                 # 鉴权失败
