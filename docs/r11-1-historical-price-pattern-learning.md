# R11.1 Historical Price Pattern Learning

## Research design

R11.1 tests whether recent OHLCV history and matches to earlier observed price paths improve directional forecasts. It reuses the R8 purged walk-forward folds, their retained RF Legacy probabilities, the R10 all-46-feature logistic predictions, and the selected R11 historical predictions. The inputs are matched by sample ID, horizon, reference date, target date, actual prices, label and retained RF score. The R11 relative logistic references are C=0.1 for H1 and C=1.0 for H5. H5 also includes R11's selected Specialist C=10.0.

The new price set has 29 columns. It adds gap, intraday return, high–low range, return acceleration and a signed run, plus log return, realized volatility, peak-to-trough drawdown, range position, volume ratio and rebound for each of 5, 10, 20 and 60 observed trades. The previously verified 13 R10 cohort-relative features supply the relative-only group. Each price window uses its own first close and observed returns for normalization. Fold-level estimator scaling uses training rows only.

The analog study measures Euclidean distance on normalized price paths for all four lengths, returns for length 20, and a mixed length-20 vector that includes volatility, volume and cohort ranks. The length-20 cross-ticker run excludes the query ticker from its library. Each query draws up to 12 matches from the training fold and needs at least three. Candidate outcome intervals must have closed before the query input date and the archival receipt must already exist. Selected label intervals cannot overlap. Same-ticker matches must also end before the query path begins. Laplace smoothing turns the selected labels into a probability. The archived label contract excludes returns inside the original 20-bps neutral band, so rates are conditional on non-neutral outcomes.

All learned ablations share the intersection of the new price, analog and existing feature populations. Direct coverage and exact RF fallback are reported separately. The fixed logistic, random forest and histogram gradient boosting settings use the existing estimator implementation with one CPU thread. The planned adaptive budget includes one follow-up per eligible fold. The rule selects stronger logistic regularization when the far-neighbor error rate exceeds the near-neighbor error rate by at least four percentage points in two groups of at least 100 rows. It selects balanced logistic class weights otherwise. All initial validation folds are exposed to this diagnostic, and the resulting follow-up is exploratory.

## Evidence limits

All inputs are retrospective. Original archival receipt checks and dates are retained, and historical PIT qualification remains unestablished. Descriptive time blocks exclude outcomes crossing a block boundary. This preserves the dependence among observations on the same market dates. The cross-ticker analog check measures transfer of matching behavior across observed tickers. Independently held-out ticker performance remains unverified.

H20 was blocked. The authorized research slice offers 369 observed sessions and no sealed H20 fold with the matched RF reference. Even the generous ceiling of 17 complete, nonoverlapping anchors falls short of the existing 20-anchor minimum before reserving training rows. The study used neither protected Final Test nor Q3.

## Findings and decision

**H1.** Relative strength plus price features produced 1,642 correct of 3,112, up 115 from RF and 34 from R11's relative LR. On the 2,029 rows with both models directly applied, the counts were 1,098 for R11.1, 1,067 for R11 and 983 for RF. The new model gained 45 and 70 correct directions on folds 1 and 2. Fold 0 used RF on all 1,047 rows. The existing gate passed on fold 2 alone. Pooled upward recall was 42.62% against RF's 53.05% and R11's 49.69%, and pooled Brier was worse than both. The training-prior baseline got 1,655 correct by predicting down throughout, with 0% upward recall and 50% BA.

**H5.** The mixed 20-session analog reached 2,021 of 3,916, up 69 from RF, 123 from R11 relative LR and 101 from R11's selected specialist. Its gains were +20 and +49 across the two folds. Its Brier rose from RF's .25151 to .26679. The normalized 20-session path had the highest pooled AP (.48137) and added 52 correct directions. Both methods missed the existing fold gates. Histogram gradient boosting was the strongest fitted H5 classifier on correct directions (+48 vs RF and +80 vs R11 selected). It applied to 1,917 rows of one fold and had worse Brier than RF. The simple mean-reversion reference added 57 overall, with −63 and +120 across the two folds.

