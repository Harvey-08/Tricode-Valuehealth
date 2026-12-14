"""Hybrid policy rule retriever using BM25 + semantic embeddings + Reciprocal Rank Fusion."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

import numpy as np
from rank_bm25 import BM25Okapi

from src.schemas import PolicyRule

logger = logging.getLogger(__name__)

_SECTION_RE = re.compile(r"^##\s+\d+\.\s+(.+)$")
_RULE_RE = re.compile(r"^-\s+\*\*Rule\s+([0-9]+\.[0-9]+)\*\*:\s*(.+)$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenizer for BM25."""
    return _TOKEN_RE.findall(text.lower())


def parse_policy_markdown(policy_path: str | Path) -> list[PolicyRule]:
    """Parse numbered policy rules from a markdown file."""
    path = Path(policy_path)
    if not path.exists():
        raise FileNotFoundError(f"Policy file not found: {path}")

    rules: list[PolicyRule] = []
    current_section = "General"

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("<!--"):
            continue
        sec_match = _SECTION_RE.match(line)
        if sec_match:
            current_section = sec_match.group(1).strip()
            continue
        rule_match = _RULE_RE.match(line)
        if rule_match:
            rule_id, rule_text = rule_match.group(1), rule_match.group(2).strip()
            if "(Placeholder)" in rule_text:
                continue
            rules.append(PolicyRule(rule_id=rule_id, category=current_section, text=rule_text))

    return rules


def reciprocal_rank_fusion(ranked_lists: list[list[str]], k: int = 60) -> list[str]:
    """Fuse multiple ranked ID lists using Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = {}
    for ranking in ranked_lists:
        for rank_idx, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank_idx)
    return [item_id for item_id, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)]


class HybridPolicyRetriever:
    """Retrieves numbered policy rules using BM25 + optional dense embeddings fused with RRF."""

    def __init__(
        self,
        policy_path: str | Path = "data/policy.md",
        embedding_model_name: str = "all-MiniLM-L6-v2",
        enable_semantic: bool = True,
    ) -> None:
        self.rules = parse_policy_markdown(policy_path)
        self._rule_map = {r.rule_id: r for r in self.rules}
        self._corpus_tokens = [_tokenize(f"{r.category} {r.text}") for r in self.rules]
        self._bm25 = BM25Okapi(self._corpus_tokens) if self.rules else None

        self._embedder = None
        self._rule_embeddings: Optional[np.ndarray] = None
        if enable_semantic and self.rules:
            try:
                from sentence_transformers import SentenceTransformer

                self._embedder = SentenceTransformer(embedding_model_name)
                texts = [f"{r.category}: {r.text}" for r in self.rules]
                self._rule_embeddings = self._embedder.encode(texts, normalize_embeddings=True)
            except Exception as exc:
                logger.warning("Semantic embedder unavailable (%s); using BM25-only retrieval.", exc)
                self._embedder = None
                self._rule_embeddings = None

    def retrieve(self, query: str, top_k: int = 4) -> list[PolicyRule]:
        """Return top_k PolicyRule objects ranked by BM25 + Semantic RRF."""
        if not self.rules or self._bm25 is None:
            return []

        q_tokens = _tokenize(query)
        bm25_scores = self._bm25.get_scores(q_tokens)
        bm25_order = [
            self.rules[i].rule_id
            for i in np.argsort(bm25_scores)[::-1]
        ]

        ranked_lists = [bm25_order]

        if self._embedder is not None and self._rule_embeddings is not None:
            q_vec = self._embedder.encode([query], normalize_embeddings=True)[0]
            cos_scores = np.dot(self._rule_embeddings, q_vec)
            sem_order = [
                self.rules[i].rule_id
                for i in np.argsort(cos_scores)[::-1]
            ]
            ranked_lists.append(sem_order)

        fused_ids = reciprocal_rank_fusion(ranked_lists)[:top_k]
        return [self._rule_map[rid] for rid in fused_ids]
