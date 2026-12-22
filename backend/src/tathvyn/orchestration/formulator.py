"""
Targeted primary-source query formulator with entity authority mapping and causal bridge generation.
"""

from __future__ import annotations

import re
from uuid import UUID

from tathvyn.claims.entity_extractor import extract_named_entities
from tathvyn.claims.temporal_extractor import extract_temporal_constraints
from tathvyn.common.enums import ClaimType
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.conflict import Conflict

_ENTITY_PRIMARY_DOMAIN_MAP = {
    # Space & Science Agencies
    "chandrayaan": "isro.gov.in",
    "isro": "isro.gov.in",
    "pragyan": "isro.gov.in",
    "vikram": "isro.gov.in",
    "aditya-l1": "isro.gov.in",
    "gaganyaan": "isro.gov.in",
    "nasa": "nasa.gov",
    "perseverance": "jpl.nasa.gov",
    "curiosity": "jpl.nasa.gov",
    "jwst": "nasa.gov",
    "webb": "nasa.gov",
    "artemis": "nasa.gov",
    "esa": "esa.int",
    "cnsa": "cnsa.gov.cn",

    # Government & Policy
    "india": "pib.gov.in",
    "indian government": "pib.gov.in",
    "parliament": "sansad.in",
    "rbi": "rbi.org.in",
    "white house": "whitehouse.gov",
    "us government": "gov",
    "federal reserve": "federalreserve.gov",

    # Health & Science
    "who": "who.int",
    "cdc": "cdc.gov",
    "fda": "fda.gov",
    "nih": "nih.gov"
}


