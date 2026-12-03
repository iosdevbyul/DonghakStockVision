# R11.2 Multi-horizon Forecast Reliability

## Data and approval boundary

The locally held normalized archive has 1,099,255 rows, 993 tickers and 1,160 distinct dates from 2022-01-03 through 2026-10-01. The inventory used ticker and date keys only. Across each ticker's observed first-to-last span there are 1,914 missing ticker–date combinations out of 1,101,169 (0.17%), using the archive union calendar. Ticker history spans 11 to 1,160 rows. That coverage measure cannot distinguish suspension, listing and collection gaps. It also gives no claim about point-in-time availability or adjusted prices.

The two already pinned R3 training owners share the same 369 observed dates from 2022-01-03 through 2023-06-30. The original 16 tickers have 5,904 bars. Adding eight historically used R3 training tickers adds 2,952 bars. Both sets have complete key coverage on these observed dates. No new market dates enter training. The matched validation population remains the original 16 tickers and sealed R8 folds. Both LR training-size arms take the same 24-ticker peer feature context, isolating the effect of extra labeled training rows at fixed features. The added tickers are previously used training material.

The approved snapshots retain unadjusted price outcomes under the existing segment and discontinuity rules. Independent corporate-action coverage and historical publication availability remain unverified. The older R3 validation and later development roles, sealed Final Test and protected Q3 remained outside this study. The inventory did not establish a separately approved unexposed validation range. An approval for a new, explicitly pinned range must establish prior exposure, allowed tickers, source receipts, corporate-action handling, warm-up, embargo and sufficient date anchors before it can serve as an unexposed evaluation.

H20 remained blocked. Adding tickers leaves the calendar unchanged, with at most 17 complete nonoverlapping anchors before reserving training and embargo dates versus the existing minimum of 20. The frozen R8 comparator also has no H20 panel. No H20 fit or R12 prospective recording was performed.

## Preregistered comparison

- Single-period uses the 20-session window. Multi-period combines 5, 10, 20 and 60-session normalized path samples and the existing OHLCV summaries with short-versus-long slope and volatility interactions. Current cohort-relative ranks and breadth enter the analog geometry. Existing time and discontinuity checks apply before normalization.
- Compare 12-neighbor equal, inverse-distance and exponential weights, adaptive K up to 20, and same-trend exponential matching. The adaptive arm applies the registered radius and 180-calendar-day half-life. Scale uses chronology-filtered training searches and an earlier inner library when available. Outcome intervals must be complete before the query date, same-ticker matches must precede the input path, and selected outcome intervals may not overlap. Every neighbor retains its original archival label availability.
- Compare single-period LR and multi-period LR on 16 training tickers, and multi-period LR on 24. Retain RF, R11 relative LR, R11.1 relative+price LR, 20-day mixed analog, histogram boosting, training prior, majority, momentum and mean reversion on their matched samples.
- Use the original next-observed-close denominator and delayed target close. Direction metrics retain the original 20-bps neutral exclusion. The separate all-return population restores observed neutral returns from the same data and chronology. Analog estimates include expected/median return, empirical 10th/90th percentiles and smoothed up/down/neutral probabilities. Binary analog probabilities are conditional on non-neutral outcomes.
- The return baselines use the prior training mean and weighted analog outcomes. Ridge and the failure-driven Huber arm use a scaler fitted on the earlier 65% of training dates. A horizon-sized inner embargo separates fitting and calibration. An empirical interval uses later calibration residuals. These intervals have no guaranteed future coverage.
- Direction reliability compares effective-support shrinkage, a fixed-slope intercept fitted only on a purged inner panel, and an analog/Ridge return blend. Threshold .5 and the existing fold gates remain fixed. Selective coverage uses confidence ordering for descriptive risk only. Full-population metrics count RF fallback separately.
- The predeclared Huber follow-up requires at least 30 direct Ridge predictions on realized moves of magnitude at least 2% and higher tail than body MAE. Its selection sees the initial development folds. The follow-up uses those same exposed folds and remains exploratory.

## Findings

