# R10 — Regime-aware Adaptive Ensemble

## Verdict

Implementation: COMPLETE.
Predictive research: PARTIAL.
Qualified adaptive model improvements: zero.
H1 and H5 RF Legacy remain unchanged.

## Actual Research Execution

- Reused 7,028 retained KRX OOF vectors.
- Added 13 cohort-relative features.
- Expanded the feature space from 46 to 59.
- Completed 21 matched-population feature ablation fits.
- Completed 15 regime-specific model fits.
- Skipped six specialist fits due to insufficient evidence.
- Total new model fits: 36.
- Total training and evaluation worker time: 144.92 seconds.
- All four compute reservations released successfully.

## Initial Adaptive Weight Study

H1 adaptive weighting selected 25% RF and 75% second
model for sideways observations.

Chronological validation:
- RF: 510 / 1044
- Adaptive: 504 / 1044

Development:
- RF: 327 / 680
- Adaptive: 345 / 680

H5 retained RF for all regimes.
Neither horizon passed the stability gates.

## Relative Feature Ablation

| Horizon | Panel | Absolute AUC | Relative AUC | Combined AUC |
|---|---|---:|---:|---:|
| H1 | Fold 0 | .4506 | .5843 | .4917 |
| H1 | Fold 1 | .4894 | .5161 | .4988 |
| H1 | Fold 2 | .4599 | .5649 | .5451 |
| H1 | Development | .5177 | .5137 | .5071 |
| H5 | Fold 0 | .4049 | .5264 | .4359 |
| H5 | Fold 1 | .5132 | .4789 | .5247 |
| H5 | Development | .5087 | .5225 | .5229 |

H1 relative-only features improved AUC in all three OOF
folds compared with the matched absolute-feature model.

The advantage did not generalize to development.

H1 Fold 2 relative-only predicted 566 of 1044 correctly,
compared with 510 for RF and 517 for absolute features.

## Specialist Development Results

| Horizon | Model | Correct | BA | AP | AUC | Brier |
|---|---|---:|---:|---:|---:|---:|
| H1 | RF | 327/680 | .4805 | .5065 | .5139 | .249726 |
| H1 | Second | 367/680 | .5405 | .5610 | .5604 | .248676 |
| H1 | Specialist | 351/680 | .5148 | .5232 | .5277 | .251947 |
| H1 | Blend | 367/680 | .5384 | .5169 | .5279 | .249721 |
| H5 | RF | 388/720 | .5331 | .5842 | .5563 | .248162 |
| H5 | Equal weight | 400/720 | .5476 | .5556 | .5414 | .248387 |
| H5 | Specialist | 388/720 | .5476 | .5975 | .5649 | .249999 |
| H5 | Blend | 387/720 | .5444 | .6025 | .5734 | .247348 |

H1 specialist blend improved correct predictions by 40
relative to RF but did not outperform the existing best
single model.

H5 specialist blend improved AP, AUC and Brier relative
to RF but produced one fewer correct prediction.

## Adaptive Router

- Specialist coverage: 5,426 observations.
- Non-RF adaptive selections: zero.
- Stability gates passed: zero of seven panels.
- No operational model replacement.

## Research Experience

R10-E01: Adaptive weighting did not generalize.
R10-E02: Relative features improved H1 OOF discrimination.
R10-E03: Adding all features did not reliably improve results.
R10-E04: Training and development cohort sizes differ.
R10-E05: H1 specialist blending showed partial improvements.
R10-E06: H5 specialist blending improved probability metrics.
R10-E07: Six specialist fits lacked sufficient evidence.
R10-E08: The adaptive router retained RF throughout.

Verified R9 and R10 experience restoration succeeded for
H1 and H5.

The optional regime-experience CLI integration exposes
bounded advisory evidence to the experimental Skill Agent.

Advisory findings are not selectable experiment records.
Actual Gemma-driven research improvement remains unverified.

## Quality Verification

- Ruff lint: PASS.
- Ruff format: 629 files.
- Strict Mypy: 629 files, no issues.
- Focused regression tests: 13 passed.
- Actual training: 36 fits.
- Compute lease release: 4/4.
- Verified experience restoration: H1 and H5.

## Limitations and Safeguards

- Previously exposed historical development evidence.
- No independent future performance established.
- Cohort-relative strength is not market-index strength.
- No causal attribution from feature ablation alone.
- R11 must evaluate actual advisory-driven research behavior.
- Existing candidate catalog does not automatically expose
  the new relative-feature models to Gemma.
- Final Test and protected Q3 outcomes remain unread.
- PIT qualification has not been established.
- No model promotion or investment execution.
- No continuous autonomous activation.

