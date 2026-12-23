"""Evaluation Metrics and Statistical Analysis Engine.

Calculates multi-class classification metrics (Accuracy, Macro-F1, Micro-F1,
Per-Class Precision/Recall), Expected Calibration Error (ECE), Multi-Class
Brier Score, and Confusion Matrix.
"""

from __future__ import annotations

import math
from typing import NamedTuple

from tathvyn.common.enums import InternalVerdict


class PerClassMetrics(NamedTuple):
    """Precision, recall, and F1 for an individual verdict class."""

    precision: float
    recall: float
    f1: float
    support: int


class BenchmarkMetricsResult(NamedTuple):
    """Aggregate benchmark performance, selective risk, and calibration metrics."""

    accuracy: float
    macro_f1: float
    micro_f1: float
    expected_calibration_error: float
    brier_score: float
    total_samples: int
    per_class_metrics: dict[str, PerClassMetrics]
    confusion_matrix: dict[str, dict[str, int]]
    brier_correctness: float = 0.0
    brier_multiclass: float | None = None
    selective_risk: float | None = None
    coverage: float = 1.0
    operational_error_count: int = 0
    definitive_precision: float | None = None
    false_support_rate: float | None = None
    false_refutation_rate: float | None = None
    wilson_ci_accuracy: tuple[float, float] | None = None


_DEFINITIVE_VERDICTS = frozenset({
    InternalVerdict.SUPPORTED.value,
    InternalVerdict.REFUTED.value,
    InternalVerdict.PARTIALLY_SUPPORTED.value,
})
_OPERATIONAL_STOP_REASONS = frozenset({
    "OPERATIONAL_FAILURE",
    "ADJUDICATION_UNAVAILABLE",
})


ALL_VERDICTS = [
    InternalVerdict.SUPPORTED.value,
    InternalVerdict.REFUTED.value,
    InternalVerdict.PARTIALLY_SUPPORTED.value,
    InternalVerdict.INSUFFICIENT_EVIDENCE.value,
    InternalVerdict.UNVERIFIABLE.value,
]


def calculate_confusion_matrix(
    y_true: list[str],
    y_pred: list[str],
    labels: list[str] | None = None,
) -> dict[str, dict[str, int]]:
    """Compute confusion matrix mapping true_label -> {pred_label: count}."""
    verdict_labels = labels or ALL_VERDICTS
    matrix: dict[str, dict[str, int]] = {
        true_lbl: dict.fromkeys(verdict_labels, 0) for true_lbl in verdict_labels
    }

    for t, p in zip(y_true, y_pred, strict=True):
        if t in matrix and p in matrix[t]:
            matrix[t][p] += 1

    return matrix


def calculate_per_class_metrics(
    matrix: dict[str, dict[str, int]],
    labels: list[str] | None = None,
) -> dict[str, PerClassMetrics]:
    """Compute precision, recall, and F1 score for each verdict class."""
    verdict_labels = labels or ALL_VERDICTS
    metrics: dict[str, PerClassMetrics] = {}

    for lbl in verdict_labels:
        tp = matrix[lbl][lbl]
        fn = sum(matrix[lbl][pred] for pred in verdict_labels if pred != lbl)
        fp = sum(matrix[actual][lbl] for actual in verdict_labels if actual != lbl)
        total_support = tp + fn

        precision = tp / max(1, (tp + fp)) if (tp + fp) > 0 else 0.0
        recall = tp / max(1, (tp + fn)) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

        metrics[lbl] = PerClassMetrics(
            precision=round(precision, 4),
            recall=round(recall, 4),
            f1=round(f1, 4),
            support=total_support,
        )

    return metrics


