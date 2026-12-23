"""Multi-Label Semantic Classifier for Claims.

Categorizes claims across semantic types (Factual, Numerical, Temporal,
Comparative, Causal, Attribution, Opinion, Normative, Compound),
domains, complexity, and epistemic verifiability.
"""

import re
from typing import NamedTuple

from tathvyn.common.enums import ClaimComplexity, ClaimType, ClaimVerifiability


class ClassificationResult(NamedTuple):
    """Result of multi-label semantic claim classification."""

    primary_type: ClaimType
    secondary_types: list[ClaimType]
    domain: str
    complexity: ClaimComplexity
    verifiability: ClaimVerifiability
    verifiability_reasoning: str


# Pattern dictionaries for multi-label detection
_TEMPORAL_YEAR_SPAN_RE = re.compile(
    r"\b(?:in|after|before|since|during|by|from|around|until|till)\s+(?:1[89]\d{2}|20\d{2})\b",
    re.IGNORECASE,
)
_NUMERICAL_PATTERN = re.compile(
    r"\b(?:\$|€|£|₹)?\d+(?:[.,]\d+)?\s*(?:%|percent|billion|million|trillion|meters|miles|kg|scrolls|basis\s+points|years)?\b",
    re.IGNORECASE,
)
_TEMPORAL_PATTERN = re.compile(
    r"\b(?:(?:in|after|before|since|during|between|as\s+of|from)\s+\d{4}|currently|recently|in\s+the\s+\d{2,4}s)\b",
    re.IGNORECASE,
)
_COMPARATIVE_PATTERN = re.compile(
    r"\b(?:more\s+than|less\s+than|higher\s+than|lower\s+than|faster\s+than|slower\s+than|larger\s+than|greater\s+than|compared\s+to|surpassed|exceeded)\b",
    re.IGNORECASE,
)
_MEASURABLE_CRITERION_PATTERN = re.compile(
    r"\b(?:throughput|benchmark|specint|geekbench|score|latency|fps|ghz|bandwidth|revenue|gdp|growth\s+rate|market\s+cap|population|sales|accuracy|price|battery\s+life|cost)\b",
    re.IGNORECASE,
)
_CAUSAL_PATTERN = re.compile(
    r"\b(?:caused\s+by|led\s+to|resulted\s+in|due\s+to|because\s+of|attributed\s+to|consequence\s+of)\b",
    re.IGNORECASE,
)
_ATTRIBUTION_PATTERN = re.compile(
    r"""(?:\b(?:said|stated|declared|claimed|tweeted|announced|wrote|delivered\s+his)\b|['"].+?['"])""",
    re.IGNORECASE,
)
_OPINION_PATTERN = re.compile(
    r"\b(?:tastes?\s+(?:\w+\s+)?better|culturally\s+inferior|better\s+than|worse\s+than|delicious|best|worst|greatest|finest|favorite|favourite|beautiful|ugly|overrated|underrated|awful|wonderful|terrible|horrible|disgusting|masterpiece|inferior\s+to|superior\s+to|fundamentally\s+reducible\s+to|meaningful|meaningless|worthwhile|preferable|admirable|profound|trivial|sublime|inherently\s+(?:more|less|better|worse|superior|inferior|\w+)|(?:more|less)\s+(?:meaningful|valuable|important|significant|beautiful|enjoyable|artistic|noble|inspiring|profound|pleasant|satisfying|entertaining|relevant|appealing)\s+than)\b",
    re.IGNORECASE,
)
_NORMATIVE_PATTERN = re.compile(
    r"\b(?:should\s+immediately|should\s+be|must\s+never|ought\s+to|morally\s+impermissible|morally|unethical|obligated\s+to)\b",
    re.IGNORECASE,
)

# Domain keyword dictionaries
_DOMAIN_KEYWORDS: dict[str, set[str]] = {
    "ECONOMICS": {
        "gdp",
        "inflation",
        "unemployment",
        "interest",
        "central bank",
        "fed",
        "rbi",
        "tax",
        "revenue",
        "fiscal",
        "trade deficit",
        "recession",
    },
    "FINANCE": {
        "stock",
        "shares",
        "ipo",
        "acquisition",
        "billion",
        "trillion",
        "valuation",
        "series a",
    },
    "MEDICINE": {
        "vaccine",
        "pathogen",
        "virus",
        "antibiotics",
        "penicillin",
        "mrna",
        "crispr",
        "brain",
        "medical",
        "disease",
    },
    "PHYSICS": {"speed of light", "vacuum", "gravitational", "quantum", "energy", "atoms", "mass"},
    "ASTRONOMY": {
        "telescope",
        "lagrange",
        "planet",
        "orbit",
        "moon",
        "lunar",
        "pluto",
        "apollo",
        "jwst",
        "nasa",
    },
    "POLITICS": {
        "president",
        "senate",
        "election",
        "parliament",
        "vote",
        "treaty",
        "sovereign",
        "kyoto protocol",
        "european union",
    },
    "TECH": {
        "gpu",
        "ai",
        "openai",
        "microsoft",
        "apple",
        "google",
        "python",
        "software",
        "nvidia",
        "bitcoin",
    },
    "HISTORY": {
        "churchill",
        "einstein",
        "alexandria",
        "ancient",
        "monarch",
        "world war",
        "1969",
        "1928",
        "1940",
    },
}