**H1 direction.** The 24-ticker multi-window LR made 1,603 of 3,112 correct (+76 vs RF, −39 vs R11.1 relative+price). Its BA was 51.45%, AP .48029 and Brier .25565. Its upward recall of 50.45% improved on R11.1's 42.62%, but remained below RF's 53.05%. The 16-ticker single-window LR had AP .49709 and Brier .25083, and passed one existing fold gate. The training majority made 1,655 correct while predicting down throughout. The retained R11.1 candidate remains ahead of the new directional models in correct predictions.

**H5 direction.** The 16-ticker multi-window LR made 1,998 of 3,916 correct (+46 vs RF, −23 vs R11.1 mixed analog and −11 vs simple mean reversion). Its BA was 50.70%, AP .47463 and Brier .25670. It used RF fallback for 1,999 rows, including the entire first fold. The matched H5 R11.1 mixed analog had 2,021 correct. No new H5 candidate passed the existing improvement gate.

**Window and cohort ablations.** On their common direct sample, comparing single- with multi-window equal-weight analogs changed correct predictions by +65/3,035 on H1 and −25/1,917 on H5. The same window comparison within 16-ticker LR changed results by −6/2,029 on H1 and +44/1,917 on H5. The eight added training tickers moved multi-window LR by +19/2,029 in H1 and −44/1,917 in H5. The effects vary with both horizon and estimator. Exponential weighting improved correct counts only marginally against equal weighting (+5 H1, +4 H5), and same-trend restriction lost 31 and 11. Adaptive distance and recency weighting reduced direct coverage to 2,624/3,112 and 1,494/3,916 without improving correct counts against fixed exponential weights.

**Reliability.** Effective-support shrinkage improved Brier over exponential analog from .26291 to .25367 on H1 and from .26289 to .25665 on H5. Both remained above RF (.25079/.25151). H1 upward recall declined from 37.82% to 32.19%; H5 fell from 37.53% to 34.11%. The inner intercept improved H5 Brier relative to the unadjusted analog but worsened H1 Brier. The reported interval widths and coverage vary by model and horizon. For example, analog interval coverage reached 67.92% on H1 and 69.49% on H5, below the nominal 80% quantile interval; the H5 Ridge interval covered 78.58% with width 11.98%, versus 76.98% at width 10.02% for the mean baseline. There were four learned inner intercepts. The highest-confidence H1 exponential quarter achieved 52.77% on 758 rows (24.36% of the full sample), compared with 47.89% RF on those rows. H5's selected quarter achieved 49.06% on 479 rows (12.23% coverage), below the analog's 49.92% on all its 1,917 direct rows. Farther matches had higher directional accuracy on these exposed folds. The distance relationship seen in R11.1 did not carry over to the new geometry.

**Return magnitude and failure follow-up.** On the full evaluation populations, the training-mean MAE was 1.458% H1 and 3.421% H5. Analog, Ridge and Huber all had higher MAE. Training-mean sign agreement was 49.59% H1 and 45.19% H5. Huber reached 47.55% and 45.40%, with negative pooled Pearson and Spearman correlations at both horizons. The analog overstated neutral likelihood on directly covered rows, at 19.43% versus 14.27% observed for H1, and 11.60% versus 5.75% for H5.

Initial direct Ridge MAE on large realized moves (at least 2%) was 3.716% across 497 H1 rows versus .951% on the other 1,877, and 4.971% across 1,006 H5 rows versus 1.949% on the other 1,028. Preregistered Huber refits improved pooled MAE from 1.554% to 1.539% on H1 and from 3.728% to 3.659% on H5. Huber beat Ridge on both applicable H1 folds and the one applicable H5 fold. The mean baseline still had lower MAE on all three direct folds. The exploratory fixed sigmoid transform of the return point (1% scale, .5 threshold) yields these matched non-neutral diagnostics. They are uncalibrated direction scores.

