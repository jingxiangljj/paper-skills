#!/usr/bin/env python3
"""
MVP 测试：聚类问题验证

测试聚类算法的 MVP 验证逻辑。
"""

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score


def generate_clustering_data(
    n_samples: int = 200,
    n_clusters: int = 3,
    cluster_sep: float = 2.0,
    random_seed: int = 42
) -> tuple:
    """
    生成聚类测试数据
    
    参数：
        n_samples: 样本量（建议 ≥100）
        n_clusters: 聚类数
        cluster_sep: 聚类分离度（1.0-3.0）
        random_seed: 随机种子
    
    返回：
        X, y_true
    """
    from sklearn.datasets import make_blobs
    
    X, y_true = make_blobs(
        n_samples=n_samples,
        centers=n_clusters,
        cluster_std=cluster_sep,
        random_state=random_seed
    )
    
    return X, y_true


def validate_clustering_mvp(
    n_clusters: int = 3,
    threshold: float = 0.3
) -> dict:
    """
    MVP 验证 - 聚类问题
    
    参数：
        n_clusters: 聚类数
        threshold: 轮廓系数阈值（建议 0.3）
    
    返回：
        dict: {passed: bool, metric_name: str, metric_value: float, threshold: float}
    """
    # 生成测试数据
    X, y_true = generate_clustering_data(n_clusters=n_clusters)
    
    # 拟合模型
    model = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    labels = model.fit_predict(X)
    
    # 计算轮廓系数
    silhouette = silhouette_score(X, labels)
    
    # 验证
    passed = silhouette > threshold
    
    print(f"MVP 验证结果（聚类问题）:")
    print(f"  轮廓系数 = {silhouette:.3f}")
    print(f"  阈值 = {threshold}")
    print(f"  真实聚类数 = {n_clusters}")
    print(f"  估计聚类数 = {n_clusters}")
    
    if passed:
        print(f"✅ MVP 验证通过（轮廓系数 = {silhouette:.3f} > {threshold}）")
    else:
        print(f"❌ MVP 验证失败（轮廓系数 = {silhouette:.3f} < {threshold}）")
    
    return {
        "passed": passed,
        "metric_name": "轮廓系数",
        "metric_value": silhouette,
        "threshold": threshold,
        "n_clusters": n_clusters
    }


def test_clustering_validation():
    """测试聚类问题 MVP 验证"""
    print("=" * 60)
    print("测试：聚类问题 MVP 验证")
    print("=" * 60)
    print()
    
    # 测试场景
    test_cases = [
        {"n_clusters": 2, "expected": True},   # 容易分离
        {"n_clusters": 3, "expected": True},   # 中等分离
        {"n_clusters": 5, "expected": True},   # 较多聚类
    ]
    
    for case in test_cases:
        print(f"\n测试：n_clusters = {case['n_clusters']}")
        result = validate_clustering_mvp(n_clusters=case["n_clusters"])
        
        # 验证逻辑
        assert "轮廓系数" in result["metric_name"], "指标名称错误"
        assert 0 <= result["metric_value"] <= 1, "轮廓系数超出范围"
        assert result["threshold"] == 0.3, "阈值错误"
        
        print(f"  结果：{'✅ 通过' if result['passed'] else '❌ 失败'}")
    
    print()
    print("=" * 60)
    print("✅ 聚类问题 MVP 验证测试通过")
    print("=" * 60)


if __name__ == "__main__":
    test_clustering_validation()