**Pattern usefulness.** Length mattered. On H1 the 60-session path added 93 correct directions, versus +38 for 20 and −33 for 10. The H1 60-session path exceeded R11 by 12 on the full population, and trailed by 51 on the 2,029 rows where both applied. Its largest benefit came from the early fold where R11 fell back to RF. For H5, cross-ticker 20-session matching added 43 correct directions, versus +52 with same-ticker matches allowed. Cross-ticker H1 matching added 12 versus +38. These comparisons show some historical cross-ticker signal and sensitivity to library composition.

H5 continuation after a 20-session rise had an up rate of 39.10% across 647 rows and a mean subsequent return of −1.01%. The up rate exceeded half in 2 of 14 represented months and 2 of 16 tickers. H5 rising-trend pullbacks had 51.36% up over 257 rows with mean return −0.15%. H1 falling-trend rebounds had 42.97% up over 370 rows and mean −0.36%. Motif frequencies vary by calendar period, and these return distributions use the established non-neutral sample population.

**Feature contribution.** With the same logistic configuration and shared data, price-only beat existing-only by 30 correct directions on H1 and trailed by 33 on H5. Adding price to the entire existing group reduced correct predictions by 14 on H1 and 17 on H5. Training-only correlation identified near-duplicates such as 5-session return and 10-session volatility. Adding pattern summaries to price-only gained 10 correct predictions on H1 and 12 on H5 while H1 AP declined. The within-ticker chronological rotation of the combined LR produced H1 BA drops of .02772 and .00833 for the price group, and .00692 and −.00132 for the analog group. The H5 drops were .01000 and .01520 respectively. Correlations and rotations are descriptive and preserve the registered fit and thresholds.

**Failure and follow-up.** Among direct initial price+analog LR errors, H1 had 728 false-down and 253 false-up cases, including 241 actual moves of at least 2% and 135 high-confidence errors. Balanced class weights raised pooled upward recall from 34.11% to 43.03% but reduced correct directions from 1,592 to 1,558. H5 had 775 false-down and 206 false-up errors, including 510 moves of at least 2% and 330 high-confidence errors. Far-match H5 error was 54.07% on 958 rows, versus 48.28% on 959 near matches. The registered stronger-regularization follow-up gained 16 correct directions (1,947 to 1,963), but BA remained below RF and upward recall fell from 34.71% to 34.16%. The follow-up reused the exposed validation folds and performed three new fits.

The direction gains establish historical differences on matched samples. The direction imbalance, probability regressions, incomplete direct coverage and inconsistency across time limit those gains. RF Legacy remains the operational baseline. Evidence for an R12 candidate is insufficient.

## Execution and custody

There were 32 executed candidate–horizon comparisons and 50 total horizon-level readouts including retained and naive references. The new estimator ledger has 27 starts and completions, comprising 21 logistic, three random forest and three histogram gradient boosting fits. New-checkpoint cache reuse was zero. Comparable RF, second learner, R10 and R11 predictions were read from prior journals. Gemma requests were zero. The single worker took 104.62 seconds wall time with 16.32 seconds of fit and checkpoint time, 0.33 seconds of compute queue wait and 416.9 MiB peak RSS. The compute lease release was confirmed.

The report initially rejected retained R8 second-learner and equal-weight score keys. The reader was corrected and validated the original run from the frozen source and immutable checkpoints. The worker was run once. The recorded execution implementation hash is `9841fd9682f1deabdef1527cb57373f98f804c27711e03249154ed89329a3c26`. The corrected reader preserves execution and reporting code hashes separately.

The private verified report preserves model and experiment IDs, matched per-fold confusion matrices, paired corrections, calibration and return bins, ticker/month/regime breakdowns, high-confidence error examples, nonoverlap block deltas and complete checkpoint hashes. New KRX requests, prospective predictions, model promotion and trading were zero. Final Test and Q3 remained sealed.

## H1 comparison

