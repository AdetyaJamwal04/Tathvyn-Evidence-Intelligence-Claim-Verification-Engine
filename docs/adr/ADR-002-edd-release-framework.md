# ADR-002: Evaluation-Driven Development (EDD) & Release Gate Framework

**Status:** Accepted (Implemented in Tathvyn v1.0 cycle; final candidate classified `RELEASE_BLOCKED`)  
**Date:** 2026-12-23  
**Context:** Reactive patch-and-test cycles produced unattributed accuracy swings and accidental LLM starvation. We required a reproducible, bounded evaluation and release framework preserving the zero-budget stateless Cloud Run architecture.

## Decisions

1. **Architecture Freeze:** Retained Option A+ (`BAAI/bge-small-en-v1.5`, `ms-marco-MiniLM-L-6-v2`, `nli-distilroberta-base`, `gemini-3.5-flash-lite`, Tavily, stateless Cloud Run 2 vCPU / 2 GiB).
2. **Decoupled 3-Pool Token Budgets:** Separated `PASSAGE_TOKENS`, `LOCAL_TOKENS`, and hosted LLM `TOKENS` (`BudgetLimits`), eliminating retrieval-induced adjudication starvation (`NASA_EUROPA_CLIPPER` live regression resolved).
3. **Exact-Request Inference Replay Separation:** `replay_store.py` computes SHA-256 `cache_key` strictly from the effective model request (`model_id`, `model_revision`, `system_instruction`, `rendered_prompt`, `response_schema_name`, `ordered_evidence_hashes`, `generation_params`), independent of `routing_mode` and downstream policy config. Missing replay entries fail closed (`ReplayMissingError`), never emitting `NEUTRAL`.
4. **Versioned Leak-Free Corpus (`v2.0.0`):** 300 claims (`180 dev / 60 cal / 60 blind_test`) validated by SHA-256 manifest, disjoint entity/family/event splits, near-duplicate checks, and exclusion of all 5 consumed v1 datasets. Machine-drafted annotations are explicitly tagged `MACHINE_DRAFT_UNREVIEWED` / `NEEDS_REVIEW`.
5. **Bounded Optimisation & Release Gate:** Max 2 `dev`-only optimisation rounds (`$0` via replay), `cal`-only calibration fitting, one-shot `blind_test`, and strict release classification precedence (`RELEASE_BLOCKED` on any critical safety violation -> `VALIDATION_INCOMPLETE` on unverified ground truth / missing artifacts -> `EXPERIMENTAL_BETA` / `RELEASE_CANDIDATE`).

## Outcome
- T07–T09 (`$0` replay) identified and fixed two genuine production bugs (`adjudicator.py` symmetric undated `SUPPORT` clamp + word designators; `provenance.py` alphabetical neutral distractor cannibalizing cluster rank `0`).
- T11 consumed regression exposed **`5` forbidden hits under `SELECTIVE_HYBRID`** (`HOLD10=3`, `HOLD2_12=2`), proving local DeBERTa NLI overconfidence (`>=0.92`) cannot safely bypass Gemini on adversarial inputs. Release is **blocked** (`RELEASE_BLOCKED`) pending v1.1 switch back to `STRICT_HYBRID` and human verification of `blind_test.jsonl`.