| Horizon | Return model | Joint direct correct / n | BA | AP | Brier | Up recall | Down recall |
|---|---|---:|---:|---:|---:|---:|---:|
| H1 | Ridge | 978/2,029 | 47.44% | .44398 | .28102 | 32.05% | 62.82% |
| H1 | Huber | 1,000/2,029 | 48.74% | .45061 | .27592 | 37.76% | 59.72% |
| H5 | Ridge | 937/1,917 | 48.97% | .49865 | .37548 | 45.16% | 52.78% |
| H5 | Huber | 948/1,917 | 49.49% | .49147 | .36140 | 48.01% | 50.96% |

**Decision.** The overall directional results did not exceed R11.1, and the magnitude estimators did not exceed the simple training mean. No new candidate met the existing improvement gate across all folds. Keep RF Legacy operational. Independent validation and PIT eligibility remain unestablished. The effect of adding new dates remains untested. Evidence for advancing R12 is insufficient. A later H20 study needs separately approved training and at least 20 nonoverlapping delayed target intervals after reserving warm-up and embargo time, along with same-population baseline forecasts.

## Actual execution and integrity

The 50 method–horizon readouts cover 42 direction and eight magnitude comparisons. There were 15 new model starts and completions (nine logits, three Ridge and three Huber), four separately recorded calibration intercepts and zero newly adopted fit-cache checkpoints. Fourteen distinct older model IDs supplied retained RF, R11 and R11.1 forecasts. The existing mixed analog forecast was reused too. Gemma requests, new KRX requests, future prediction recording, model promotion and trading were zero.

The worker ran 94.51 seconds, including 5.67 seconds in estimator fit/checkpoint receipts, with 471.1 MiB peak RSS and .29 seconds of compute queue wait. The lease release, model SHA checks and exact read-only report reproduction passed. Re-reading the report preserved the research database SHA. The execution source hash was `e341e57a0f51714466f82860157655e59db7f6161b67a8e3731758a8b87d1f3d`. Local retained evidence includes validated source lineage, fit and result IDs, fold metrics and threshold bins, matched corrections, date-block deltas, regime breakdown and return quantiles. No protected market payloads or checkpoints are included in the repository.

## H1 directional evaluation