def classify_claim(text: str) -> ClassificationResult:
    """Classify a claim's semantic type, domain, complexity, and verifiability."""
    cleaned = text.strip()
    detected_types: set[ClaimType] = set()

    # Check attribution first (attribution statements are historical and empirical)
    is_attribution = bool(_ATTRIBUTION_PATTERN.search(cleaned))
    if is_attribution:
        detected_types.add(ClaimType.ATTRIBUTION)

    # Check normative & opinion (if not pure attribution or measurable empirical benchmark)
    is_normative = bool(_NORMATIVE_PATTERN.search(cleaned))
    has_opinion_words = bool(_OPINION_PATTERN.search(cleaned))
    has_measurable = bool(_MEASURABLE_CRITERION_PATTERN.search(cleaned))
    is_opinion = has_opinion_words and not is_attribution and not has_measurable

    if is_normative and not is_attribution:
        detected_types.add(ClaimType.NORMATIVE)
    if is_opinion:
        detected_types.add(ClaimType.OPINION)

    cleaned_no_years = _TEMPORAL_YEAR_SPAN_RE.sub(" ", cleaned)
    if _NUMERICAL_PATTERN.search(cleaned_no_years):
        detected_types.add(ClaimType.NUMERICAL)
    if _TEMPORAL_PATTERN.search(cleaned):
        detected_types.add(ClaimType.TEMPORAL)
    if _COMPARATIVE_PATTERN.search(cleaned) or (has_opinion_words and has_measurable):
        detected_types.add(ClaimType.COMPARATIVE)
    if _CAUSAL_PATTERN.search(cleaned):
        detected_types.add(ClaimType.CAUSAL)

    # Check compound indicators (conjunctions linking clauses)
    has_compound_connector = bool(
        re.search(r"\b(?:and|whereas|while|but\s+also)\b", cleaned, re.IGNORECASE)
    )
    if has_compound_connector and len(cleaned.split()) > 15:
        detected_types.add(ClaimType.COMPOUND)

    # Empirical signals exclude non-metric subjective comparatives and era-only TEMPORAL modifiers on value judgments
    empirical_types = detected_types & {
        ClaimType.NUMERICAL,
        ClaimType.CAUSAL,
        ClaimType.ATTRIBUTION,
    }
    if ClaimType.TEMPORAL in detected_types and not (is_normative or is_opinion):
        empirical_types.add(ClaimType.TEMPORAL)
    if ClaimType.COMPARATIVE in detected_types and (has_measurable or not (is_normative or is_opinion)):
        empirical_types.add(ClaimType.COMPARATIVE)
    has_empirical_signals = bool(empirical_types)
    if not detected_types or (not is_normative and not is_opinion) or (has_compound_connector and has_empirical_signals):
        detected_types.add(ClaimType.FACTUAL)

    # Select Primary Type
    if ClaimType.ATTRIBUTION in detected_types:
        primary_type = ClaimType.ATTRIBUTION
    elif ClaimType.NORMATIVE in detected_types and not has_empirical_signals:
        primary_type = ClaimType.NORMATIVE
    elif ClaimType.OPINION in detected_types and not has_empirical_signals:
        primary_type = ClaimType.OPINION
    elif ClaimType.NUMERICAL in detected_types:
        primary_type = ClaimType.NUMERICAL
    elif ClaimType.COMPOUND in detected_types:
        primary_type = ClaimType.COMPOUND
    elif ClaimType.COMPARATIVE in detected_types:
        primary_type = ClaimType.COMPARATIVE
    else:
        primary_type = ClaimType.FACTUAL

    secondary_types = [t for t in detected_types if t != primary_type]

    # Detect Domain using strict word boundaries to prevent substring accidents ('ai' in 'paintings')
    text_lower = cleaned.lower()
    domain = "GENERAL"
    max_domain_hits = 0
    for d_name, keywords in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if re.search(rf"\b{re.escape(kw)}\b", text_lower))
        if hits > max_domain_hits:
            max_domain_hits = hits
            domain = d_name

    # Determine Verifiability (mixed empirical + subjective uses PARTIALLY_VERIFIABLE instead of skipping)
    if (is_normative or is_opinion) and has_compound_connector and has_empirical_signals:
        verifiability = ClaimVerifiability.PARTIALLY_VERIFIABLE
        reasoning = "Claim mixes empirically testable assertions with subjective or normative judgment."
    elif primary_type in (ClaimType.OPINION, ClaimType.NORMATIVE):
        verifiability = ClaimVerifiability.UNVERIFIABLE
        reasoning = f"Claim expresses subjective opinion or normative moral judgment ({primary_type.value})."
    else:
        verifiability = ClaimVerifiability.VERIFIABLE
        reasoning = f"Claim makes testable empirical assertions in domain {domain}."

    # Determine Complexity
    word_count = len(cleaned.split())
    if word_count > 25 or len(detected_types) >= 3:
        complexity = ClaimComplexity.COMPLEX
    elif word_count > 12 or len(detected_types) >= 2:
        complexity = ClaimComplexity.MODERATE
    else:
        complexity = ClaimComplexity.SIMPLE

    return ClassificationResult(
        primary_type=primary_type,
        secondary_types=secondary_types,
        domain=domain,
        complexity=complexity,
        verifiability=verifiability,
        verifiability_reasoning=reasoning,
    )
