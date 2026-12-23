"""Hybrid Lexical (BM25) + Dense Embedding RRF and Multi-Provider Search Result Fusion."""

from __future__ import annotations

import math
import re
from collections import Counter
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger
from tathvyn.common.models.source import Passage
from tathvyn.models.interfaces import EmbeddingModel
from tathvyn.retrieval.interfaces import SearchResponse, SearchResultItem

logger = get_logger("retrieval_fusion")

_TRACKING_PARAMS = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
})
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def canonicalize_url(url: str) -> str:
    """Normalize URL by stripping fragments, trailing slashes, and tracking query parameters."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip("/") or "/"
        query_pairs = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        query = urlencode(sorted(query_pairs))
        return urlunparse((scheme, netloc, path, "", query, ""))
    except Exception:
        return raw


def fuse_search_results_rrf(
    responses: list[SearchResponse],
    k: int = 60,
    max_results: int = 10,
) -> tuple[list[SearchResultItem], list[str]]:
    """Fuse ranked SearchResponse lists across providers using Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    best_item: dict[str, SearchResultItem] = {}
    origins: dict[str, list[str]] = {}
    contributing_providers: list[str] = []

    for resp in responses:
        if not resp or not resp.results:
            continue
        if resp.provider_name not in contributing_providers:
            contributing_providers.append(resp.provider_name)
        for rank, item in enumerate(resp.results, start=1):
            canon = canonicalize_url(item.url) or item.url
            scores[canon] = scores.get(canon, 0.0) + (1.0 / (k + rank))
            provs = origins.setdefault(canon, [])
            for src in item.discovered_by or [resp.provider_name]:
                if src not in provs:
                    provs.append(src)
            existing = best_item.get(canon)
            if existing is None or len(item.snippet or "") > len(existing.snippet or ""):
                best_item[canon] = item.model_copy(update={"url": canon})

    ranked_urls = sorted(scores.keys(), key=lambda u: scores[u], reverse=True)
    fused: list[SearchResultItem] = []
    for u in ranked_urls[:max_results]:
        item = best_item[u].model_copy(
            update={"discovered_by": origins[u], "provider_score": round(scores[u], 4)}
        )
        fused.append(item)
    return fused, contributing_providers


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def compute_bm25_scores(
    query: str,
    documents: list[str],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """Compute Okapi BM25 scores for a list of passage strings."""
    if not documents:
        return []
    q_tokens = _tokenize(query)
    if not q_tokens:
        return [0.0] * len(documents)

    doc_tokens = [_tokenize(d) for d in documents]
    doc_freqs: Counter[str] = Counter()
    for toks in doc_tokens:
        for t in set(toks):
            doc_freqs[t] += 1

    n_docs = len(doc_tokens)
    avg_len = max(1.0, sum(len(t) for t in doc_tokens) / n_docs)

    scores: list[float] = []
    for toks in doc_tokens:
        tf = Counter(toks)
        d_len = len(toks)
        score = 0.0
        for q_tok in set(q_tokens):
            df = doc_freqs.get(q_tok, 0)
            if df == 0:
                continue
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            freq = tf.get(q_tok, 0)
            if freq > 0:
                denom = freq + k1 * (1.0 - b + b * (d_len / avg_len))
                score += idf * ((freq * (k1 + 1.0)) / max(denom, 1e-9))
        scores.append(score)
    return scores


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


async def fuse_passages_hybrid_rrf(
    query: str,
    passages: list[Passage],
    embedding_model: EmbeddingModel | None = None,
    top_n: int = 24,
    k: int = 60,
) -> list[Passage]:
    """Select top_n candidate passages by fusing BM25 + dense embedding RRF rankings."""
    if len(passages) <= 1:
        return passages

    pool = passages[:64]
    texts = [p.text for p in pool]
    bm25_scores = compute_bm25_scores(query, texts)
    bm25_order = sorted(range(len(pool)), key=lambda idx: bm25_scores[idx], reverse=True)

    rrf_scores: dict[int, float] = {}
    for rank, idx in enumerate(bm25_order, start=1):
        rrf_scores[idx] = rrf_scores.get(idx, 0.0) + (1.0 / (k + rank))

    if embedding_model is not None and get_settings().enable_dense_fusion:
        try:
            vectors = await embedding_model.embed_texts([query, *texts])
            if len(vectors) == len(texts) + 1:
                q_vec = vectors[0]
                dense_scores = [_cosine(q_vec, vec) for vec in vectors[1:]]
                dense_order = sorted(
                    range(len(pool)), key=lambda idx: dense_scores[idx], reverse=True
                )
                for rank, idx in enumerate(dense_order, start=1):
                    rrf_scores[idx] = rrf_scores.get(idx, 0.0) + (1.0 / (k + rank))
        except Exception as e:
            logger.warning("Dense embedding fusion failed, continuing with BM25 rank", error=str(e))

    fused_order = sorted(rrf_scores.keys(), key=lambda idx: rrf_scores[idx], reverse=True)
    return [pool[idx] for idx in fused_order[:top_n]]
