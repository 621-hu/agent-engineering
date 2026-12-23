"""混合检索、记忆治理与引用护栏的回归测试。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.citation_guard import verify_and_guard_answer
from memory.semantic_store import MemoryFact, SemanticMemoryStore
from retrieval.hybrid_rrf import DocumentChunk, HybridRRFIndex


def test_bm25_and_rrf_empty_edges():
    empty = HybridRRFIndex([])
    assert empty.bm25_search("连接池") == []
    assert empty.fuse_rrf(["a"], ["b"]) == []
    idx = HybridRRFIndex([DocumentChunk("d1", "连接池上限 32")])
    assert idx.bm25_search("") == []


def test_rrf_keeps_first_rank_on_duplicate_id():
    idx = HybridRRFIndex([DocumentChunk("d1", "连接池上限 32")])
    fused = idx.fuse_rrf(["d1", "d1"], ["d1"])
    assert fused[0].dense_rank == 1 and fused[0].bm25_rank == 1


def test_rrf_prioritizes_doc_ranked_high_by_both():
    chunks = [
        DocumentChunk("both", "数据库连接池超时阈值 5000ms"),
        DocumentChunk("dense_only", "灰度发布 504 错误率"),
        DocumentChunk("bm25_only", "灰度发布 504 错误率与连接池超时阈值"),
    ]
    idx = HybridRRFIndex(chunks)
    fused = idx.fuse_rrf(["both", "dense_only"], ["both", "bm25_only"], top_k=3)
    assert fused[0].chunk.doc_id == "both"


def test_memory_ttl_and_conflict_arbitration():
    store = SemanticMemoryStore()
    store.upsert_facts(
        [MemoryFact("f1", "project_ctx", "db_pool", "max_conn", "上限 32", confidence=0.9, ttl_seconds=10)],
        now=100,
    )
    assert len(store.list_active(now=105)) == 1
    assert store.prune_expired(now=111) == 1

    stats = store.upsert_facts([
        MemoryFact("f2", "project_ctx", "db_pool", "max_conn", "上限 32", confidence=0.8),
        MemoryFact("f2b", "project_ctx", "db_pool", "max_conn", "上限 32 条连接", confidence=0.82),
        MemoryFact("f3", "project_ctx", "db_pool", "max_conn", "扩容到 200", confidence=0.95),
    ], now=200)
    assert stats["inserted"] == 1 and stats["merged_dup"] == 1 and stats["updated"] == 1
    assert store.list_active()[0].value == "扩容到 200"

    stats2 = store.upsert_facts([
        MemoryFact("f4", "project_ctx", "db_pool", "max_conn", "扩容到 500", confidence=0.5),
    ], now=201)
    assert stats2["ignored_low_conf"] == 1


def test_citation_guard_rejects_hallucination_and_refuses():
    ev = {"doc_pool": "数据库连接池上限为 32，超时阈值 5000ms，建议开启熔断降级。"}
    r1 = verify_and_guard_answer("连接池上限为 32 [doc_pool]。", ev)
    assert r1.passed and r1.guarded_answer.startswith("连接池上限为 32")

    r2 = verify_and_guard_answer("连接池上限为 32 [doc_pool]。Redis 已扩容 [doc_fake]。", ev)
    assert not r2.passed and "doc_fake" in r2.invalid_ids and "Redis" not in r2.guarded_answer

    r3 = verify_and_guard_answer("Kubernetes 已跨区容灾 [doc_pool]。", ev)
    assert not r3.passed and r3.guarded_answer.startswith("检索到的证据不足以支撑")
