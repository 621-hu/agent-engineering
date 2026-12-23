from agent.citation_guard import verify_and_guard_answer
from memory.semantic_store import MemoryFact, SemanticMemoryStore
from retrieval.hybrid_rrf import DocumentChunk, HybridRRFIndex

chunks = [
    DocumentChunk("doc_pool", "数据库连接池上限为 32，超时阈值 5000ms，建议开启熔断降级。"),
    DocumentChunk("doc_auth", "JWT 访问令牌有效期为 15 分钟，刷新令牌为 7 天。"),
    DocumentChunk("doc_deploy", "灰度发布先切 5% 流量，观察 504 错误率与 P99 延迟。"),
]

index = HybridRRFIndex(chunks)
query = "连接池超时怎么处理"
bm25_ids = [doc_id for doc_id, _ in index.bm25_search(query, top_k=3)]
# 模拟外部向量召回顺序
dense_ids = ["doc_deploy", "doc_pool", "doc_auth"]
fused = index.fuse_rrf(dense_ids, bm25_ids, top_k=2)
print("RRF Top2:", [(r.chunk.doc_id, r.rrf_score, r.dense_rank, r.bm25_rank) for r in fused])

mem = SemanticMemoryStore()
stats = mem.upsert_facts([
    MemoryFact("m1", "project_ctx", "db_pool", "max_conn", "上限 32", confidence=0.8),
    MemoryFact("m2", "project_ctx", "db_pool", "max_conn", "上限 32 条连接", confidence=0.9),
    MemoryFact("m3", "project_ctx", "db_pool", "max_conn", "扩容到 200", confidence=0.95),
])
print("Memory stats:", stats, mem.list_active())

evidence_map = {c.doc_id: c.text for c in chunks}
draft = "数据库连接池上限为 32，超时阈值 5000ms [doc_pool]。同时 Redis 集群已自动扩容 [doc_fake]。"
report = verify_and_guard_answer(draft, evidence_map)
print("Citation passed:", report.passed, "Invalid:", report.invalid_ids)
print("Guarded:\n", report.guarded_answer)