def calculate_expected_calibration_error(
    confidences: list[float],
    correctness: list[bool],
    n_bins: int = 10,
) -> float:
    """Compute Expected Calibration Error (ECE) across confidence bins."""
    if len(confidences) != len(correctness):
        raise ValueError(
            f"Length mismatch between confidences ({len(confidences)}) and correctness ({len(correctness)})."
        )
    if not confidences:
        return 0.0
    for c in confidences:
        if not math.isfinite(c):
            raise ValueError(f"Non-finite confidence value encountered: {c}")

    n_samples = len(confidences)
    bin_size = 1.0 / n_bins
    ece = 0.0

    for i in range(n_bins):
        bin_lower = i * bin_size
        bin_upper = (i + 1) * bin_size

        # Find items falling into this confidence interval
        bin_indices = [
            idx
            for idx, c in enumerate(confidences)
            if bin_lower <= c < bin_upper or (i == n_bins - 1 and c == 1.0)
        ]

        if not bin_indices:
            continue

        bin_count = len(bin_indices)
        avg_confidence = sum(confidences[idx] for idx in bin_indices) / bin_count
        avg_accuracy = sum(1.0 for idx in bin_indices if correctness[idx]) / bin_count

        bin_error = abs(avg_accuracy - avg_confidence)
        ece += (bin_count / n_samples) * bin_error

    return round(ece, 4)


def calculate_brier_score(
    confidences: list[float],
    correctness: list[bool],
) -> float:
    """Compute mean squared error between selected-verdict confidence probabilities and binary correctness."""
    if len(confidences) != len(correctness):
        raise ValueError(
            f"Length mismatch between confidences ({len(confidences)}) and correctness ({len(correctness)})."
        )
    if not confidences:
        return 0.0
    for conf in confidences:
        if not math.isfinite(conf):
            raise ValueError(f"Non-finite confidence value encountered: {conf}")

    total_squared_error = sum(
        (conf - (1.0 if corr else 0.0)) ** 2
        for conf, corr in zip(confidences, correctness, strict=True)
    )
    return round(total_squared_error / len(confidences), 4)


def calculate_multiclass_brier_score(
    y_true: list[str],
    prob_distributions: list[dict[str, float]],
    labels: list[str] | None = None,
) -> float:
    """Compute proper multi-class Brier score mean(sum_k (p_k - y_k)^2) over class probability vectors."""
    if len(y_true) != len(prob_distributions):
        raise ValueError(
            f"Length mismatch between y_true ({len(y_true)}) and prob_distributions ({len(prob_distributions)})."
        )
    if not y_true:
        return 0.0

    verdict_labels = labels or ALL_VERDICTS
    total_sq_error = 0.0
    for truth, dist in zip(y_true, prob_distributions, strict=True):
        sample_err = 0.0
        for lbl in verdict_labels:
            p_k = dist.get(lbl, 0.0)
            if not math.isfinite(p_k):
                raise ValueError(f"Non-finite class probability for {lbl}: {p_k}")
            y_k = 1.0 if truth == lbl else 0.0
            sample_err += (p_k - y_k) ** 2
        total_sq_error += sample_err
    return round(total_sq_error / len(y_true), 4)


def calculate_wilson_ci(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """Compute exact binomial Wilson score confidence interval (lower, upper) for total > 0."""
    if total <= 0:
        return None
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = p + (z * z) / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)
    low = max(0.0, (center - margin) / denom)
    high = min(1.0, (center + margin) / denom)
    return (round(low, 4), round(high, 4))


