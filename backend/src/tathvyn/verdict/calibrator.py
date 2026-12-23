"""Empirical Confidence Calibrator.

Applies fitted temperature scaling, symmetric monotonic sufficiency discounting,
uncertainty penalties, and explicit abstention confidence separation.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from pydantic import BaseModel, Field

_DEFAULT_PARAMS_PATH = Path(__file__).resolve().parent / "calibration_params_v1.json"


class CalibrationParameters(BaseModel):
    """Fitted calibration artifact parameters."""

    calibration_version: str = "v1-cal18"
    confidence_target: str = "SELECTED_VERDICT_CORRECTNESS"
    fitted_on: str = "tests/benchmarks/data/calibration_split_v1.json"
    n_calibration_samples: int = 18
    temperature: float = Field(default=1.15, ge=0.5, le=4.0)
    suff_floor: float = Field(default=0.55, ge=0.2, le=0.9)
    suff_span: float = Field(default=0.45, ge=0.1, le=0.8)
    abstention_cap: float = Field(default=0.35, ge=0.1, le=0.5)
    unverifiable_prior: float = Field(default=0.85, ge=0.5, le=0.95)


def load_calibration_params(params_path: Path | None = None) -> CalibrationParameters:
    """Load calibration artifact JSON if present, otherwise return default bounds."""
    path = params_path or _DEFAULT_PARAMS_PATH
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return CalibrationParameters.model_validate(data)
        except Exception:
            pass
    return CalibrationParameters()


class ConfidenceCalibrator:
    """Calibrates selected-verdict probabilities and separated abstention certainties."""

    def __init__(
        self,
        temperature: float | None = None,
        params_path: Path | None = None,
    ) -> None:
        self.params = load_calibration_params(params_path)
        self.temperature = temperature if temperature is not None else self.params.temperature
        self.calibration_version = self.params.calibration_version
        self.confidence_target = self.params.confidence_target

    def _scale_logit(self, prob: float) -> float:
        c = max(0.01, min(0.99, prob))
        logit = math.log(c / (1.0 - c))
        return 1.0 / (1.0 + math.exp(-(logit / self.temperature)))

    def calibrate(
        self,
        raw_confidence: float,
        sufficiency_score: float,
        has_temporal_discrepancy: bool = False,
        has_unresolved_conflict: bool = False,
        source_quality_score: float = 0.80,
    ) -> float:
        """Compute calibrated selected-verdict confidence symmetrically for empirical claims."""
        calibrated = self._scale_logit(raw_confidence)

        # Symmetric monotonic sufficiency scaling across both SUPPORTED and REFUTED
        clipped_suff = max(0.0, min(1.0, sufficiency_score))
        suff_factor = min(1.0, self.params.suff_floor + (self.params.suff_span * clipped_suff))
        calibrated *= suff_factor

        # Source authority scaling
        if source_quality_score >= 0.85:
            calibrated *= 1.0 + min(0.08, (source_quality_score - 0.85) * 0.4)
        elif source_quality_score < 0.70:
            calibrated *= 0.90

        # Epistemic discrepancy & conflict penalties
        if has_temporal_discrepancy:
            calibrated *= 0.85
        if has_unresolved_conflict:
            calibrated *= 0.70

        return round(max(0.10, min(0.98, calibrated)), 4)

    def calibrate_abstention(
        self,
        evidence_sufficiency: float,
        raw_uncertainty: float = 0.65,
        has_operational_failure: bool = False,
    ) -> tuple[float, float]:
        """Return (selected_verdict_confidence <= abstention_cap, abstention_certainty)."""
        clipped_suff = max(0.0, min(1.0, evidence_sufficiency))
        raw_factual = 0.28 if has_operational_failure else max(0.20, 0.40 - 0.15 * raw_uncertainty)
        selected_conf = self.calibrate(
            raw_confidence=raw_factual,
            sufficiency_score=clipped_suff,
            source_quality_score=0.65,
        )
        selected_conf = round(max(0.10, min(self.params.abstention_cap, selected_conf)), 4)

        raw_abstention = min(
            0.94,
            max(0.55, 0.86 - (0.30 * clipped_suff) + (0.06 if has_operational_failure else 0.0)),
        )
        abstention_certainty = round(max(0.50, min(0.95, self._scale_logit(raw_abstention))), 4)
        return selected_conf, abstention_certainty

    def calibrate_unverifiable(self, classifier_certainty: float | None = None) -> float:
        """Compute calibrated classification confidence when factual sufficiency is inapplicable."""
        base = classifier_certainty if classifier_certainty is not None else self.params.unverifiable_prior
        return round(max(0.50, min(0.92, self._scale_logit(base))), 4)