| Model | Correct / n | Accuracy | BA | AP | AUC | Brier | MCC | Up recall | Down recall | FPR | Δ RF | Δ R11.1 | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rf | 1,527/3,112 | 49.07% | 49.31% | 0.46975 | 0.50216 | 0.25079 | -0.0139 | 53.05% | 45.56% | 54.44% | +0 | -115 | 3,112 |
| r11_relative | 1,608/3,112 | 51.67% | 51.55% | 0.49708 | 0.53166 | 0.24949 | 0.0310 | 49.69% | 53.41% | 46.59% | +81 | -34 | 2,065 |
| lr_relative_price | 1,642/3,112 | 52.76% | 52.16% | 0.49150 | 0.52911 | 0.25209 | 0.0439 | 42.62% | 61.69% | 38.31% | +115 | +0 | 2,029 |
| mixed20 | 1,546/3,112 | 49.68% | 49.71% | 0.46523 | 0.49825 | 0.26324 | -0.0057 | 50.24% | 49.18% | 50.82% | +19 | -96 | 3,112 |
| hist_price_pattern | 1,574/3,112 | 50.58% | 50.26% | 0.47795 | 0.51145 | 0.25187 | 0.0052 | 45.23% | 55.29% | 44.71% | +47 | -68 | 2,029 |
| prior | 1,655/3,112 | 53.18% | 50.00% | 0.46515 | 0.49602 | 0.24902 | — | 0.00% | 100.00% | 0.00% | +128 | +13 | 3,112 |
| momentum | 1,521/3,112 | 48.88% | 48.58% | 0.46106 | 0.48566 | 0.25361 | -0.0285 | 43.93% | 53.23% | 46.77% | -6 | -121 | 3,112 |
| reversion | 1,594/3,112 | 51.22% | 51.40% | 0.47559 | 0.51435 | 0.25127 | 0.0279 | 54.15% | 48.64% | 51.36% | +67 | -48 | 3,112 |
| majority | 1,655/3,112 | 53.18% | 50.00% | 0.46819 | 0.50000 | 0.46819 | — | 0.00% | 100.00% | 0.00% | +128 | +13 | 3,112 |
| single_equal | 1,515/3,112 | 48.68% | 48.56% | 0.45197 | 0.47654 | 0.27122 | -0.0288 | 46.60% | 50.51% | 49.49% | -12 | -127 | 3,112 |
| equal | 1,579/3,112 | 50.74% | 50.37% | 0.47532 | 0.50378 | 0.26288 | 0.0075 | 44.61% | 56.13% | 43.87% | +52 | -63 | 3,035 |
| inverse | 1,583/3,112 | 50.87% | 50.09% | 0.47646 | 0.50363 | 0.26292 | 0.0018 | 37.82% | 62.36% | 37.64% | +56 | -59 | 3,035 |
| exponential | 1,584/3,112 | 50.90% | 50.12% | 0.47644 | 0.50371 | 0.26291 | 0.0024 | 37.82% | 62.42% | 37.58% | +57 | -58 | 3,035 |
| adaptive_recent | 1,561/3,112 | 50.16% | 49.40% | 0.47305 | 0.50172 | 0.26081 | -0.0124 | 37.41% | 61.39% | 38.61% | +34 | -81 | 2,624 |
| same_trend | 1,553/3,112 | 49.90% | 49.09% | 0.46475 | 0.49137 | 0.26561 | -0.0187 | 36.38% | 61.81% | 38.19% | +26 | -89 | 3,035 |
| single16 | 1,591/3,112 | 51.12% | 51.21% | 0.49709 | 0.52560 | 0.25083 | 0.0242 | 52.57% | 49.85% | 50.15% | +64 | -51 | 2,065 |
| multi16 | 1,584/3,112 | 50.90% | 50.79% | 0.47422 | 0.51169 | 0.25883 | 0.0158 | 49.07% | 52.51% | 47.49% | +57 | -58 | 2,029 |
| multi24 | 1,603/3,112 | 51.51% | 51.45% | 0.48029 | 0.52010 | 0.25565 | 0.0289 | 50.45% | 52.45% | 47.55% | +76 | -39 | 2,029 |
| support_shrink | 1,594/3,112 | 51.22% | 50.08% | 0.47604 | 0.50336 | 0.25367 | 0.0018 | 32.19% | 67.98% | 32.02% | +67 | -48 | 3,035 |
| inner_intercept | 1,562/3,112 | 50.19% | 50.27% | 0.47725 | 0.50557 | 0.26469 | 0.0054 | 51.48% | 49.06% | 50.94% | +35 | -80 | 3,035 |
| return_blend | 1,565/3,112 | 50.29% | 49.76% | 0.46940 | 0.49832 | 0.25765 | -0.0049 | 41.39% | 58.13% | 41.87% | +38 | -77 | 2,029 |

### Common direct rows

| Ablation | n | Before correct | After correct | Change |
| --- | --- | --- | --- | --- |
| single_equal → equal | 3035 | 1474 | 1539 | +65 |
| equal → exponential | 3035 | 1539 | 1544 | +5 |
| exponential → same_trend | 3035 | 1544 | 1513 | -31 |
| single16 → multi16 | 2029 | 1046 | 1040 | -6 |
| multi16 → multi24 | 2029 | 1040 | 1059 | +19 |

### Fold sample accounting

| Fold | Start–end | Train 16 incl. neutral | Train 24 incl. neutral | Inner train | Inner calibration | Direction n | Return n | Anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2022-05-17–2022-09-08 | 701 | 1040 | 601 | 374 | 1047 | 1212 | 26 |
| 1 | 2022-09-14–2023-01-06 | 1955 | 2902 | 1728 | 1104 | 1021 | 1169 | 26 |
| 2 | 2023-01-10–2023-05-08 | 3124 | 4695 | 2950 | 1673 | 1044 | 1247 | 26 |

### All-return magnitude and empirical intervals

Total 3,628 observations, including 516 neutral outcomes. The full 24-ticker training archive has 7,554 usable returns including 1,141 neutral examples.

