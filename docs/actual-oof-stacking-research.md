# Historical purged OOF and direction stacking

The H1 and H5 models fitted on actual archived KRX scores collapsed to all-down classifications on the separate development population at the locked .5 threshold. Neither qualified. RF Legacy remains the control at both horizons. The H5 equal-weight RF + Hist7 mean scored 400/720, compared with 399/720 for the prior R5 fixed ensemble. The prior ensemble and RF had higher AP, and the new mean has no qualified stability evidence.

## Source, chronology and approvals

The study reused the two pinned R3 sources and stored R3/R6 checkpoints. Code used to run the study was `f0ea59fe94354f684492bde02be34d89b0153bab` from GitHub main `30bc5d74396e9323edbf40211ab5c5d5a873fcf9`. The registration pins the training and validation population digests, fold bounds, retained comparator references, development population hash, runtime versions and role order. Source, Dataset, Plan PINs, raw scores and checkpoints are in the private bundle.

OOF used retrospective timestamps. The retained feature prefix was reconstructed through the input date from actual archived bars and matched to the existing sample hash. The true archive availability and the actual score creation timestamp are separate fields from the nominal historical input cutoff and label interval. The archive was received after the historical sessions. These are valid purged historical OOF rows for the experiment, with strict historical PIT and independently observed future evidence both absent. No previously scored development rows were made OOF inputs. The 20 bps neutral band, original close-to-close label and .5 threshold were held fixed.

Use the existing supervisor, AnalysisStore, resource lock, one-thread model fitting, 1 GiB worker RSS, 60 s worker guard, 300 s per horizon and 512 MiB disk cap. The tighter #263 design bound the task to two candidates per horizon. With 369 observed sessions, three H5 folds fail the 20-anchor floor. H5 used two anchored folds. The fold training uses a chronological expanding subset of the same 16 tickers and preserves the 8 other development tickers outside base-fold and meta training. The pinned separate development results were collected once per horizon after the meta checkpoint was frozen.

## OOF generation

| Horizon | Fold | Training inputs | Validation window | Train rows | OOF rows | Anchors | Training observations purged/embargoed | Validation label crossed boundary |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| H1 | 1 | 2022-03-02 to 2022-05-11 | 2022-05-17 to 2022-09-08 | 582 | 1,047 | 26 | 36 | 32 |
| H1 | 2 | 2022-03-02 to 2022-09-06 | 2022-09-14 to 2023-01-06 | 1,665 | 1,021 | 26 | 44 | 27 |
| H1 | 3 | 2022-03-02 to 2023-01-04 | 2023-01-10 to 2023-05-08 | 2,686 | 1,044 | 26 | 84 | 22 |
| H5 | 1 | 2022-03-02 to 2022-03-31 | 2022-04-18 to 2022-11-09 | 285 | 1,955 | 20 | 140 | 80 |
| H5 | 2 | 2022-03-02 to 2022-11-01 | 2022-11-17 to 2023-06-12 | 2,380 | 1,961 | 20 | 146 | 82 |

The five folds generated 7,028 unique historical OOF score vectors and 14,056 member scores. Duplicate or missing-score rejections after membership validation were zero. There were 450 training purge/embargo exclusions and 243 validation boundary exclusions, counted as fold memberships. A near-cutoff row can be considered for more than one training fold. H1 base roles are RF Legacy and LR C=10 Weekly. H5 roles are RF Legacy and Hist7 Legacy, with Hist7 one of two prior accuracy leaders and the higher-BA tie member.

The run used 10 new fold fits and two new meta fits. Four final base checkpoints were verified and reused with their exact stored development scores. No new final base fit occurred. Worker wall time totalled 76.56 s; elapsed from the first attempt to the final ledger audit was 77.52 s across seven successful workers. Peak RSS was 289,668 KiB and study files used 39,558,255 bytes before freezing.

| Horizon | Meta train rows | RF coefficient | Second coefficient | Intercept | Fit seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| H1 | 3,112 | +0.034021 | +0.019298 | -0.104922 | 2.01 |
| H5 | 3,916 | -0.041589 | +0.070184 | -0.132712 | 2.18 |

Coefficients act on the two standardized input scores. The weak H1 scale and negative intercept left all rows below .5. The H5 RF weight was negative and the Hist7 weight was positive. Its negative intercept also left all development rows below .5. Scaling constants, checkpoints and exact outputs are retained.

## H1 separate development comparison

