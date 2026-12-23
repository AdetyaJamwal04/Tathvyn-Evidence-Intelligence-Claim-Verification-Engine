"""Fit scalar calibration parameters on calibration_split_v1.json (never on holdout).

Computes temperature and sufficiency scaling parameters by minimizing Brier score
and ECE for SELECTED_VERDICT_CORRECTNESS on the independent 18-claim calibration split.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
from pathlib import Path
from uuid import UUID

from tathvyn.common.enums import ResearchDepth
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evaluation.budget_ledger import SharedEvaluationBudgetLedger
from tathvyn.evaluation.metrics import calculate_expected_calibration_error
from tathvyn.evaluation.runner import BenchmarkRunner
from tathvyn.evidence.adjudicator import (
    AdjudicationBatchResult,
    AdjudicationStatus,
    AlignmentState,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.interfaces import StanceScoreResult
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.verdict.calibrator import CalibrationParameters


class _OfflineFitAdjudicator(GeminiEvidenceAdjudicator):
    """Offline calibration helper passing through local NLI predictions without external Gemini quota."""

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
        _ = atomic_claim, budget
        judgments: dict[UUID, PassageAdjudication] = {}
        for p, _doc, stance, _hint in candidates:
            judgments[p.passage_id] = PassageAdjudication(
                passage_id=str(p.passage_id),
                relationship=stance.relationship,
                cited_quote=p.text,
                svo_role_match=AlignmentState.ALIGNED,
                attribution_only=False,
                modality_match=AlignmentState.ALIGNED,
                negation_aligned=AlignmentState.ALIGNED,
                temporal_aligned=AlignmentState.ALIGNED,
                numerical_aligned=AlignmentState.ALIGNED,
                causal_supported=AlignmentState.ALIGNED,
                rationale="Offline calibration fit passthrough.",
            )
        return AdjudicationBatchResult(
            status=AdjudicationStatus.ADJUDICATED,
            judgments_by_passage_id=judgments,
        )

_ROOT = Path(__file__).resolve().parents[1]
_CAL_FILE = _ROOT / "tests" / "benchmarks" / "data" / "calibration_split_v1.json"
_OUT_FILE = _ROOT / "src" / "tathvyn" / "verdict" / "calibration_params_v1.json"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Fit using real Gemini hybrid inference under shared $0.15 ledger.")
    parser.add_argument("--max-usd", type=float, default=0.15)
    args = parser.parse_args()

    _OUT_FILE.unlink(missing_ok=True)
    runner = BenchmarkRunner()
    restore_guards = None
    ledger: SharedEvaluationBudgetLedger | None = None
    if args.live:
        ledger_file = _ROOT.parent / "project_audit" / "eval_budget_ledger_authorized.json"
        ledger = SharedEvaluationBudgetLedger(
            max_authorized_usd=args.max_usd,
            ledger_path=ledger_file,
            run_label="cal18_calibration_refit",
        )
        restore_guards = ledger.install_provider_guards()
        runner._shared_evidence_engine = EvidenceAssessmentEngine(
            reranker=BGERerankerModel(),
            nli_model=DeBERTaNLIModel(),
        )
    else:
        runner._shared_evidence_engine = EvidenceAssessmentEngine(
            reranker=BGERerankerModel(),
            nli_model=DeBERTaNLIModel(),
            adjudicator=_OfflineFitAdjudicator(),
        )

    with open(_CAL_FILE, encoding="utf-8") as f:
        claims = json.load(f)

    records: list[tuple[float, float, bool, str]] = []
    try:
        for item in claims:
            engine = runner._build_pipeline_for_claim(item)
            raw_text = item.get("raw_text") or item.get("claim", "")
            expected = item["expected_verdict"]
            decision, _ = await engine.verify(raw_text, depth=ResearchDepth.FAST)
            is_correct = decision.verdict.value == expected
            records.append(
                (decision.confidence, decision.evidence_sufficiency, is_correct, decision.verdict.value)
            )
    finally:
        if restore_guards is not None:
            restore_guards()

    y_corr_bool = [r[2] for r in records]
    y_corr = [1.0 if r[2] else 0.0 for r in records]
    base_probs = [r[0] for r in records]
    base_brier = sum((p - y) ** 2 for p, y in zip(base_probs, y_corr, strict=True)) / len(y_corr)
    base_ece = calculate_expected_calibration_error(base_probs, y_corr_bool)

    best_loss = float("inf")
    best_params = (1.15, 0.55, 0.45)
    best_ece = base_ece
    best_brier = base_brier

    for temp_x10 in range(8, 25):  # 0.8 to 2.4
        temp = temp_x10 / 10.0
        for sf_x20 in range(8, 17):  # 0.40 to 0.80
            sf = sf_x20 / 20.0
            span = round(1.0 - sf, 4)
            probs: list[float] = []
            for p_base, suff, _corr, v_name in records:
                if v_name == "INSUFFICIENT_EVIDENCE":
                    probs.append(min(0.35, max(0.10, p_base)))
                    continue
                if v_name == "UNVERIFIABLE":
                    c_u = max(0.01, min(0.99, p_base))
                    probs.append(1.0 / (1.0 + math.exp(-(math.log(c_u / (1.0 - c_u)) * (1.15 / temp)))))
                    continue
                default_sf = 0.55 + 0.45 * max(0.0, min(1.0, suff))
                unscaled = max(0.01, min(0.99, p_base / max(0.1, default_sf)))
                logit = math.log(unscaled / (1.0 - unscaled)) * (1.15 / temp)
                scaled = 1.0 / (1.0 + math.exp(-logit))
                suff_factor = sf + span * max(0.0, min(1.0, suff))
                probs.append(max(0.10, min(0.98, scaled * suff_factor)))

            brier = sum((p - y) ** 2 for p, y in zip(probs, y_corr, strict=True)) / len(y_corr)
            ece = calculate_expected_calibration_error(probs, y_corr_bool)
            loss = brier + 0.5 * ece
            if loss < best_loss:
                best_loss = loss
                best_params = (temp, sf, span)
                best_ece = ece
                best_brier = brier

    artifact = CalibrationParameters(
        calibration_version="v1-cal18-hybrid" if args.live else "v1-cal18",
        confidence_target="SELECTED_VERDICT_CORRECTNESS",
        fitted_on="tests/benchmarks/data/calibration_split_v1.json",
        n_calibration_samples=len(records),
        temperature=best_params[0],
        suff_floor=best_params[1],
        suff_span=best_params[2],
        abstention_cap=0.35,
        unverifiable_prior=0.85,
    )
    with open(_OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(artifact.model_dump(), f, indent=2)
        f.write("\n")

    accuracy = sum(1 for r in records if r[2]) / len(records)
    print(
        f"CAL18 live={args.live} samples={len(records)} acc={accuracy:.4f} "
        f"base_brier={base_brier:.4f} base_ece={base_ece:.4f} -> "
        f"fitted={best_params} fitted_brier={best_brier:.4f} fitted_ece={best_ece:.4f}"
    )
    if ledger is not None:
        print("LEDGER_SUMMARY:", json.dumps(ledger.summary(), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
