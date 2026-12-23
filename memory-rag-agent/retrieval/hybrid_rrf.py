from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DocumentChunk:
    doc_id: str
    text: str
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class ScoredChunk:
    chunk: DocumentChunk
    rrf_score: float
    dense_rank: int | None = None
    bm25_rank: int | None = None


def _tokenize(text: str) -> list[str]:
    # 兼顾中英文：英文按词切分，中文按单字/双字滑窗做轻量词法匹配
    text = text.lower()
    en_tokens = re.findall(r"[a-z0-9_]+", text)
    zh_chars = re.findall(r"[\u4e00-\u9fff]", text)
    zh_bigrams = [zh_chars[i] + zh_chars[i + 1] for i in range(len(zh_chars) - 1)]
    return en_tokens + zh_chars + zh_bigrams


class HybridRRFIndex:
    """轻量混合检索索引：BM25 + 外部向量召回结果 -> RRF 融合。"""

    def __init__(self, chunks: list[DocumentChunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = {c.doc_id: c for c in chunks}
        self.k1 = k1
        self.b = b
        self._doc_tokens: dict[str, Counter[str]] = {}
        self._doc_lens: dict[str, int] = {}
        self._df: Counter[str] = Counter()

        for c in chunks:
            tokens = Counter(_tokenize(c.text))
            self._doc_tokens[c.doc_id] = tokens
            self._doc_lens[c.doc_id] = sum(tokens.values())
            for term in tokens:
                self._df[term] += 1

        self._avgdl = (sum(self._doc_lens.values()) / len(chunks)) if chunks else 1.0
        self._n_docs = len(chunks)

    def bm25_search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        q_terms = set(_tokenize(query))
        scores: list[tuple[str, float]] = []

        for doc_id, tf in self._doc_tokens.items():
            dl = self._doc_lens[doc_id]
            score = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                df = self._df[term]
                idf = math.log(1.0 + (self._n_docs - df + 0.5) / (df + 0.5))
                denom = f + self.k1 * (1.0 - self.b + self.b * (dl / max(self._avgdl, 1e-6)))
                score += idf * (f * (self.k1 + 1.0)) / denom
            if score > 0:
                scores.append((doc_id, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def fuse_rrf(
        self,
        dense_ranked_ids: list[str],
        bm25_ranked_ids: list[str],
        rrf_k: int = 60,
        dense_weight: float = 0.6,
        bm25_weight: float = 0.4,
        top_k: int = 5,
    ) -> list[ScoredChunk]:
        scores: dict[str, float] = {}
        # 重复 doc_id 时保留首次（最高）排名，避免后来者覆盖导致名次虚低
        dense_ranks: dict[str, int] = {}
        bm25_ranks: dict[str, int] = {}
        for idx, doc_id in enumerate(dense_ranked_ids):
            dense_ranks.setdefault(doc_id, idx + 1)
        for idx, doc_id in enumerate(bm25_ranked_ids):
            bm25_ranks.setdefault(doc_id, idx + 1)

        for doc_id, rank in dense_ranks.items():
            if doc_id in self.chunks:
                scores[doc_id] = scores.get(doc_id, 0.0) + dense_weight / (rrf_k + rank)

        for doc_id, rank in bm25_ranks.items():
            if doc_id in self.chunks:
                scores[doc_id] = scores.get(doc_id, 0.0) + bm25_weight / (rrf_k + rank)

        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        return [
            ScoredChunk(
                chunk=self.chunks[doc_id],
                rrf_score=round(score, 6),
                dense_rank=dense_ranks.get(doc_id),
                bm25_rank=bm25_ranks.get(doc_id),
            )
            for doc_id, score in ranked
        ]