| Method | Correct | Incorrect | Accuracy | BA | AP | Brier | Precision | Up recall | Down recall | FPR | FDR | TP/FP/TN/FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RF Legacy | 327 | 353 | 0.48088 | 0.48054 | 0.50654 | 0.24973 | 0.47452 | 0.44214 | 0.51895 | 0.48105 | 0.52548 | 149/165/178/188 |
| Prior best single | 367 | 313 | 0.53971 | 0.54049 | 0.56098 | 0.24868 | 0.53000 | 0.62908 | 0.45190 | 0.54810 | 0.47000 | 212/188/155/125 |
| Same-member equal mean | 360 | 320 | 0.52941 | 0.52932 | 0.53647 | 0.24899 | 0.52553 | 0.51929 | 0.53936 | 0.46064 | 0.47447 | 175/158/185/162 |
| Stacking LR | 343 | 337 | 0.50441 | 0.50000 | 0.52396 | 0.25008 | — | 0.00000 | 1.00000 | 0.00000 | — | 0/0/343/337 |
| Training prior | 343 | 337 | 0.50441 | 0.50000 | 0.49559 | 0.25065 | — | 0.00000 | 1.00000 | 0.00000 | — | 0/0/343/337 |
| Momentum | 347 | 333 | 0.51029 | 0.51061 | 0.50359 | 0.35628 | 0.50549 | 0.54599 | 0.47522 | 0.52478 | 0.49451 | 184/180/163/153 |

#263's fixed R5 registration has no H1 ensemble.

Stacking scores ranged from 0.438374 to 0.491792. Base error correlation was 0.1152. The bases disagreed on correctness in 302 rows and missed 182 together. Stacking recovered 101 of those shared misses by classifying them all down.

- Compared with Prior best single, stacking recovered 188 errors, lost 212 prior correct classifications and shared 125 errors.
- Compared with Same-member equal mean, stacking recovered 158 errors, lost 175 prior correct classifications and shared 162 errors.

| Breakdown | Group | Rows | Stacking correct | Stacking BA |
| --- | --- | ---: | ---: | ---: |
| ticker | 025530 | 86 | 46 | 0.50000 |
| ticker | 036530 | 74 | 27 | 0.50000 |
| ticker | 097950 | 79 | 38 | 0.50000 |
| ticker | 105560 | 85 | 43 | 0.50000 |
| ticker | 112610 | 91 | 57 | 0.50000 |
| ticker | 138930 | 82 | 41 | 0.50000 |
| ticker | 241590 | 92 | 51 | 0.50000 |
| ticker | 402340 | 91 | 40 | 0.50000 |
| regime | down_trend | 148 | 82 | 0.50000 |
| regime | high_volatility | 126 | 68 | 0.50000 |
| regime | low_volatility | 103 | 40 | 0.50000 |
| regime | normal_volatility | 451 | 235 | 0.50000 |
| regime | normal_volume | 632 | 315 | 0.50000 |
| regime | sideways | 378 | 188 | 0.50000 |
| regime | up_trend | 154 | 73 | 0.50000 |
| regime | volume_surge | 48 | 28 | 0.50000 |
| panel, 33 anchors | ticker_group_1 | 348 | 192 | 0.50000 |
| panel, 33 anchors | ticker_group_2 | 332 | 151 | 0.50000 |
| panel, 16 anchors | time_block_1 | 306 | 168 | 0.50000 |
| panel, 17 anchors | time_block_2 | 360 | 167 | 0.50000 |


## H5 separate development comparison

| Method | Correct | Incorrect | Accuracy | BA | AP | Brier | Precision | Up recall | Down recall | FPR | FDR | TP/FP/TN/FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RF Legacy | 388 | 332 | 0.53889 | 0.53310 | 0.58419 | 0.24816 | 0.57039 | 0.60256 | 0.46364 | 0.53636 | 0.42961 | 235/177/153/155 |
| Prior best single | 395 | 325 | 0.54861 | 0.54044 | 0.54478 | 0.24911 | 0.57506 | 0.63846 | 0.44242 | 0.55758 | 0.42494 | 249/184/146/141 |
| Same-member equal mean | 400 | 320 | 0.55556 | 0.54755 | 0.55561 | 0.24839 | 0.58102 | 0.64359 | 0.45152 | 0.54848 | 0.41898 | 251/181/149/139 |
| #263 fixed ensemble | 399 | 321 | 0.55417 | 0.54604 | 0.56974 | 0.24806 | 0.57968 | 0.64359 | 0.44848 | 0.55152 | 0.42032 | 251/182/148/139 |
| Stacking LR | 330 | 390 | 0.45833 | 0.50000 | 0.53546 | 0.25334 | — | 0.00000 | 1.00000 | 0.00000 | — | 0/0/330/390 |
| Training prior | 330 | 390 | 0.45833 | 0.50000 | 0.54167 | 0.25262 | — | 0.00000 | 1.00000 | 0.00000 | — | 0/0/330/390 |
| Momentum | 338 | 382 | 0.46944 | 0.46480 | 0.52179 | 0.38007 | 0.51005 | 0.52051 | 0.40909 | 0.59091 | 0.48995 | 203/195/135/187 |