| Model or reference | Correct / total | Accuracy | BA | AP | AUC | Brier | Up recall | Down recall | FPR | Δ correct vs RF | Direct rows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RF Legacy | 1,527/3,112 | 49.07% | 49.31% | 0.46975 | 0.50216 | 0.25079 | 53.05% | 45.56% | 54.44% | +0 | 3,112 |
| R11 relative LR | 1,608/3,112 | 51.67% | 51.55% | 0.49708 | 0.53166 | 0.24949 | 49.69% | 53.41% | 46.59% | +81 | 2,065 |
| R11 selected | 1,608/3,112 | 51.67% | 51.55% | 0.49708 | 0.53166 | 0.24949 | 49.69% | 53.41% | 46.59% | +81 | 2,065 |
| R10 existing LR | 1,541/3,112 | 49.52% | 48.37% | 0.44526 | 0.46713 | 0.27690 | 30.34% | 66.40% | 33.60% | +14 | 3,112 |
| training prior | 1,655/3,112 | 53.18% | 50.00% | 0.46515 | 0.49602 | 0.24902 | 0.00% | 100.00% | 0.00% | +128 | 3,112 |
| 5-session momentum | 1,521/3,112 | 48.88% | 48.58% | 0.46106 | 0.48566 | 0.25361 | 43.93% | 53.23% | 46.77% | -6 | 3,112 |
| 5-session reversion | 1,594/3,112 | 51.22% | 51.40% | 0.47559 | 0.51435 | 0.25127 | 54.15% | 48.64% | 51.36% | +67 | 3,112 |
| R8 second learner | 1,567/3,112 | 50.35% | 49.96% | 0.46711 | 0.50032 | 0.25116 | 43.86% | 56.07% | 43.93% | +40 | 3,112 |
| R8 equal weight | 1,567/3,112 | 50.35% | 50.19% | 0.46604 | 0.50324 | 0.25003 | 47.70% | 52.69% | 47.31% | +40 | 3,112 |
| 5-session path | 1,572/3,112 | 50.51% | 50.85% | 0.47361 | 0.51032 | 0.26261 | 56.07% | 45.62% | 54.38% | +45 | 3,112 |
| 10-session path | 1,494/3,112 | 48.01% | 48.28% | 0.46588 | 0.48787 | 0.26424 | 52.64% | 43.93% | 56.07% | -33 | 3,112 |
| 20-session path | 1,565/3,112 | 50.29% | 50.24% | 0.46179 | 0.49553 | 0.26399 | 49.49% | 51.00% | 49.00% | +38 | 3,112 |
| 60-session path | 1,620/3,112 | 52.06% | 51.84% | 0.48093 | 0.51452 | 0.26090 | 48.46% | 55.23% | 44.77% | +93 | 3,035 |
| 20-session mixed | 1,546/3,112 | 49.68% | 49.71% | 0.46523 | 0.49825 | 0.26324 | 50.24% | 49.18% | 50.82% | +19 | 3,112 |
| 20-session returns | 1,543/3,112 | 49.58% | 49.87% | 0.47195 | 0.50020 | 0.26413 | 54.36% | 45.38% | 54.62% | +16 | 3,112 |
| 20-session cross-ticker | 1,539/3,112 | 49.45% | 49.42% | 0.45975 | 0.49234 | 0.26489 | 48.94% | 49.91% | 50.09% | +12 | 3,112 |
| LR existing | 1,552/3,112 | 49.87% | 48.75% | 0.44688 | 0.48335 | 0.25734 | 31.09% | 66.40% | 33.60% | +25 | 2,029 |
| LR price | 1,582/3,112 | 50.84% | 49.69% | 0.47467 | 0.50244 | 0.25431 | 31.71% | 67.67% | 32.33% | +55 | 2,029 |
| LR analog summaries | 1,601/3,112 | 51.45% | 49.84% | 0.46493 | 0.49520 | 0.25083 | 24.64% | 75.05% | 24.95% | +74 | 2,029 |
| LR existing + price | 1,538/3,112 | 49.42% | 48.43% | 0.44551 | 0.47673 | 0.26284 | 32.81% | 64.05% | 35.95% | +11 | 2,029 |
| LR relative + price | 1,642/3,112 | 52.76% | 52.16% | 0.49150 | 0.52911 | 0.25209 | 42.62% | 61.69% | 38.31% | +115 | 2,029 |
| LR price + analog | 1,592/3,112 | 51.16% | 50.14% | 0.46919 | 0.50014 | 0.25538 | 34.11% | 66.16% | 33.84% | +65 | 2,029 |
| HistGradientBoosting price + analog | 1,574/3,112 | 50.58% | 50.26% | 0.47795 | 0.51145 | 0.25187 | 45.23% | 55.29% | 44.71% | +47 | 2,029 |
| Random Forest price + analog | 1,577/3,112 | 50.67% | 50.41% | 0.47185 | 0.50954 | 0.25040 | 46.33% | 54.50% | 45.50% | +50 | 2,029 |
| follow-up LR price + analog | 1,558/3,112 | 50.06% | 49.64% | 0.47044 | 0.50252 | 0.25481 | 43.03% | 56.25% | 43.75% | +31 | 2,029 |

