# Verification & Epistemic Methodology

## Core Epistemic Invariants (Non-Negotiable)

1. **Retrieval is not verification:** Repeating a claim across derivative articles never equals independent primary corroboration.
2. **Fail-closed abstention:** Missing adjudication, unavailable quota/budget, or missing `FULL_TEXT_EXTRACT` provenance yields `INSUFFICIENT_EVIDENCE / UNVERIFIED` rather than unverified factual claims.
3. **Symmetric support & refutation:** Both `SUPPORTS` and `CONTRADICTS` require identical provenance quality, cluster saturation, and role/temporal validation.
4. **No mismatch-to-contradiction flip:** Semantic mismatch, attribution-only reporting, or unknown alignment downgrades to `NEUTRAL`, never automatically to `CONTRADICTS`.
5. **No partial support without affirmative evidence:** `PARTIALLY_CONTRADICTS` or `CONFLICTED` alone cannot emit `PARTIALLY_SUPPORTED`.
6. **Verbatim citation integrity:** Non-neutral judgments and citations require whitespace-normalized verbatim span verification against the source passage.

## Key Subsystems

- **Claim Intelligence (`tathvyn/claims/`):** Normalization, English language gate (homograph-safe), domain/type classification (distinguishing evaluative subjective claims from measurable comparators), and AST decomposition preserving `CONJUNCTION`, `DISJUNCTION`, and `CAUSAL_LINK`.
- **Symbolic Validators (`tathvyn/evidence/validators/`):**
  - *Numerical:* Unit-kind normalization (`crore`/`lakh`/`M`/`B`), metric-context binding, version-ID exclusion, and negated target exclusion (`well below 15%`).
  - *Temporal:* Explicit date/year alignment, pre-event publication checks, and supersession detection.
- **Safety Clamps (`tathvyn/evidence/adjudicator.py`):** Excludes calendar years (`1800–2099`), alphanumeric/designator IDs (`Lagrange Point 2`, `phase one`), and idiomatic `"one"` from quantitative clamping; enforces explicit temporal constraints (`_has_explicit_temporal_constraint`) symmetrically on support and refutation; unconditionally blocks `MISMATCH` on SVO, modality, negation, temporal, and numerical dimensions.
- **Provenance Clustering (`tathvyn/evidence/provenance.py`):** Groups by canonical domain, content hash, and 6-gram syndication overlap; selects cluster representative by `(substance, source_quality, relevance)` priority while capping cluster weight at 1 representative.
- **Sufficiency & Calibration (`tathvyn/verdict/`):** Routine empirical claims permit a single authenticated `PRIMARY` `FULL_TEXT_EXTRACT` source; high-stakes (`POLITICAL`, `MEDICAL`, `LEGAL`, `CAUSAL`) and conflicted claims require multi-source corroboration or strong primary mass. Calibration (`calibration_params_v2.json`) separates `confidence` (selected-verdict correctness), `evidence_sufficiency`, and `abstention_confidence`.
