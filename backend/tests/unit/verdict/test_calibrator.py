"""Tests for Confidence Calibrator."""

from tathvyn.verdict.calibrator import ConfidenceCalibrator


def test_confidence_calibration_scaling() -> None:
    """Verify confidence is calibrated within bounds."""
    calibrator = ConfidenceCalibrator()
    calibrated = calibrator.calibrate(raw_confidence=0.95, sufficiency_score=1.0)
    assert 0.10 <= calibrated <= 0.98


def test_uncertainty_penalties() -> None:
    """Verify penalties reduce confidence under temporal discrepancies or conflicts."""
    calibrator = ConfidenceCalibrator()
    c_normal = calibrator.calibrate(raw_confidence=0.90, sufficiency_score=1.0)
    c_penalty = calibrator.calibrate(
        raw_confidence=0.90,
        sufficiency_score=1.0,
        has_temporal_discrepancy=True,
        has_unresolved_conflict=True,
    )
    assert c_penalty < c_normal


def test_calibrator_params_monotonic_sufficiency_and_abstention() -> None:
    """Verify fitted params load, sufficiency discounting is monotonic, and abstention bounds hold."""
    calibrator = ConfidenceCalibrator()
    assert calibrator.confidence_target == "SELECTED_VERDICT_CORRECTNESS"
    assert calibrator.calibration_version

    c_low_suff = calibrator.calibrate(raw_confidence=0.85, sufficiency_score=0.20)
    c_high_suff = calibrator.calibrate(raw_confidence=0.85, sufficiency_score=0.95)
    assert c_low_suff < c_high_suff

    sel_conf, abst_cert = calibrator.calibrate_abstention(evidence_sufficiency=0.10)
    assert 0.10 <= sel_conf <= 0.35
    assert 0.50 <= abst_cert <= 0.95

    unv_conf = calibrator.calibrate_unverifiable()
    assert 0.50 <= unv_conf <= 0.92
