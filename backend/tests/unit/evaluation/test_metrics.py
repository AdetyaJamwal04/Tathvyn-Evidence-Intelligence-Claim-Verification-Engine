"""Tests for Evaluation Metrics Engine."""

import pytest

from tathvyn.evaluation.metrics import (
    calculate_brier_score,
    calculate_confusion_matrix,
    calculate_expected_calibration_error,
    calculate_multiclass_brier_score,
    calculate_per_class_metrics,
    evaluate_benchmark_predictions,
)


def test_perfect_accuracy_and_f1() -> None:
    """Verify perfect predictions yield 1.0 accuracy and 1.0 F1."""
    y_true = ["SUPPORTED", "REFUTED", "UNVERIFIABLE"]
    y_pred = ["SUPPORTED", "REFUTED", "UNVERIFIABLE"]
    confidences = [0.95, 0.90, 1.0]

    result = evaluate_benchmark_predictions(y_true, y_pred, confidences)

    assert result.accuracy == 1.0
    assert result.macro_f1 == 1.0
    assert result.total_samples == 3
    assert result.expected_calibration_error >= 0.0


def test_confusion_matrix_and_per_class() -> None:
    """Verify confusion matrix counts and per-class precision/recall."""
    y_true = ["SUPPORTED", "SUPPORTED", "REFUTED"]
    y_pred = ["SUPPORTED", "REFUTED", "REFUTED"]

    matrix = calculate_confusion_matrix(y_true, y_pred)
    assert matrix["SUPPORTED"]["SUPPORTED"] == 1
    assert matrix["SUPPORTED"]["REFUTED"] == 1
    assert matrix["REFUTED"]["REFUTED"] == 1

    per_class = calculate_per_class_metrics(matrix)
    assert per_class["SUPPORTED"].recall == 0.50
    assert per_class["REFUTED"].recall == 1.0


def test_expected_calibration_error() -> None:
    """Verify ECE calculation with known calibration gap."""
    confidences = [0.90, 0.90, 0.90, 0.90]
    correctness = [
        True,
        True,
        False,
        False,
    ]  # True accuracy = 0.50, confidence = 0.90 -> error = 0.40

    ece = calculate_expected_calibration_error(confidences, correctness, n_bins=10)
    assert round(ece, 2) == 0.40


def test_brier_score() -> None:
    """Verify quadratic Brier score calculation."""
    confidences = [1.0, 0.0]
    correctness = [True, False]
    brier = calculate_brier_score(confidences, correctness)
    assert brier == 0.0


def test_brier_multiclass_selective_risk_coverage_and_strict_lengths() -> None:
    """Verify multiclass Brier, selective risk, abstention coverage, operational error tracking, and strict validation."""
    y_true = ["SUPPORTED", "REFUTED", "SUPPORTED", "INSUFFICIENT_EVIDENCE"]
    y_pred = ["SUPPORTED", "SUPPORTED", "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"]
    confidences = [0.90, 0.80, 0.25, 0.20]
    probs = [
        {"SUPPORTED": 0.90, "REFUTED": 0.05, "INSUFFICIENT_EVIDENCE": 0.05},
        {"SUPPORTED": 0.80, "REFUTED": 0.10, "INSUFFICIENT_EVIDENCE": 0.10},
        {"SUPPORTED": 0.25, "REFUTED": 0.05, "INSUFFICIENT_EVIDENCE": 0.70},
        {"SUPPORTED": 0.10, "REFUTED": 0.10, "INSUFFICIENT_EVIDENCE": 0.80},
    ]
    res = evaluate_benchmark_predictions(
        y_true=y_true,
        y_pred=y_pred,
        confidences=confidences,
        prob_distributions=probs,
        stop_reasons=["SUFFICIENT_EVIDENCE", "EVALUATION_COMPLETE", "ERROR: timeout", "EVALUATION_COMPLETE"],
    )
    assert res.brier_correctness == res.brier_score
    assert res.brier_multiclass == calculate_multiclass_brier_score(y_true, probs)
    assert res.brier_multiclass is not None and res.brier_multiclass > 0.0
    # 2 definitive predictions (idx 0 correct, idx 1 wrong) -> selective_risk=0.5, coverage=2/4=0.5
    assert res.selective_risk == 0.5
    assert res.coverage == 0.5
    assert res.operational_error_count == 1

    with pytest.raises(ValueError):
        evaluate_benchmark_predictions(["SUPPORTED", "REFUTED"], ["SUPPORTED"], [0.9, 0.9])

    with pytest.raises(ValueError):
        calculate_brier_score([float("nan")], [True])


def test_zero_denominator_rates_return_none_na_and_wilson_ci() -> None:
    """Zero coverage or zero predicted support/refute yields None (N/A) instead of misleading 0.0."""
    y_true = ["SUPPORTED", "REFUTED", "INSUFFICIENT_EVIDENCE"]
    y_pred = ["INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"]
    res = evaluate_benchmark_predictions(y_true=y_true, y_pred=y_pred, confidences=[0.2, 0.2, 0.2])

    assert res.coverage == 0.0
    assert res.selective_risk is None
    assert res.definitive_precision is None
    assert res.false_support_rate is None
    assert res.false_refutation_rate is None
    assert res.wilson_ci_accuracy is not None
    assert 0.0 <= res.wilson_ci_accuracy[0] < res.accuracy < res.wilson_ci_accuracy[1] <= 1.0