def evaluate_benchmark_predictions(
    y_true: list[str],
    y_pred: list[str],
    confidences: list[float],
    labels: list[str] | None = None,
    prob_distributions: list[dict[str, float]] | None = None,
    stop_reasons: list[str] | None = None,
) -> BenchmarkMetricsResult:
    """Calculate strict classification, selective risk, coverage, and calibration metrics."""
    if not (len(y_true) == len(y_pred) == len(confidences)):
        raise ValueError(
            f"Length mismatch: y_true={len(y_true)}, y_pred={len(y_pred)}, confidences={len(confidences)}."
        )
    if stop_reasons is not None and len(stop_reasons) != len(y_true):
        raise ValueError(
            f"Length mismatch: y_true={len(y_true)}, stop_reasons={len(stop_reasons)}."
        )

    total = len(y_true)
    if total == 0:
        return BenchmarkMetricsResult(
            accuracy=0.0,
            macro_f1=0.0,
            micro_f1=0.0,
            expected_calibration_error=0.0,
            brier_score=0.0,
            total_samples=0,
            per_class_metrics={},
            confusion_matrix={},
            brier_correctness=0.0,
            brier_multiclass=None,
            selective_risk=None,
            coverage=0.0,
            operational_error_count=0,
            definitive_precision=None,
            false_support_rate=None,
            false_refutation_rate=None,
            wilson_ci_accuracy=None,
        )

    verdict_labels = labels or ALL_VERDICTS
    matrix = calculate_confusion_matrix(y_true, y_pred, labels=verdict_labels)
    per_class = calculate_per_class_metrics(matrix, labels=verdict_labels)

    correct_flags = [t == p for t, p in zip(y_true, y_pred, strict=True)]
    accuracy = sum(1.0 for c in correct_flags if c) / total

    active_classes = [metrics for metrics in per_class.values() if metrics.support > 0]
    macro_f1 = sum(m.f1 for m in active_classes) / max(1, len(active_classes))
    micro_f1 = accuracy

    ece = calculate_expected_calibration_error(confidences, correct_flags)
    brier_corr = calculate_brier_score(confidences, correct_flags)
    brier_multi = (
        calculate_multiclass_brier_score(y_true, prob_distributions, labels=verdict_labels)
        if prob_distributions is not None
        else None
    )

    definitive_indices = [idx for idx, pred in enumerate(y_pred) if pred in _DEFINITIVE_VERDICTS]
    coverage = len(definitive_indices) / total
    if definitive_indices:
        def_wrong = sum(1.0 for idx in definitive_indices if not correct_flags[idx])
        def_correct = len(definitive_indices) - def_wrong
        selective_risk: float | None = round(def_wrong / len(definitive_indices), 4)
        definitive_precision: float | None = round(def_correct / len(definitive_indices), 4)
    else:
        selective_risk = None
        definitive_precision = None

    supp_indices = [
        idx
        for idx, pred in enumerate(y_pred)
        if pred in (InternalVerdict.SUPPORTED.value, InternalVerdict.PARTIALLY_SUPPORTED.value)
    ]
    false_support_rate: float | None = (
        round(sum(1.0 for idx in supp_indices if not correct_flags[idx]) / len(supp_indices), 4)
        if supp_indices
        else None
    )
    ref_indices = [idx for idx, pred in enumerate(y_pred) if pred == InternalVerdict.REFUTED.value]
    false_refutation_rate: float | None = (
        round(sum(1.0 for idx in ref_indices if not correct_flags[idx]) / len(ref_indices), 4)
        if ref_indices
        else None
    )

    op_errors = (
        sum(
            1
            for sr in stop_reasons
            if sr.startswith("ERROR:") or sr in _OPERATIONAL_STOP_REASONS
        )
        if stop_reasons is not None
        else 0
    )
    correct_total = sum(1 for c in correct_flags if c)

    return BenchmarkMetricsResult(
        accuracy=round(accuracy, 4),
        macro_f1=round(macro_f1, 4),
        micro_f1=round(micro_f1, 4),
        expected_calibration_error=ece,
        brier_score=brier_corr,
        total_samples=total,
        per_class_metrics=per_class,
        confusion_matrix=matrix,
        brier_correctness=brier_corr,
        brier_multiclass=brier_multi,
        selective_risk=selective_risk,
        coverage=round(coverage, 4),
        operational_error_count=op_errors,
        definitive_precision=definitive_precision,
        false_support_rate=false_support_rate,
        false_refutation_rate=false_refutation_rate,
        wilson_ci_accuracy=calculate_wilson_ci(correct_total, total),
    )
