"""Extended Evaluation Metrics: Retrieval, Passage-Level, Calibration, Reliability & Efficiency.

Reuses existing metrics.py without breaking existing callers. Undefined metrics remain None (N/A).
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from tathvyn.evaluation.metrics import (
    ALL_VERDICTS,
    calculate_confusion_matrix,
    calculate_per_class_metrics,
)


def calculate_weighted_f1(y_true: list[str], y_pred: list[str]) -> float | None:
    """Compute support-weighted multi-class F1."""
    if not y_true or len(y_true) != len(y_pred):
        return None
    cm = calculate_confusion_matrix(y_true, y_pred, labels=ALL_VERDICTS)
    pc = calculate_per_class_metrics(cm, labels=ALL_VERDICTS)
    total = sum(m.support for m in pc.values())
    if total == 0:
        return None
    return round(sum(m.f1 * m.support for m in pc.values()) / total, 4)


def calculate_passage_stance_metrics(
    y_true: list[str],
    y_pred: list[str],
) -> dict[str, Any]:
    """Evaluate passage-level semantic stance separately from claim-level verdicts."""
    if not y_true or len(y_true) != len(y_pred):
        return {"total": 0, "accuracy": None, "macro_f1": None, "confusion_matrix": {}}
    labels = sorted(set(y_true) | set(y_pred))
    correct = sum(1 for t, p in zip(y_true, y_pred, strict=True) if t == p)
    cm = calculate_confusion_matrix(y_true, y_pred, labels=labels)
    pc = calculate_per_class_metrics(cm, labels=labels)
    f1s = [m.f1 for m in pc.values() if m.support > 0]
    return {
        "total": len(y_true),
        "correct": correct,
        "accuracy": round(correct / len(y_true), 4),
        "macro_f1": round(sum(f1s) / len(f1s), 4) if f1s else None,
        "per_class": {k: v._asdict() for k, v in pc.items() if v.support > 0},
        "confusion_matrix": cm,
    }


def calculate_retrieval_metrics(
    queries: list[dict[str, Any]],
    k: int = 5,
) -> dict[str, float | int | None]:
    """Compute Recall@K, Precision@K, MRR, and nDCG@K from ranked passage grade lists.

    Each query entry expects:
      - `ranked_grades`: list[int] (0..3 relevance grades in returned rank order)
      - `total_relevant`: int (total grade >= 1 passages available for query)
    """
    if not queries:
        return {"n_queries": 0, "recall_at_k": None, "precision_at_k": None, "mrr": None, "ndcg_at_k": None}
    recalls: list[float] = []
    precisions: list[float] = []
    rrs: list[float] = []
    ndcgs: list[float] = []

    for q in queries:
        grades = [int(g) for g in q.get("ranked_grades", [])][:k]
        total_rel = int(q.get("total_relevant", 0))
        all_grades = sorted([int(g) for g in q.get("ideal_grades", grades)], reverse=True)[:k]
        if total_rel > 0:
            hits = sum(1 for g in grades if g >= 1)
            recalls.append(hits / total_rel)
            precisions.append(hits / max(1, len(grades)))
            rr = 0.0
            for idx, g in enumerate(grades, start=1):
                if g >= 1:
                    rr = 1.0 / idx
                    break
            rrs.append(rr)
        dcg = sum((2**g - 1) / math.log2(idx + 1) for idx, g in enumerate(grades, start=1))
        idcg = sum((2**g - 1) / math.log2(idx + 1) for idx, g in enumerate(all_grades, start=1))
        if idcg > 0:
            ndcgs.append(dcg / idcg)

    return {
        "n_queries": len(queries),
        "recall_at_k": round(sum(recalls) / len(recalls), 4) if recalls else None,
        "precision_at_k": round(sum(precisions) / len(precisions), 4) if precisions else None,
        "mrr": round(sum(rrs) / len(rrs), 4) if rrs else None,
        "ndcg_at_k": round(sum(ndcgs) / len(ndcgs), 4) if ndcgs else None,
    }


def calculate_risk_coverage_curve(
    outcomes: list[dict[str, Any]],
) -> list[dict[str, float | int]]:
    """Build sorted definitive-verdict risk-coverage curve points."""
    if not outcomes:
        return []
    def_items = [
        o
        for o in outcomes
        if o.get("predicted_verdict") in {"SUPPORTED", "REFUTED", "PARTIALLY_SUPPORTED"}
    ]
    def_items.sort(key=lambda x: float(x.get("confidence", 0.0)), reverse=True)
    n_total = len(outcomes)
    points: list[dict[str, float | int]] = []
    wrong = 0
    for i, item in enumerate(def_items, start=1):
        if not item.get("is_correct", False):
            wrong += 1
        points.append(
            {
                "k": i,
                "coverage": round(i / n_total, 4),
                "selective_risk": round(wrong / i, 4),
                "threshold": round(float(item.get("confidence", 0.0)), 4),
            }
        )
    return points


def calculate_reliability_diagram(
    confidences: list[float],
    correctness: list[bool],
    n_bins: int = 10,
) -> list[dict[str, float | int | None]]:
    """Return bin-level reliability diagram stats (count, mean_conf, empirical_acc, gap)."""
    bins: list[dict[str, float | int | None]] = []
    for b in range(n_bins):
        lo = b / n_bins
        hi = (b + 1) / n_bins
        items = [
            (c, ok)
            for c, ok in zip(confidences, correctness, strict=True)
            if (lo <= c < hi) or (b == n_bins - 1 and lo <= c <= hi)
        ]
        if not items:
            bins.append({"bin_lo": round(lo, 2), "bin_hi": round(hi, 2), "count": 0, "mean_conf": None, "accuracy": None, "gap": None})
            continue
        mc = sum(c for c, _ in items) / len(items)
        acc = sum(1 for _, ok in items if ok) / len(items)
        bins.append(
            {
                "bin_lo": round(lo, 2),
                "bin_hi": round(hi, 2),
                "count": len(items),
                "mean_conf": round(mc, 4),
                "accuracy": round(acc, 4),
                "gap": round(abs(mc - acc), 4),
            }
        )
    return bins


def percentile(values: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile (0..100); returns None if empty."""
    if not values:
        return None
    s = sorted(values)
    idx = (len(s) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(s[lo], 2)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 2)