Stacking scores ranged from 0.442176 to 0.497194. Base error correlation was 0.5551. The bases disagreed on correctness in 159 rows and missed 249 together. Stacking recovered 147 of those shared misses by classifying them all down.

- Compared with Prior best single, stacking recovered 184 errors, lost 249 prior correct classifications and shared 141 errors.
- Compared with Same-member equal mean, stacking recovered 181 errors, lost 251 prior correct classifications and shared 139 errors.
- Compared with #263 fixed ensemble, stacking recovered 182 errors, lost 251 prior correct classifications and shared 139 errors.

| Breakdown | Group | Rows | Stacking correct | Stacking BA |
| --- | --- | ---: | ---: | ---: |
| ticker | 025530 | 91 | 43 | 0.50000 |
| ticker | 036530 | 89 | 36 | 0.50000 |
| ticker | 097950 | 88 | 41 | 0.50000 |
| ticker | 105560 | 86 | 30 | 0.50000 |
| ticker | 112610 | 93 | 53 | 0.50000 |
| ticker | 138930 | 89 | 38 | 0.50000 |
| ticker | 241590 | 91 | 50 | 0.50000 |
| ticker | 402340 | 93 | 39 | 0.50000 |
| regime | down_trend | 152 | 81 | 0.50000 |
| regime | high_volatility | 132 | 61 | 0.50000 |
| regime | low_volatility | 119 | 37 | 0.50000 |
| regime | normal_volatility | 469 | 232 | 0.50000 |
| regime | normal_volume | 671 | 305 | 0.50000 |
| regime | sideways | 404 | 175 | 0.50000 |
| regime | up_trend | 164 | 74 | 0.50000 |
| regime | volume_surge | 49 | 25 | 0.50000 |
| panel, 14 anchors | ticker_group_1 | 363 | 187 | 0.50000 |
| panel, 14 anchors | ticker_group_2 | 357 | 143 | 0.50000 |
| panel, 6 anchors | time_block_1 | 322 | 174 | 0.50000 |
| panel, 7 anchors | time_block_2 | 354 | 135 | 0.50000 |

## Regime deltas

H1 stacking lost 15 correct classifications against the equal mean in upward trends and 13 in low volatility. It gained one in downward trends. H5 stacking lost 49 against the equal mean in sideways periods and 37 in low volatility. It also lost ten in down trends. Overlapping market regimes and the aggregate span remain descriptive under the original stability rules.

## Memory, R5 and R7

Fold base fits, archived probability rows, fold invariants, fitted coefficients and paired failures have separate content-addressed artifacts in AnalysisStore. The final trial and score rows use the existing predictive research trial and row records. The ordinary R7 development projector accepted both final evaluations and all 1,400 score rows in isolation. The current publication is untouched. The private output also retains the OOF-specific generation evidence while the R7 development view retains only the comparable final metrics and rows.

The checkpoint-bound offline stacking contract uses the exact two base experiment/checkpoint references, meta-checkpoint SHA, ordered features, coefficients, intercept, scale, source lineage and configuration digest. R5's existing fixed contract averages probabilities. The learned standardization and sigmoid require a separate future R5 score contract, so this result stays ineligible for live registration. No future forecast, recovery, outcome, promotion or operating journal write occurred.

Both studies failed the existing gates. H1 time blocks have 16/17 anchors while H5 blocks have 6/7, below 20. The models also fail the both-direction guard. Preserve the successful fixed mean as a development reference and pause further stacking search until the class collapse is understood on separately anchored data. Retain archived results regardless of this verdict. No Gemma, new KRX request, H20 fit, protected Final Test/Q3 read or operational activation occurred.
