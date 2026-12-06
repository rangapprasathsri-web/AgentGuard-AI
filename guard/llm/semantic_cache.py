from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from common.redis_client import RedisStateBackend


PartitionKey = Tuple[str, str, str, str, str]  # (tenant_id, policy_version, tool_name, environment, data_class)


def _compute_embedding(text: str, dim: int = 128) -> List[float]:
    """
    Lightweight deterministic n-gram hashing embedding (zero external deps).
    Produces an L2-normalized vector suitable for cosine similarity >= 0.94.
    """
    vec = [0.0] * dim
    normalized = re.sub(r"\s+", " ", text.lower().strip())
    tokens = re.findall(r"[a-z0-9_.-]+", normalized)
    features: List[str] = list(tokens)
    for tok in tokens:
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                features.append(tok[i : i + 3])
    for i in range(len(tokens) - 1):
        features.append(f"{tokens[i]}_{tokens[i + 1]}")

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "little")
        idx = h % dim
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [v / norm for v in vec]


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@dataclass
class CacheEntry:
    canonical_hash: str
    embedding: List[float]
    response: Dict[str, Any]
    estimated_saved_usd: float
    created_at: float = field(default_factory=time.monotonic)
    ttl_seconds: float = 3600.0


class SemanticCache:
    """
    Tenant- and policy-version-scoped semantic + exact cache.
    Partitioned strictly by (tenant_id, policy_version, tool_name, environment, data_class).
    """

    def __init__(
        self,
        similarity_threshold: float = 0.94,
        ttl_seconds: float = 3600.0,
        max_entries: int = 5000,
        disable_semantic_for_data_classes: Optional[List[str]] = None,
        disable_semantic_for_actions: Optional[List[str]] = None,
    ):
        self.similarity_threshold = similarity_threshold
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.disable_semantic_for_data_classes = {
            c.lower() for c in (disable_semantic_for_data_classes or ["financial", "restricted"])
        }
        self.disable_semantic_for_actions = {
            a.upper() for a in (disable_semantic_for_actions or ["DELETE", "TRANSFER", "CHANGE_PERMISSION"])
        }
        self._lock = threading.Lock()
        self._partitions: Dict[PartitionKey, List[CacheEntry]] = {}
        self._redis = RedisStateBackend(namespace="ag:semcache")
        self.exact_hits: int = 0
        self.semantic_hits: int = 0
        self.misses: int = 0
        self.total_saved_usd: float = 0.0

    @staticmethod
    def make_partition_key(
        tenant_id: str,
        policy_version: str,
        tool_name: str,
        environment: str,
        data_class: str,
    ) -> PartitionKey:
        return (
            str(tenant_id or "demo"),
            str(policy_version or "v0"),
            str(tool_name or ""),
            str(environment or "").lower(),
            str(data_class or "").lower(),
        )

    @staticmethod
    def _canonical_hash(intent_text: str) -> str:
        return hashlib.sha256(intent_text.encode("utf-8")).hexdigest()

    def _evict_expired(self, entries: List[CacheEntry], now: float) -> List[CacheEntry]:
        return [e for e in entries if (now - e.created_at) < e.ttl_seconds]

    def get(
        self,
        tenant_id: str,
        policy_version: str,
        tool_name: str,
        environment: str,
        data_class: str,
        action_name: str,
        intent_text: str,
        now: Optional[float] = None,
    ) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """
        Returns (cached_response_or_None, hit_type: 'exact'|'semantic'|'miss', saved_usd).
        """
        now = time.monotonic() if now is None else now
        pkey = self.make_partition_key(tenant_id, policy_version, tool_name, environment, data_class)
        c_hash = self._canonical_hash(intent_text)
        allow_semantic = (
            data_class.lower() not in self.disable_semantic_for_data_classes
            and action_name.upper() not in self.disable_semantic_for_actions
        )

        with self._lock:
            entries = self._evict_expired(self._partitions.get(pkey, []), now)
            self._partitions[pkey] = entries

            # 1. Exact canonical hash match (always allowed)
            for entry in entries:
                if entry.canonical_hash == c_hash:
                    self.exact_hits += 1
                    self.total_saved_usd += entry.estimated_saved_usd
                    return dict(entry.response), "exact", entry.estimated_saved_usd

            # 2. Semantic similarity match (disabled for critical financial/destructive actions)
            if allow_semantic and entries:
                query_emb = _compute_embedding(intent_text)
                best_sim = -1.0
                best_entry: Optional[CacheEntry] = None
                for entry in entries:
                    sim = _cosine_similarity(query_emb, entry.embedding)
                    if sim > best_sim:
                        best_sim = sim
                        best_entry = entry

                if best_entry is not None and best_sim >= self.similarity_threshold:
                    self.semantic_hits += 1
                    self.total_saved_usd += best_entry.estimated_saved_usd
                    return dict(best_entry.response), "semantic", best_entry.estimated_saved_usd

            self.misses += 1
            return None, "miss", 0.0

    def put(
        self,
        tenant_id: str,
        policy_version: str,
        tool_name: str,
        environment: str,
        data_class: str,
        intent_text: str,
        response: Dict[str, Any],
        estimated_saved_usd: float = 0.0005,
        ttl_seconds: Optional[float] = None,
        now: Optional[float] = None,
    ) -> None:
        now = time.monotonic() if now is None else now
        pkey = self.make_partition_key(tenant_id, policy_version, tool_name, environment, data_class)
        c_hash = self._canonical_hash(intent_text)
        emb = _compute_embedding(intent_text)
        entry = CacheEntry(
            canonical_hash=c_hash,
            embedding=emb,
            response=dict(response),
            estimated_saved_usd=estimated_saved_usd,
            created_at=now,
            ttl_seconds=ttl_seconds if ttl_seconds is not None else self.ttl_seconds,
        )

        with self._lock:
            entries = self._evict_expired(self._partitions.get(pkey, []), now)
            entries = [e for e in entries if e.canonical_hash != c_hash]
            entries.append(entry)
            if len(entries) > self.max_entries:
                entries = entries[-self.max_entries :]
            self._partitions[pkey] = entries

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self.exact_hits + self.semantic_hits + self.misses
            hit_rate = ((self.exact_hits + self.semantic_hits) / total) if total > 0 else 0.0
            return {
                "exact_hits": self.exact_hits,
                "semantic_hits": self.semantic_hits,
                "misses": self.misses,
                "hit_rate": round(hit_rate, 4),
                "total_saved_usd": round(self.total_saved_usd, 6),
                "partitions": len(self._partitions),
            }

