# R9 — Calibration and Distribution Shift

## Verdict

Implementation and integrated execution: COMPLETE.
Predictive research: PARTIAL.
Qualified performance improvements: zero.
H1 and H5 RF Legacy remain unchanged.

## Actual historical research

Reused 7,028 retained KRX OOF vectors from R8.
H1 used three chronological roles:

| Role | Rows | Anchors |
|---|---:|---:|
| Meta training | 1047 | 26 |
| Calibration | 1021 | 26 |
| Validation | 1044 | 26 |

Four actual fits completed:
chronological stacking, class-balanced stacking,
Platt stacking and Platt equal-weight ensemble.

H5 calibration was blocked because its two qualified
folds could not provide three independent chronological roles.

## H1 development evaluation

| Model | Correct / 680 | BA | AP | Brier |
|---|---:|---:|---:|---:|
| RF Legacy | 327 | .48054 | .50654 | .24973 |
| Best single | 367 | .54049 | .56098 | .24868 |
| Equal weight | 360 | .52932 | .53647 | .24899 |
| Original stacking | 343 | .50000 | .52396 | .25008 |
| Class balanced | 359 | .53036 | .53032 | .24959 |
| Platt stacking | 343 | .50000 | .53030 | .25014 |
| Platt equal | 343 | .50000 | .53647 | .25006 |
| Prior correction | 344 | .50151 | .53030 | .24969 |
| Threshold .475 | 365 | .53596 | .53030 | .25001 |

## H1 chronological validation

| Model | Correct / 1044 | BA | ROC-AUC |
|---|---:|---:|---:|
| RF | 510 | .49196 | .49881 |
| Chronological stacking | 544 | .50000 | .49109 |
| Class balanced | 503 | .49410 | .49108 |
| Platt stacking | 545 | .50100 | .49109 |
| Platt equal | 545 | .50108 | .48929 |
| Prior correction | 546 | .50224 | .49109 |
| Threshold .475 | 510 | .48897 | .49109 |

No candidate passed the existing stability gates.

## Distribution shift

| Horizon | OOF upward rate | Development upward rate |
|---|---:|---:|
| H1 | .46819 | .49559 |
| H5 | .46195 | .54167 |

| Model | H1 PSI | H5 PSI |
|---|---:|---:|
| RF | .35682 | .42455 |
| Second model | .31471 | .58486 |
| Equal weight | .14526 | .57436 |
| Stacking | .03580 | .34717 |

Score dispersion decreased in both horizons.
Trend and momentum feature distributions changed.
These observations do not establish causal attribution.

## Reproducibility and compute coordination

Original execution revision: 1800d09.
Original worker time: 40.68 seconds.
Integrated worker time: 34.19 seconds.

All 20 model-panel metric dictionaries matched exactly.
Four fresh fits completed in the integrated execution.
Both TrisLocalAI compute reservations were released.
Both workers returned exit code zero.

Original R8 RF, second model and stacking scores
were reproduced with zero observed numerical difference.

## Research experience for R10 and R11

- R9-E01: Platt scaling did not resolve class collapse.
- R9-E02: Class balancing shifted directional bias.
- R9-E03: Threshold improvement did not generalize.
- R9-E04: H5 showed substantial distribution changes.
- R9-E05: Weak chronological discrimination limits calibration.
- R9-E06: H5 requires more independent temporal evidence.
- R9-E07: Integrated execution reproduced retained metrics.

Prioritize predictive features, regime-specific evidence,
and independent validation over additional calibration searches.

These are retained research findings, not evidence of
automatic LLM learning or successful adaptive selection.

## Limitations and safeguards

- H5 calibration remains blocked.
- Isotonic regression was not evaluated.
- Historical replay is not strict PIT evidence.
- Development results are not independent future performance.
- Automated R9 experience ingestion into the skill agent
  remains future work.
- The Platt checkpoint alone is not a deployable
  end-to-end stacking model.
- Final Test and protected Q3 outcomes remain unread.
- No model promotion or investment execution is authorized.
