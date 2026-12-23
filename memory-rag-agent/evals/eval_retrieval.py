from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from retrieval.hybrid_rrf import DocumentChunk, HybridRRFIndex


@dataclass
class EvalCase:
    qid: str
    query: str
    relevant_doc_ids: set[str]


class SimpleDenseIndex:
    """无外部依赖的稳定哈希向量索引（可替换为真实 Embedding API）。

    使用 hashlib 而非内置 hash()，避免 PYTHONHASHSEED 随机化导致评测不可复现。
    """

    def __init__(self, chunks: list[DocumentChunk], dim: int = 256) -> None:
        self.dim = dim
        self.vectors: dict[str, list[float]] = {
            c.doc_id: self._embed(c.text) for c in chunks
        }

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,2}", text.lower())
        if not tokens:
            return vec
        for tok in tokens:
            idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
            vec[idx] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        q_vec = self._embed(query)
        scores: list[tuple[str, float]] = []
        for doc_id, d_vec in self.vectors.items():
            sim = sum(a * b for a, b in zip(q_vec, d_vec))
            scores.append((doc_id, sim))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


def recall_at_k(ranked_ids: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = len(set(ranked_ids[:k]) & relevant)
    return hits / len(relevant)


def mrr_at_k(ranked_ids: list[str], relevant: set[str], k: int) -> float:
    for idx, doc_id in enumerate(ranked_ids[:k], start=1):
        if doc_id in relevant:
            return 1.0 / idx
    return 0.0


def load_corpus() -> list[DocumentChunk]:
    return [
        DocumentChunk("doc_pool", "数据库连接池上限为 32，超时阈值 5000ms，建议开启熔断降级。"),
        DocumentChunk("doc_auth", "JWT 访问令牌有效期为 15 分钟，刷新令牌为 7 天。"),
        DocumentChunk("doc_deploy", "灰度发布先切 5% 流量，观察 504 错误率与 P99 延迟。"),
        DocumentChunk("doc_cache", "Redis 缓存通过随机 TTL 防雪崩，互斥锁防击穿，布隆过滤器防穿透。"),
        DocumentChunk("doc_logging", "统一日志采集使用 trace_id 串联网关、订单与支付服务。"),
    ]


def load_cases(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        cases.append(
            EvalCase(
                qid=row["id"],
                query=row["query"],
                relevant_doc_ids=set(row["relevant_doc_ids"]),
            )
        )
    return cases


def run_eval(dataset_path: Path, k: int = 3, rrf_k: int = 60) -> None:
    chunks = load_corpus()
    cases = load_cases(dataset_path)

    bm25_idx = HybridRRFIndex(chunks)
    dense_idx = SimpleDenseIndex(chunks)

    methods = {
        "Pure BM25": {"recalls": [], "mrrs": []},
        "Dense": {"recalls": [], "mrrs": []},
        "Hybrid RRF": {"recalls": [], "mrrs": []},
    }

    print(f"Running Recall@{k} on {len(cases)} queries (rrf_k={rrf_k})...\n")

    for case in cases:
        bm25_ranked = [doc_id for doc_id, _ in bm25_idx.bm25_search(case.query, top_k=10)]
        dense_ranked = [doc_id for doc_id, _ in dense_idx.search(case.query, top_k=10)]
        fused_ranked = [
            item.chunk.doc_id
            for item in bm25_idx.fuse_rrf(
                dense_ranked_ids=dense_ranked,
                bm25_ranked_ids=bm25_ranked,
                rrf_k=rrf_k,
                dense_weight=0.6,
                bm25_weight=0.4,
                top_k=10,
            )
        ]

        per_case = {
            "Pure BM25": bm25_ranked,
            "Dense": dense_ranked,
            "Hybrid RRF": fused_ranked,
        }

        row_summary = []
        for name, ranked in per_case.items():
            r = recall_at_k(ranked, case.relevant_doc_ids, k)
            m = mrr_at_k(ranked, case.relevant_doc_ids, k)
            methods[name]["recalls"].append(r)
            methods[name]["mrrs"].append(m)
            row_summary.append(f"{name}={ranked[:k]} (R@{k}={r:.2f})")

        print(f"[{case.qid}] {case.query}")
        print("  " + " | ".join(row_summary))

    print("\n| Method | Recall@K | MRR@K |")
    print("| :--- | :---: | :---: |")
    for name, metrics in methods.items():
        n = max(len(metrics["recalls"]), 1)
        avg_r = sum(metrics["recalls"]) / n
        avg_m = sum(metrics["mrrs"]) / n
        print(f"| {name} | {avg_r:.3f} | {avg_m:.3f} |")


if __name__ == "__main__":
    run_eval(Path(__file__).with_name("retrieval_dataset.jsonl"), k=3, rrf_k=60)