| Model | MAE | RMSE | Median AE | Sign agreement | Pearson | Spearman | Interval coverage | Width | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| return_mean | 1.46% | 2.20% | 0.95% | 49.59% | -0.0212 | -0.0252 | 79.24% | 4.43% | 3,628 |
| return_analog | 1.52% | 2.26% | 1.03% | 47.41% | -0.0057 | 0.0074 | 67.92% | 3.69% | 3,540 |
| ridge | 1.55% | 2.28% | 1.05% | 47.08% | -0.0337 | -0.0427 | 78.50% | 4.64% | 2,374 |
| huber | 1.54% | 2.27% | 1.03% | 47.55% | -0.0279 | -0.0322 | 77.65% | 4.55% | 2,374 |

### Exponential analog coverage and risk

| Selected rows | Overall coverage | Selected accuracy | RF on selected |
| --- | --- | --- | --- |
| 758 | 24.36% | 52.77% | 47.89% |
| 1517 | 48.75% | 51.55% | 48.91% |
| 2276 | 73.14% | 51.27% | 49.08% |
| 3035 | 97.53% | 50.87% | 49.00% |

## H5 directional evaluation

| Model | Correct / n | Accuracy | BA | AP | AUC | Brier | MCC | Up recall | Down recall | FPR | Δ RF | Δ R11.1 | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rf | 1,952/3,916 | 49.85% | 49.91% | 0.45106 | 0.50378 | 0.25151 | -0.0018 | 50.75% | 49.07% | 50.93% | +0 | -69 | 3,916 |
| r11_relative | 1,898/3,916 | 48.47% | 48.84% | 0.46765 | 0.49414 | 0.25522 | -0.0232 | 53.79% | 43.90% | 56.10% | -54 | -123 | 1,961 |
| lr_relative_price | 1,975/3,916 | 50.43% | 49.61% | 0.44951 | 0.48978 | 0.25907 | -0.0080 | 38.75% | 60.47% | 39.53% | +23 | -46 | 1,917 |
| mixed20 | 2,021/3,916 | 51.61% | 52.08% | 0.47229 | 0.52099 | 0.26679 | 0.0418 | 58.26% | 45.89% | 54.11% | +69 | +0 | 3,916 |
| hist_price_pattern | 2,000/3,916 | 51.07% | 50.55% | 0.47401 | 0.50881 | 0.25368 | 0.0110 | 43.62% | 57.48% | 42.52% | +48 | -21 | 1,917 |
| prior | 1,796/3,916 | 45.86% | 45.83% | 0.44310 | 0.45833 | 0.27027 | -0.0831 | 45.44% | 46.23% | 53.77% | -156 | -225 | 3,916 |
| momentum | 1,905/3,916 | 48.65% | 48.30% | 0.45422 | 0.48381 | 0.25403 | -0.0340 | 43.78% | 52.82% | 47.18% | -47 | -116 | 3,916 |
| reversion | 2,009/3,916 | 51.30% | 51.67% | 0.47079 | 0.51735 | 0.25138 | 0.0334 | 56.50% | 46.84% | 53.16% | +57 | -12 | 3,916 |
| majority | 1,796/3,916 | 45.86% | 45.83% | 0.44310 | 0.45833 | 0.54137 | -0.0831 | 45.44% | 46.23% | 53.77% | -156 | -225 | 3,916 |
| single_equal | 1,950/3,916 | 49.80% | 50.40% | 0.46338 | 0.50846 | 0.26925 | 0.0081 | 58.37% | 42.43% | 57.57% | -2 | -71 | 3,916 |
| equal | 1,964/3,916 | 50.15% | 49.46% | 0.45682 | 0.48444 | 0.26211 | -0.0109 | 40.41% | 58.52% | 41.48% | +12 | -57 | 1,917 |
| inverse | 1,969/3,916 | 50.28% | 49.38% | 0.45417 | 0.48275 | 0.26268 | -0.0128 | 37.48% | 61.27% | 38.73% | +17 | -52 | 1,917 |
| exponential | 1,968/3,916 | 50.26% | 49.36% | 0.45345 | 0.48258 | 0.26289 | -0.0132 | 37.53% | 61.18% | 38.82% | +16 | -53 | 1,917 |
| adaptive_recent | 1,949/3,916 | 49.77% | 49.24% | 0.45680 | 0.48005 | 0.26511 | -0.0153 | 42.29% | 56.19% | 43.81% | -3 | -72 | 1,494 |
| same_trend | 1,957/3,916 | 49.97% | 49.11% | 0.45159 | 0.47729 | 0.26529 | -0.0182 | 37.76% | 60.47% | 39.53% | +5 | -64 | 1,917 |
| single16 | 1,945/3,916 | 49.67% | 49.93% | 0.46732 | 0.50456 | 0.25584 | -0.0014 | 53.34% | 46.51% | 53.49% | -7 | -76 | 1,961 |
| multi16 | 1,998/3,916 | 51.02% | 50.70% | 0.47463 | 0.51100 | 0.25670 | 0.0140 | 46.49% | 54.91% | 45.09% | +46 | -23 | 1,917 |
| multi24 | 1,954/3,916 | 49.90% | 49.34% | 0.46281 | 0.48963 | 0.25912 | -0.0134 | 41.96% | 56.72% | 43.28% | +2 | -67 | 1,917 |
| support_shrink | 1,965/3,916 | 50.18% | 49.04% | 0.44470 | 0.48029 | 0.25665 | -0.0200 | 34.11% | 63.98% | 36.02% | +13 | -56 | 1,917 |
| inner_intercept | 1,961/3,916 | 50.08% | 49.58% | 0.46221 | 0.49236 | 0.26059 | -0.0084 | 43.12% | 56.05% | 43.95% | +9 | -60 | 1,917 |
| return_blend | 1,941/3,916 | 49.57% | 48.77% | 0.45203 | 0.47631 | 0.26416 | -0.0251 | 38.31% | 59.23% | 40.77% | -11 | -80 | 1,917 |