### Fold populations and training libraries

| Fold | R8 training input dates | R8 train | Shared eligible train | Fold calendar | Evaluation | Learned direct | Libraries 5/10/20/60 | Purged train | Boundary excluded | Anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2022-03-02 to 2022-05-11 | 582 | 296 | 2022-05-17 to 2022-09-08 | 1,047 | 0 | 582/582/582/296 | 36 | 32 | 26 |
| 1 | 2022-03-02 to 2022-09-06 | 1,665 | 1,335 | 2022-09-14 to 2023-01-06 | 1,021 | 1,000 | 1665/1665/1665/1335 | 44 | 27 | 26 |
| 2 | 2022-03-02 to 2023-01-04 | 2,686 | 2,335 | 2023-01-10 to 2023-05-08 | 1,044 | 1,029 | 2686/2686/2686/2335 | 84 | 22 | 26 |

All 16 tickers were represented. The evaluation input dates run from 2022-05-17 to 2023-05-03. The sealed training slice has 4,245 labeled rows. Price windows cover 5 sessions 3,112/3,112, 10 sessions 3,112/3,112, 20 sessions 3,112/3,112, 60 sessions 3,035/3,112.

The bounded archive reconstruction excluded 28 immature label, 64 incomplete higher timeframe, 544 indicator warmup, 770 neutral cost band, 253 suspected discontinuity.

### Observed price motifs

| Motif | Rows | Up | Mean return | Median return | Up-majority months | Up-majority tickers |
| --- | --- | --- | --- | --- | --- | --- |
| fall continuation | 944 | 45.76% | -0.12% | -0.37% | 6/13 | 5/16 |
| sideways | 1,067 | 49.86% | -0.08% | -0.20% | 8/13 | 8/16 |
| fall rebound | 370 | 42.97% | -0.36% | -0.46% | 3/13 | 3/16 |
| rise pullback | 204 | 48.04% | 0.04% | -0.27% | 3/11 | 7/15 |
| rise continuation | 527 | 44.78% | -0.14% | -0.39% | 3/13 | 4/16 |

### Analog coverage and uncertainty

| Analog | Direct | Distinct library matches | Median K | Median distance | Median prior p10 / p90 | Observed up when score ≥.65 | Observed up when score ≤.35 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5-session path | 3,112 | 2,651 | 12.0 | 0.22731 | -1.98% / 1.71% | 47.59% (166) | 41.87% (332) |
| 10-session path | 3,112 | 2,589 | 12.0 | 0.33726 | -2.15% / 1.67% | 54.84% (124) | 46.93% (277) |
| 20-session path | 3,112 | 2,518 | 12.0 | 0.37079 | -2.23% / 1.74% | 35.58% (104) | 48.61% (323) |
| 60-session path | 3,035 | 2,064 | 12 | 0.42577 | -1.97% / 1.38% | 49.43% (87) | 47.36% (435) |
| 20-session returns | 3,112 | 2,650 | 12.0 | 0.91838 | -1.99% / 1.59% | 46.98% (149) | 46.10% (308) |
| 20-session mixed | 3,112 | 2,538 | 12.0 | 0.34388 | -1.93% / 1.75% | 39.36% (94) | 47.34% (319) |
| 20-session cross-ticker | 3,112 | 2,535 | 12.0 | 0.37302 | -2.23% / 1.74% | 33.33% (105) | 50.46% (329) |

## H5 comparison

