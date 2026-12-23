"""Unit tests for extended metrics and Amendment 4 release classification rules."""

from __future__ import annotations

from tathvyn.evaluation.extended_metrics import (
    calculate_passage_stance_metrics,
    calculate_reliability_diagram,
    calculate_retrieval_metrics,
    calculate_risk_coverage_curve,
    calculate_weighted_f1,
    classify_release_status,
    percentile,
)


def test_weighted_f1_passage_retrieval_and_reliability() -> None:
    wf1 = calculate_weighted_f1(["SUPPORTED", "SUPPORTED", "REFUTED"], ["SUPPORTED", "REFUTED", "REFUTED"])
    assert wf1 is not None and 0.6 < wf1 < 0.7

    pm = calculate_passage_stance_metrics(
        ["SUPPORTS", "CONTRADICTS", "NEUTRAL"],
        ["SUPPORTS", "CONTRADICTS", "SUPPORTS"],
    )
    assert pm["accuracy"] == 0.6667

    rm = calculate_retrieval_metrics(
        [{"ranked_grades": [3, 0, 2], "ideal_grades": [3, 2, 0], "total_relevant": 2}],
        k=3,
    )
    assert rm["recall_at_k"] == 1.0
    assert rm["mrr"] == 1.0
    assert rm["ndcg_at_k"] is not None and rm["ndcg_at_k"] > 0.85

    bins = calculate_reliability_diagram([0.9, 0.2], [True, False], n_bins=10)
    assert len(bins) == 10
    assert bins[2]["count"] == 1
    assert bins[9]["count"] == 1

    rc = calculate_risk_coverage_curve(
        [
            {"predicted_verdict": "SUPPORTED", "confidence": 0.9, "is_correct": True},
            {"predicted_verdict": "REFUTED", "confidence": 0.7, "is_correct": False},
            {"predicted_verdict": "INSUFFICIENT_EVIDENCE", "confidence": 0.2, "is_correct": True},
        ]
    )
    assert rc[0]["selective_risk"] == 0.0
    assert rc[1]["selective_risk"] == 0.5
    assert percentile([10.0, 20.0, 30.0], 50) == 20.0


def test_release_classification_enforces_amendment_4_precedence() -> None:
    # Safety violation overrides everything -> RELEASE_BLOCKED
    status, _ = classify_release_status(
        accuracy=0.95, macro_f1=0.95, definitive_precision=0.99, coverage=0.90,
        selective_risk=0.01, ece=0.02, critical_safety_violations=1,
        peak_rss_gib=1.0, fast_p95_s=5.0,
        mandatory_artifacts_complete=False, blind_test_labels_verified=False,
    )
    assert status == "RELEASE_BLOCKED"

    # Unverified blind test -> VALIDATION_INCOMPLETE when safety passes
    status2, _ = classify_release_status(
        accuracy=0.80, macro_f1=0.75, definitive_precision=0.92, coverage=0.65,
        selective_risk=0.08, ece=0.05, critical_safety_violations=0,
        peak_rss_gib=1.1, fast_p95_s=8.0,
        mandatory_artifacts_complete=True, blind_test_labels_verified=False,
    )
    assert status2 == "VALIDATION_INCOMPLETE"

    # Passes beta, misses RC accuracy -> EXPERIMENTAL_BETA
    status3, _ = classify_release_status(
        accuracy=0.70, macro_f1=0.68, definitive_precision=0.88, coverage=0.55,
        selective_risk=0.11, ece=0.09, critical_safety_violations=0,
        peak_rss_gib=1.1, fast_p95_s=8.0,
        mandatory_artifacts_complete=True, blind_test_labels_verified=True,
    )
    assert status3 == "EXPERIMENTAL_BETA"

    # Below beta floor -> RELEASE_BLOCKED
    status4, _ = classify_release_status(
        accuracy=0.58, macro_f1=0.55, definitive_precision=0.82, coverage=0.40,
        selective_risk=0.18, ece=0.14, critical_safety_violations=0,
        peak_rss_gib=1.1, fast_p95_s=8.0,
        mandatory_artifacts_complete=True, blind_test_labels_verified=True,
    )
    assert status4 == "RELEASE_BLOCKED"

    # Passes every RC threshold -> RELEASE_CANDIDATE
    status5, reasons5 = classify_release_status(
        accuracy=0.82, macro_f1=0.79, definitive_precision=0.94, coverage=0.70,
        selective_risk=0.06, ece=0.05, critical_safety_violations=0,
        peak_rss_gib=1.2, fast_p95_s=7.5,
        mandatory_artifacts_complete=True, blind_test_labels_verified=True,
    )
    assert status5 == "RELEASE_CANDIDATE"
    assert reasons5 == []
