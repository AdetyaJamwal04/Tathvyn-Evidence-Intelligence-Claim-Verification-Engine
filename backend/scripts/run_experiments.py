"""CLI Driver for Tathvyn v2 Controlled 4-Configuration Experiments & Calibration.

Enforces SharedEvaluationBudgetLedger ($2.00 ceiling by default) on ALL live calls.
Refuses live provider calls unless `--allow-live` is explicitly passed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from tathvyn.common.config import get_settings
from tathvyn.evaluation.budget_ledger import SharedEvaluationBudgetLedger
from tathvyn.evaluation.corpus import load_jsonl_records, verify_manifest_checksums
from tathvyn.evaluation.experiments import (
    ExperimentConfig,
    run_corpus_experiment,
    write_ablation_markdown,
)
from tathvyn.evaluation.replay_store import ReplayStore
from tathvyn.evidence.risk_router import RoutingMode
from tathvyn.models.embedding import BGEEmbeddingModel
from tathvyn.models.nli import DeBERTaNLIModel
from tathvyn.models.reranker import BGERerankerModel


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Run Tathvyn v2 EDD experiments")
    parser.add_argument("--split", choices=["dev", "cal", "blind_test"], required=True)
    parser.add_argument("--configs", default="A,B,C,D", help="Comma-separated A,B,C,D")
    parser.add_argument("--run-prefix", default="v2_dev")
    parser.add_argument("--source-run", default="", help="Prior run ID for cross-config replay")
    parser.add_argument("--replay-mode", choices=["OFF", "RECORD", "REPLAY_OR_LIVE", "REPLAY_STRICT"], default="REPLAY_STRICT")
    parser.add_argument("--max-claims", type=int, default=0)
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--ledger-path", default="../project_audit/v2_edd_budget_ledger.json")
    parser.add_argument("--max-usd", type=float, default=2.00)
    parser.add_argument("--selective-threshold", type=float, default=0.92)
    parser.add_argument("--use-corpus-authority", action="store_true")
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--out-md", required=True)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    v2_dir = root / "tests" / "benchmarks" / "data" / "v2"
    if not verify_manifest_checksums(v2_dir):
        print("ERROR: v2 manifest SHA-256 checksum verification failed.", file=sys.stderr)
        return 2

    records = load_jsonl_records(v2_dir / f"{args.split}.jsonl")
    if args.max_claims > 0:
        records = records[: args.max_claims]

    ledger: SharedEvaluationBudgetLedger | None = None
    if args.allow_live:
        ledger = SharedEvaluationBudgetLedger(
            max_authorized_usd=args.max_usd,
            ledger_path=(root / args.ledger_path).resolve(),
            run_label=f"{args.run_prefix}_{args.split}",
        )
        ledger.install_provider_guards()

    emb = BGEEmbeddingModel()
    rer = BGERerankerModel()
    nli = DeBERTaNLIModel()
    settings = get_settings()
    replay_base = root / "artifacts" / "replay"

    config_map = {
        "A": ("nli_only", RoutingMode.NLI_ONLY, "OFF"),
        "B": ("strict_hybrid", RoutingMode.STRICT_HYBRID, args.replay_mode),
        "C": ("gemini_all", RoutingMode.GEMINI_ALL_NO_LOCAL_NLI, "RECORD" if args.allow_live and not args.source_run else args.replay_mode),
        "D": ("selective_hybrid", RoutingMode.SELECTIVE_HYBRID, args.replay_mode),
    }

    selected = [c.strip().upper() for c in args.configs.split(",") if c.strip()]
    # Execute C first when recording so B and D reuse recorded traces immediately
    if "C" in selected and config_map["C"][2] == "RECORD":
        selected = ["C"] + [x for x in selected if x != "C"]

    all_results: list[dict[str, object]] = []
    recorded_source = args.source_run
    for key in selected:
        slug, rmode, rep_mode = config_map[key]
        if rep_mode in ("REPLAY_OR_LIVE", "REPLAY_STRICT") and not recorded_source and key != "A":
            if args.allow_live:
                rep_mode = "RECORD"
            else:
                print(f"ERROR: config {key} requires --source-run or --allow-live", file=sys.stderr)
                return 3

        exp_id = f"{args.run_prefix}_{args.split}_{slug}"
        store = ReplayStore(base_dir=replay_base, run_id=exp_id)
        src_runs = [recorded_source] if recorded_source else []
        cfg = ExperimentConfig(
            experiment_id=exp_id,
            routing_mode=rmode,
            replay_mode=rep_mode,  # type: ignore[arg-type]
            source_run_ids=src_runs,
            model_id=settings.llm_model_name,
            selective_local_confidence_threshold=args.selective_threshold,
            use_corpus_authority=args.use_corpus_authority,
        )
        res = await run_corpus_experiment(
            records,
            cfg,
            embedding_model=emb,
            reranker=rer,
            nli_model=nli,
            replay_store=store if key != "A" else None,
        )
        if key == "C" and rep_mode == "RECORD":
            recorded_source = exp_id
        all_results.append(res)

    payload: dict[str, object] = {
        "split": args.split,
        "run_prefix": args.run_prefix,
        "results": all_results,
        "ledger": ledger.summary() if ledger else None,
    }
    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_ablation_markdown(Path(args.out_md), all_results, f"Tathvyn v2 Controlled Ablation — {args.split.upper()}")
    print(f"WROTE_RESULTS: {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