| Model or reference | Correct / total | Accuracy | BA | AP | AUC | Brier | Up recall | Down recall | FPR | Δ correct vs RF | Direct rows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RF Legacy | 1,952/3,916 | 49.85% | 49.91% | 0.45106 | 0.50378 | 0.25151 | 50.75% | 49.07% | 50.93% | +0 | 3,916 |
| R11 relative LR | 1,898/3,916 | 48.47% | 48.84% | 0.46765 | 0.49414 | 0.25522 | 53.79% | 43.90% | 56.10% | -54 | 1,961 |
| R11 selected | 1,920/3,916 | 49.03% | 49.15% | 0.46000 | 0.49047 | 0.26054 | 50.75% | 47.56% | 52.44% | -32 | 1,961 |
| R10 existing LR | 1,939/3,916 | 49.51% | 48.21% | 0.42825 | 0.46627 | 0.34057 | 31.01% | 65.40% | 34.60% | -13 | 3,916 |
| training prior | 1,796/3,916 | 45.86% | 45.83% | 0.44310 | 0.45833 | 0.27027 | 45.44% | 46.23% | 53.77% | -156 | 3,916 |
| 5-session momentum | 1,905/3,916 | 48.65% | 48.30% | 0.45422 | 0.48381 | 0.25403 | 43.78% | 52.82% | 47.18% | -47 | 3,916 |
| 5-session reversion | 2,009/3,916 | 51.30% | 51.67% | 0.47079 | 0.51735 | 0.25138 | 56.50% | 46.84% | 53.16% | +57 | 3,916 |
| R8 second learner | 1,945/3,916 | 49.67% | 49.77% | 0.45818 | 0.50384 | 0.25293 | 51.08% | 48.46% | 51.54% | -7 | 3,916 |
| R8 equal weight | 1,930/3,916 | 49.28% | 49.43% | 0.45453 | 0.50102 | 0.25144 | 51.35% | 47.51% | 52.49% | -22 | 3,916 |
| 5-session path | 1,952/3,916 | 49.85% | 50.32% | 0.46123 | 0.50301 | 0.26778 | 56.61% | 44.04% | 55.96% | +0 | 3,916 |
| 10-session path | 1,860/3,916 | 47.50% | 48.55% | 0.45595 | 0.48919 | 0.26907 | 62.35% | 34.74% | 65.26% | -92 | 3,916 |
| 20-session path | 2,004/3,916 | 51.17% | 51.41% | 0.48137 | 0.52491 | 0.26482 | 54.45% | 48.36% | 51.64% | +52 | 3,916 |
| 60-session path | 1,997/3,916 | 51.00% | 50.41% | 0.46342 | 0.49389 | 0.25975 | 42.73% | 58.09% | 41.91% | +45 | 1,917 |
| 20-session mixed | 2,021/3,916 | 51.61% | 52.08% | 0.47229 | 0.52099 | 0.26679 | 58.26% | 45.89% | 54.11% | +69 | 3,916 |
| 20-session returns | 1,900/3,916 | 48.52% | 49.70% | 0.46034 | 0.49850 | 0.27322 | 65.28% | 34.12% | 65.88% | -52 | 3,916 |
| 20-session cross-ticker | 1,995/3,916 | 50.94% | 51.25% | 0.47996 | 0.52362 | 0.26590 | 55.28% | 47.22% | 52.78% | +43 | 3,916 |
| LR existing | 1,968/3,916 | 50.26% | 49.10% | 0.45085 | 0.47855 | 0.26008 | 33.89% | 64.31% | 35.69% | +16 | 1,917 |
| LR price | 1,935/3,916 | 49.41% | 48.24% | 0.44348 | 0.48077 | 0.26149 | 32.78% | 63.69% | 36.31% | -17 | 1,917 |
| LR analog summaries | 1,958/3,916 | 50.00% | 48.61% | 0.43914 | 0.47843 | 0.25374 | 30.29% | 66.92% | 33.08% | +6 | 1,917 |
| LR existing + price | 1,951/3,916 | 49.82% | 48.68% | 0.45069 | 0.48410 | 0.26235 | 33.67% | 63.69% | 36.31% | -1 | 1,917 |
| LR relative + price | 1,975/3,916 | 50.43% | 49.61% | 0.44951 | 0.48978 | 0.25907 | 38.75% | 60.47% | 39.53% | +23 | 1,917 |
| LR price + analog | 1,947/3,916 | 49.72% | 48.66% | 0.44970 | 0.48264 | 0.26104 | 34.72% | 62.60% | 37.40% | -5 | 1,917 |
| HistGradientBoosting price + analog | 2,000/3,916 | 51.07% | 50.55% | 0.47401 | 0.50881 | 0.25368 | 43.62% | 57.48% | 42.52% | +48 | 1,917 |
| Random Forest price + analog | 1,986/3,916 | 50.72% | 49.63% | 0.45141 | 0.49531 | 0.25259 | 35.38% | 63.88% | 36.12% | +34 | 1,917 |
| follow-up LR price + analog | 1,963/3,916 | 50.13% | 49.00% | 0.44987 | 0.48287 | 0.25944 | 34.16% | 63.83% | 36.17% | +11 | 1,917 |

