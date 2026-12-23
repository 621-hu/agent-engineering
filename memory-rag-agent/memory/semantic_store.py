from __future__ import annotations

import re
import time
from dataclasses import dataclass


@dataclass
class MemoryFact:
    fact_id: str
    scope: str          # 如 "user_pref", "project_ctx"
    subject: str        # 如 "editor", "db_pool"
    predicate: str      # 如 "favorite", "max_connections"
    value: str
    confidence: float = 0.8
    updated_at: float = 0.0
    ttl_seconds: float | None = None

    @property
    def slot_key(self) -> str:
        return f"{self.scope}:{self.subject}:{self.predicate}".lower()

    def is_expired(self, now: float) -> bool:
        if self.ttl_seconds is None:
            return False
        return (now - self.updated_at) > self.ttl_seconds


def _norm_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_\u4e00-\u9fff]+", text.lower()))


def _similarity(a: str, b: str) -> float:
    """Jaccard + 包含度兜底：中文值常出现「上限 32」→「上限 32 条连接」这类同义扩展，
    纯 Jaccard 会因长度差异低估相似度，而包含度能将其识别为同义而非冲突。"""
    ta, tb = _norm_tokens(a), _norm_tokens(b)
    if not ta or not tb:
        return 0.0
    overlap = len(ta & tb)
    jaccard = overlap / len(ta | tb)
    containment = overlap / min(len(ta), len(tb))
    return max(jaccard, containment if containment >= 0.8 else 0.0)


class SemanticMemoryStore:
    def __init__(self, dedup_threshold: float = 0.82) -> None:
        self.dedup_threshold = dedup_threshold
        self._by_slot: dict[str, MemoryFact] = {}

    def prune_expired(self, now: float | None = None) -> int:
        ts = now if now is not None else time.time()
        expired_keys = [k for k, fact in self._by_slot.items() if fact.is_expired(ts)]
        for k in expired_keys:
            del self._by_slot[k]
        return len(expired_keys)

    def upsert_facts(self, incoming: list[MemoryFact], now: float | None = None) -> dict[str, int]:
        ts = now if now is not None else time.time()
        self.prune_expired(ts)

        stats = {"inserted": 0, "updated": 0, "merged_dup": 0, "ignored_low_conf": 0}

        for fact in incoming:
            fact.updated_at = ts
            existing = self._by_slot.get(fact.slot_key)

            if existing is None:
                # 跨槽位检查是否高度重复
                dup = self._find_near_duplicate(fact.value)
                if dup is not None:
                    if fact.confidence > dup.confidence:
                        dup.value = fact.value
                        dup.confidence = fact.confidence
                        dup.updated_at = ts
                    stats["merged_dup"] += 1
                    continue
                self._by_slot[fact.slot_key] = fact
                stats["inserted"] += 1
                continue

            # 同槽位：值高度相似则合并并刷新置信度；否则视为冲突更新（高置信度优先）
            if _similarity(existing.value, fact.value) >= self.dedup_threshold:
                existing.confidence = max(existing.confidence, fact.confidence)
                existing.updated_at = ts
                if len(fact.value) > len(existing.value):
                    existing.value = fact.value
                stats["merged_dup"] += 1
            elif fact.confidence >= existing.confidence - 0.15:
                existing.value = fact.value
                existing.confidence = fact.confidence
                existing.updated_at = ts
                stats["updated"] += 1
            else:
                stats["ignored_low_conf"] += 1

        return stats

    def _find_near_duplicate(self, value: str) -> MemoryFact | None:
        for fact in self._by_slot.values():
            if _similarity(fact.value, value) >= self.dedup_threshold:
                return fact
        return None

    def list_active(self, scope: str | None = None, now: float | None = None) -> list[MemoryFact]:
        ts = now if now is not None else time.time()
        self.prune_expired(ts)
        facts = list(self._by_slot.values())
        if scope:
            facts = [f for f in facts if f.scope == scope]
        return sorted(facts, key=lambda f: (f.confidence, f.updated_at), reverse=True)
