#!/usr/bin/env python3
"""
研究流程 - 带缓存机制

演示如何在研究流程中使用缓存机制。
"""

import hashlib
import json
from pathlib import Path
from datetime import datetime, timedelta


def get_cache_key(topic: str, search_queries: list) -> str:
    """生成缓存键"""
    content = f"{topic}:{':'.join(search_queries)}"
    return hashlib.md5(content.encode()).hexdigest()


def load_from_cache(cache_key: str, cache_type: str = "search") -> dict:
    """
    从缓存加载
    
    参数：
        cache_key: 缓存键
        cache_type: search(7 天) / notes(30 天) / mvp(365 天)
    
    返回：
        dict or None
    """
    cache_dir = Path.home() / ".research-assistant" / "cache" / "research"
    cache_dir.mkdir(parents=True, exist_ok=True)  # ✅ 自动创建目录
    cache_file = cache_dir / f"{cache_type}_{cache_key}.json"
    
    if not cache_file.exists():
        return None
    
    # 检查缓存是否过期
    mtime = datetime.fromtimestamp(cache_file.stat().st_mtime)
    max_age = {
        "search": timedelta(days=7),
        "notes": timedelta(days=30),
        "mvp": timedelta(days=365)
    }.get(cache_type, timedelta(days=7))
    
    if datetime.now() - mtime > max_age:
        print(f"⚠️ 缓存已过期（{max_age.days}天）")
        return None
    
    with open(cache_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_to_cache(cache_key: str, data: dict, cache_type: str = "search"):
    """
    保存到缓存
    
    参数：
        cache_key: 缓存键
        data: 缓存数据
        cache_type: search / notes / mvp
    """
    cache_dir = Path.home() / ".research-assistant" / "cache" / "research"
    cache_dir.mkdir(parents=True, exist_ok=True)
    
    cache_file = cache_dir / f"{cache_type}_{cache_key}.json"
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    print(f"✅ 缓存已保存：{cache_file}")


def research_topic_with_cache(topic: str) -> dict:
    """
    研究主题 - 带缓存
    
    参数：
        topic: 研究主题
    
    返回：
        dict: {from_cache: bool, notes: str, mvp_result: dict}
    """
    
    # 生成缓存键
    search_queries = [
        f"{topic} python implementation",
        f"{topic} tutorial",
        f"site:scipy.org {topic}"
    ]
    cache_key = get_cache_key(topic, search_queries)
    
    # 1. 检查缓存
    print(f"研究主题：{topic}")
    print("检查缓存...")
    
    cached_notes = load_from_cache(cache_key, "notes")
    cached_mvp = load_from_cache(cache_key, "mvp")
    
    if cached_notes and cached_mvp:
        print("✅ 缓存命中")
        return {
            "from_cache": True,
            "notes": cached_notes,
            "mvp_result": cached_mvp,
            "cache_time": datetime.fromtimestamp(
                (Path.home() / ".research-assistant" / "cache" / "research" / f"notes_{cache_key}.json").stat().st_mtime
            ).isoformat()
        }
    
    print("❌ 缓存未命中，执行研究流程...")
    
    # 2. 执行研究流程（模拟）
    print("  1. 搜索调研...")
    print("  2. 整理调研笔记...")
    print("  3. MVP 验证...")
    
    # 模拟研究结果
    research_result = {
        "topic": topic,
        "notes": f"# 调研笔记：{topic}\n\n## 核心概念\n...\n",
        "mvp_result": {
            "passed": True,
            "metric_name": "R²",
            "metric_value": 0.85,
            "threshold": 0.5
        },
        "research_time": datetime.now().isoformat()
    }
    
    # 3. 保存缓存
    save_to_cache(cache_key, research_result["notes"], "notes")
    save_to_cache(cache_key, research_result["mvp_result"], "mvp")
    
    return {
        "from_cache": False,
        "notes": research_result["notes"],
        "mvp_result": research_result["mvp_result"]
    }


def test_cache_mechanism():
    """测试缓存机制"""
    print("=" * 60)
    print("测试：研究缓存机制")
    print("=" * 60)
    print()
    
    topic = "Hierarchical Linear Modeling"
    
    # 第一次研究（缓存未命中）
    print("【第一次研究】")
    result1 = research_topic_with_cache(topic)
    assert result1["from_cache"] == False, "第一次应该是缓存未命中"
    print()
    
    # 第二次研究（缓存命中）
    print("【第二次研究】")
    result2 = research_topic_with_cache(topic)
    assert result2["from_cache"] == True, "第二次应该是缓存命中"
    assert result2["notes"] == result1["notes"], "缓存内容应该一致"
    print()
    
    print("=" * 60)
    print("✅ 缓存机制测试通过")
    print("=" * 60)
    print()
    print(f"第一次：缓存未命中，执行研究流程")
    print(f"第二次：缓存命中，直接使用缓存结果")
    print(f"缓存时间：{result2.get('cache_time', 'N/A')}")


if __name__ == "__main__":
    test_cache_mechanism()