### Common direct rows

| Ablation | n | Before correct | After correct | Change |
| --- | --- | --- | --- | --- |
| single_equal → equal | 1917 | 978 | 953 | -25 |
| equal → exponential | 1917 | 953 | 957 | +4 |
| exponential → same_trend | 1917 | 957 | 946 | -11 |
| single16 → multi16 | 1917 | 943 | 987 | +44 |
| multi16 → multi24 | 1917 | 987 | 943 | -44 |

### Fold sample accounting

| Fold | Start–end | Train 16 incl. neutral | Train 24 incl. neutral | Inner train | Inner calibration | Direction n | Return n | Anchors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2022-04-18–2022-11-09 | 303 | 450 | 0 | 0 | 1955 | 2044 | 20 |
| 1 | 2022-11-17–2023-06-12 | 2499 | 3730 | 2074 | 1392 | 1961 | 2079 | 20 |

### All-return magnitude and empirical intervals

Total 4,123 observations, including 207 neutral outcomes. The full 24-ticker training archive has 7,438 usable returns including 423 neutral examples.

| Model | MAE | RMSE | Median AE | Sign agreement | Pearson | Spearman | Interval coverage | Width | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| return_mean | 3.42% | 4.84% | 2.41% | 45.19% | -0.1203 | -0.1069 | 76.98% | 10.02% | 4,123 |
| return_analog | 3.60% | 5.01% | 2.63% | 44.24% | -0.1029 | -0.1042 | 69.49% | 9.21% | 2,034 |
| ridge | 3.73% | 5.15% | 2.69% | 45.14% | -0.0803 | -0.0556 | 78.58% | 11.98% | 2,034 |
| huber | 3.66% | 5.07% | 2.66% | 45.40% | -0.0749 | -0.0517 | 78.92% | 11.76% | 2,034 |

### Exponential analog coverage and risk

| Selected rows | Overall coverage | Selected accuracy | RF on selected |
| --- | --- | --- | --- |
| 479 | 12.23% | 49.06% | 49.27% |
| 958 | 24.46% | 49.27% | 48.64% |
| 1437 | 36.70% | 49.13% | 48.02% |
| 1917 | 48.95% | 49.92% | 49.09% |