class QueryFormulator:
    """Formulates and optimizes search queries across research iterations with primary authority escalation."""

    # Common stopwords to strip from initial queries
    _QUERY_STOPWORDS = frozenset({
        "the", "a", "an", "is", "was", "are", "were", "in", "on", "at",
        "of", "to", "for", "and", "or", "it", "its", "this", "that",
        "by", "with", "has", "have", "had", "be", "been", "being",
        "which", "who", "from", "as", "but", "not", "also",
    })

    def formulate_initial_queries(
        self,
        atomic_claims: list[AtomicClaim],
        max_queries: int = 5,
    ) -> list[tuple[UUID, str]]:
        """Generate first-pass search queries for decomposed atomic propositions.

        Produces natural, high-signal search queries without artificially restricting
        queries to single sites (which severely degrades retrieval recall).
        """
        queries: list[tuple[UUID, str]] = []
        # Collect top entities from all atomic claims for coreference resolution
        parent_entities: list[str] = []
        for ac in atomic_claims:
            for e in extract_named_entities(ac.text):
                if e["text"] not in parent_entities:
                    parent_entities.append(e["text"])

        for ac in atomic_claims[:max_queries]:
            raw = ac.text.strip().rstrip(".")
            clean_text = re.sub(r"\s+", " ", raw)

            # Coreference grounding: if sub-claim starts with pronoun (Its, Their, His, Her), prepend primary entity
            lower_words = clean_text.lower().split()
            if lower_words and lower_words[0] in ("its", "their", "his", "her") and parent_entities:
                clean_text = f"{parent_entities[0]} {clean_text}"

            words = clean_text.split()
            if len(words) <= 12:
                query_str = clean_text
            else:
                filtered = [
                    w for w in words
                    if w.lower() not in self._QUERY_STOPWORDS or w.isupper()
                ]
                query_str = " ".join(filtered[:10]) if filtered else clean_text

            queries.append((ac.atomic_claim_id, query_str.strip()))
        return queries

    _PRIMARY_CLAIM_TYPES = frozenset({
        ClaimType.SCIENTIFIC,
        ClaimType.MEDICAL,
        ClaimType.LEGAL,
        ClaimType.FINANCIAL,
    })

    def _core_keywords(self, text: str, max_words: int = 7) -> str:
        """Extract clean search keywords stripping leading punctuation and common stopwords."""
        cleaned = re.sub(r"[^\w\s\-\.\$₹€£%]", "", text)
        keywords = [
            w for w in cleaned.split()
            if len(w) > 2 and w.lower() not in self._QUERY_STOPWORDS
        ]
        return " ".join(keywords[:max_words]).strip() or text.strip().rstrip(".")

    def _matching_primary_domain(self, text: str) -> str | None:
        """Return mapped institutional domain when entity keyword appears at a word boundary."""
        text_lower = text.lower()
        for entity_keyword, primary_domain in _ENTITY_PRIMARY_DOMAIN_MAP.items():
            # Require uppercase 'WHO' or full name to avoid false matches on pronoun 'who'
            if entity_keyword == "who":
                if re.search(r"\bWHO\b", text) or "world health organization" in text_lower:
                    return primary_domain
                continue
            if re.search(rf"\b{re.escape(entity_keyword)}\b", text_lower):
                return primary_domain
        return None

    def requires_primary_source(
        self,
        atomic_claim: AtomicClaim,
        claim_types: set[ClaimType] | None = None,
    ) -> bool:
        """Return True when institutional, official, or technical primary sources are warranted."""
        if self._matching_primary_domain(atomic_claim.text) is not None:
            return True
        return bool(claim_types and (claim_types & self._PRIMARY_CLAIM_TYPES))

    def formulate_counterevidence_queries(
        self,
        atomic_claims: list[AtomicClaim],
        past_queries: list[str],
        max_queries: int = 3,
    ) -> list[tuple[UUID, str]]:
        """Generate mandatory counterevidence/fact-check queries for verifiable atoms."""
        counter_queries: list[tuple[UUID, str]] = []
        seen = {q.lower() for q in past_queries}

        for ac in atomic_claims:
            if len(counter_queries) >= max_queries:
                break
            core = self._core_keywords(ac.text, max_words=7)
            for suffix in ("fact check debunked", "criticism dispute evidence"):
                candidate = f"{core} {suffix}".strip()
                if candidate.lower() not in seen:
                    counter_queries.append((ac.atomic_claim_id, candidate))
                    seen.add(candidate.lower())
                    break

        return counter_queries

    def formulate_primary_source_queries(
        self,
        atomic_claims: list[AtomicClaim],
        past_queries: list[str],
        max_queries: int = 3,
    ) -> list[tuple[UUID, str]]:
        """Generate mandatory primary-authority queries for institutional or technical atoms."""
        primary_queries: list[tuple[UUID, str]] = []
        seen = {q.lower() for q in past_queries}

        for ac in atomic_claims:
            if len(primary_queries) >= max_queries:
                break
            core = self._core_keywords(ac.text, max_words=6)
            domain = self._matching_primary_domain(ac.text)
            candidate = (
                f"{core} site:{domain}"
                if domain is not None
                else f"{core} official report primary record"
            )
            if candidate.lower() not in seen:
                primary_queries.append((ac.atomic_claim_id, candidate))
                seen.add(candidate.lower())

        return primary_queries

    def formulate_refinement_queries(
        self,
        unresolved_atomic_claims: list[AtomicClaim],
        past_queries: list[str],
        max_queries: int = 3,
    ) -> list[tuple[UUID, str]]:
        """Generate targeted sub-queries for unverified or low-coverage atomic claims with primary domain escalation."""
        refined_queries: list[tuple[UUID, str]] = []
        seen = {q.lower() for q in past_queries}

        for ac in unresolved_atomic_claims:
            if len(refined_queries) >= max_queries:
                break

            text_lower = ac.text.lower()
            cleaned = re.sub(r'[^\w\s\-\.\$₹€£%]', '', ac.text)

            # 1. Targeted primary institutional domain search
            for entity_keyword, primary_domain in _ENTITY_PRIMARY_DOMAIN_MAP.items():
                if entity_keyword in text_lower:
                    keywords = [w for w in cleaned.split() if len(w) > 2 and w.lower() not in ("the", "and", "that", "was", "has", "during", "its")]
                    primary_q = f"{' '.join(keywords[:6])} site:{primary_domain}"
                    if primary_q.lower() not in seen:
                        refined_queries.append((ac.atomic_claim_id, primary_q))
                        seen.add(primary_q.lower())
                    break

            if len(refined_queries) >= max_queries:
                break

            # 2. Causal bridge queries
            if any(conn in text_lower for conn in ("prove", "proves", "proving", "because", "due to", "caused")):
                causal_keywords = [w for w in cleaned.split() if w.lower() not in ("the", "that", "this", "during", "about", "only")]
                causal_q = f"{' '.join(causal_keywords[:6])} scientific data"
                if causal_q.lower() not in seen:
                    refined_queries.append((ac.atomic_claim_id, causal_q))
                    seen.add(causal_q.lower())

            if len(refined_queries) >= max_queries:
                break

            entities = extract_named_entities(ac.text)
            temporals = extract_temporal_constraints(ac.text)

            entity_str = " ".join(e["text"] for e in entities[:3])
            temp_str = " ".join(str(t.get("year", "")) for t in temporals if "year" in t)

            candidate_query = f"{entity_str} {temp_str} official documentation report".strip()
            if not candidate_query or candidate_query.lower() in seen:
                candidate_query = f"{ac.text} primary sources official records"

            if candidate_query.lower() not in seen:
                refined_queries.append((ac.atomic_claim_id, candidate_query))
                seen.add(candidate_query.lower())

        return refined_queries

    def formulate_conflict_resolution_queries(
        self,
        conflicts: list[Conflict],
        atomic_claims_by_id: dict[UUID, AtomicClaim],
        past_queries: list[str],
        max_queries: int = 2,
    ) -> list[tuple[UUID, str]]:
        """Generate authoritative primary-source queries specifically targeting detected contradictions."""
        conflict_queries: list[tuple[UUID, str]] = []
        seen = {q.lower() for q in past_queries}

        for conf in conflicts:
            if len(conflict_queries) >= max_queries:
                break

            ac = atomic_claims_by_id.get(conf.atomic_claim_id)
            if not ac:
                continue

            query = f"{ac.text} official archives government statement factual record"
            if query.lower() not in seen:
                conflict_queries.append((ac.atomic_claim_id, query))
                seen.add(query.lower())

        return conflict_queries
