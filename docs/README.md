# Tathvyn — Authoritative Documentation Index

**Release Status:** **`RELEASE_BLOCKED`** (v1.0 EDD cycle closed; frozen candidate commit `76e0163`, closure commit `0d75c98`).  
**Deployment Status:** No new staging or production deployment is authorized.

---

## Core Documentation

| Document | Scope |
|---|---|
| [architecture.md](architecture.md) | Frozen Option A+ system architecture, monorepo layout, model stack, budgets, and deferred v2 infrastructure |
| [verification-methodology.md](verification-methodology.md) | Claim decomposition, retrieval, provenance clustering, NLI + Gemini adjudication, safety clamps, sufficiency, and calibration |
| [evaluation-and-release.md](evaluation-and-release.md) | v2.0 300-claim corpus, exact-request JSONL replay, controlled ablations, v1.0 `RELEASE_BLOCKED` outcome, and v1.1 backlog |
| [api-and-security.md](api-and-security.md) | REST/SSE API contracts, idempotency, rate limits, SSRF pinning, prompt isolation, and secret hygiene |
| [deployment-and-operations.md](deployment-and-operations.md) | Authoritative container (`backend/Dockerfile`), Cloud Run/Firebase topology, production IAM exposure finding, and staging prep (`concurrency=4`) |
| [GCP_DEPLOYMENT_GUIDE.md](GCP_DEPLOYMENT_GUIDE.md) | Step-by-step GCP Cloud Run & Firebase Hosting deployment runbook |

## Architecture Decision Records

- [ADR-001: Option A+ Epistemic Architecture](adr/ADR-001-option-a-plus-epistemic-architecture.md)
- [ADR-002: EDD Evaluation & Release Gate Framework](adr/ADR-002-edd-release-framework.md)

## Frozen Evaluation & Release Artifacts (`backend/reports/`)

- [v2_final_release_assessment.md](../backend/reports/v2_final_release_assessment.md) (`RELEASE_BLOCKED` + audit reconciliations)
- [release_candidate_manifest.json](../backend/reports/release_candidate_manifest.json)
- [v2_residual_backlog.md](../backend/reports/v2_residual_backlog.md)
- [v2_resource_and_expenditure_report.md](../backend/reports/v2_resource_and_expenditure_report.md)
- [v2_annotation_methodology_report.md](../backend/reports/v2_annotation_methodology_report.md)
- [option_a_plus_failure_attribution_report.md](../backend/reports/option_a_plus_failure_attribution_report.md)
- [option_a_plus_final_report.md](../backend/reports/option_a_plus_final_report.md)
- Historical baselines preserved untouched: [benchmark_report_v1.md](../backend/reports/benchmark_report_v1.md), [baseline_adversarial_v1.md](../backend/reports/baseline_adversarial_v1.md)

*(The previous `docs/00–26` design-time drafts and completed `docs/superpowers/plans/` files were consolidated here during v1.0 repository cleanup.)*