def classify_release_status(
    *,
    accuracy: float | None,
    macro_f1: float | None,
    definitive_precision: float | None,
    coverage: float | None,
    selective_risk: float | None,
    ece: float | None,
    critical_safety_violations: int,
    peak_rss_gib: float | None,
    fast_p95_s: float | None,
    mandatory_artifacts_complete: bool,
    blind_test_labels_verified: bool,
) -> tuple[str, list[str]]:
    """Apply Amendment 4 release decision rules deterministically."""
    reasons: list[str] = []

    if critical_safety_violations > 0:
        reasons.append(f"critical_safety_violations={critical_safety_violations}")
        return "RELEASE_BLOCKED", reasons

    if not mandatory_artifacts_complete or not blind_test_labels_verified:
        if not mandatory_artifacts_complete:
            reasons.append("mandatory_evaluation_artifacts_incomplete")
        if not blind_test_labels_verified:
            reasons.append("blind_test_labels_not_independently_verified")
        return "VALIDATION_INCOMPLETE", reasons

    # Check beta floor first (Amendment 4)
    beta_failures: list[str] = []
    if accuracy is None or accuracy < 0.65:
        beta_failures.append(f"accuracy={accuracy}<0.65")
    if macro_f1 is None or macro_f1 < 0.60:
        beta_failures.append(f"macro_f1={macro_f1}<0.60")
    if definitive_precision is None or definitive_precision < 0.85:
        beta_failures.append(f"definitive_precision={definitive_precision}<0.85")
    if coverage is None or coverage < 0.45:
        beta_failures.append(f"coverage={coverage}<0.45")
    if selective_risk is None or selective_risk > 0.15:
        beta_failures.append(f"selective_risk={selective_risk}>0.15")

    if beta_failures:
        return "RELEASE_BLOCKED", beta_failures

    # Check full release candidate thresholds
    rc_misses: list[str] = []
    if accuracy is None or accuracy < 0.75:
        rc_misses.append(f"accuracy={accuracy}<0.75")
    if macro_f1 is None or macro_f1 < 0.70:
        rc_misses.append(f"macro_f1={macro_f1}<0.70")
    if definitive_precision is None or definitive_precision < 0.90:
        rc_misses.append(f"definitive_precision={definitive_precision}<0.90")
    if coverage is None or coverage < 0.60:
        rc_misses.append(f"coverage={coverage}<0.60")
    if selective_risk is None or selective_risk > 0.10:
        rc_misses.append(f"selective_risk={selective_risk}>0.10")
    if ece is None or ece > 0.10:
        rc_misses.append(f"ece={ece}>0.10")
    if peak_rss_gib is not None and peak_rss_gib >= 1.8:
        rc_misses.append(f"peak_rss_gib={peak_rss_gib}>=1.8")
    if fast_p95_s is not None and fast_p95_s > 20.0:
        rc_misses.append(f"fast_p95_s={fast_p95_s}>20.0")

    if rc_misses:
        return "EXPERIMENTAL_BETA", rc_misses
    return "RELEASE_CANDIDATE", []


def summarize_attrition(stages: list[dict[str, Any]]) -> dict[str, int]:
    """Aggregate stage-by-stage passage attrition counts."""
    counts: Counter[str] = Counter()
    for st in stages:
        for k, v in st.items():
            counts[k] += int(v)
    return dict(counts)