### Fold populations and training libraries

| Fold | R8 training input dates | R8 train | Shared eligible train | Fold calendar | Evaluation | Learned direct | Libraries 5/10/20/60 | Purged train | Boundary excluded | Anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2022-03-02 to 2022-03-31 | 285 | 0 | 2022-04-18 to 2022-11-09 | 1,955 | 0 | 285/285/285/0 | 140 | 80 | 20 |
| 1 | 2022-03-02 to 2022-11-01 | 2,380 | 2,004 | 2022-11-17 to 2023-06-12 | 1,961 | 1,917 | 2380/2380/2380/2007 | 146 | 82 | 20 |

All 16 tickers were represented. The evaluation input dates run from 2022-04-18 to 2023-06-01. The sealed training slice has 4,680 labeled rows. Price windows cover 5 sessions 3,916/3,916, 10 sessions 3,916/3,916, 20 sessions 3,916/3,916, 60 sessions 3,808/3,916.

The bounded archive reconstruction excluded 84 immature label, 64 incomplete higher timeframe, 544 indicator warmup, 255 neutral cost band, 277 suspected discontinuity.

### Observed price motifs

| Motif | Rows | Up | Mean return | Median return | Up-majority months | Up-majority tickers |
| --- | --- | --- | --- | --- | --- | --- |
| fall continuation | 1,162 | 47.33% | -0.54% | -0.48% | 7/15 | 8/16 |
| rise pullback | 257 | 51.36% | -0.15% | 0.35% | 6/13 | 8/16 |
| sideways | 1,420 | 48.03% | -0.36% | -0.31% | 7/15 | 5/16 |
| rise continuation | 647 | 39.10% | -1.01% | -1.09% | 2/14 | 2/16 |
| fall rebound | 430 | 44.65% | -1.03% | -0.57% | 6/14 | 3/16 |

### Analog coverage and uncertainty

| Analog | Direct | Distinct library matches | Median K | Median distance | Median prior p10 / p90 | Observed up when score ≥.65 | Observed up when score ≤.35 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5-session path | 3,916 | 2,363 | 12.0 | 0.28407 | -4.82% / 2.84% | 41.59% (452) | 41.55% (828) |
| 10-session path | 3,916 | 2,327 | 12.0 | 0.39715 | -5.10% / 3.18% | 44.36% (523) | 47.92% (432) |
| 20-session path | 3,916 | 2,276 | 12.0 | 0.47746 | -4.90% / 2.61% | 48.62% (506) | 41.35% (769) |
| 60-session path | 1,917 | 1,811 | 12 | 0.51210 | -6.42% / 3.31% | 71.43% (14) | 46.35% (425) |
| 20-session returns | 3,916 | 2,375 | 12.0 | 0.93883 | -4.26% / 3.09% | 45.37% (778) | 40.56% (429) |
| 20-session mixed | 3,916 | 2,177 | 12.0 | 0.41034 | -4.41% / 2.88% | 46.15% (637) | 40.26% (780) |
| 20-session cross-ticker | 3,916 | 2,282 | 12.0 | 0.47887 | -4.82% / 2.63% | 48.90% (544) | 40.81% (762) |
