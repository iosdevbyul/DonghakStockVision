# R11.3 Historical Price Learning and Generalization

## Authorization and archive inventory

The available normalized key index covers **993 tickers, 1,160 observed dates and 1,099,255 ticker–date rows** from 2022-01-03 through 2026-10-01. The preceding metadata inventory found 1,914 absent combinations among 1,101,169 ticker–dates inside each listing's observed first-to-last span (0.17%). Ticker histories span 11 to 1,160 dates. The archive varies from one to 963 records per date. These are coverage diagnostics on retained keys. Suspension, delisting, lack of collection and individual listing dates cannot be distinguished from those gaps alone.

| Role checked using keys and existing manifests | Dates | Archive keys | R11.3 role |
|---|---:|---:|---|
| 2022-01-03 through 2023-06-30 | 369 | 347,662 | Training only within two independently pinned owners and fixed R8 evaluation folds |
| 2023-07-01 through 2023-07-31 | 21 | 19,960 | Existing boundary gap, no current training approval |
| 2023-08-01 through 2023-12-28 | 101 | 96,077 | Earlier calibration/exposed archive role |
| 2024-01-02 through 2024-06-28 | 121 | 114,393 | Original validation role |
| 2024-07-01 through 2025-06-30 | 241 | 230,357 | Sealed Final Test |
| 2025-07-01 through 2025-08-31 | 43 | 41,304 | Earlier evaluation warm-up role |
| 2025-09-01 through 2026-06-30 | 201 | 190,578 | Previously exposed historical development role |
| 2026-07-01 through 2026-09-30 | 62 | 57,991 | Protected Q3 |
| 2026-10-01 | 1 | 933 | One later archived date, no independently approved validation panel |

The two verified prior owners each authorize 16 training tickers over the common 369 dates. The eight previously omitted training tickers in the second owner enlarge R11.2's 24-ticker subset to all 32, from 8,856 to 11,808 observed OHLCV bars. The 16 evaluation tickers and the R8 price, input date, target date, sample ID, realized label and RF probabilities stay fixed. Both scale arms use the same features, trained algorithms and 32-ticker peer context; their comparison isolates additional labeled training observations. Calendar dates are unexpanded. All 11,808 approved OHLCV bars are unadjusted. Their retained collection receipts range from 2026-09-29 15:30:10 to 15:38:32 UTC, years after the input dates. Only eligible segments enter feature generation. Corporate-action history, historical constituents and true historical publication timestamps are not fully evidenced. Segment guards and the original 20-bps neutral policy remain in force. Present-day survival is not used to choose tickers; prior owner selection is retained, with its universe limitations.

### Additional approval needed

- **Ticker-only expansion.** Authorize the same 2022-01-03 through 2023-06-30 training dates for 68 additional point-in-time roster entries to reach the first 100-ticker arm. Freeze symbol selection before scoring. Use the existing evaluated 16 tickers and dates. There are 347,662 date/ticker keys in the period, and 36,900 is an upper bound on raw bars for 100 tickers. Require separately verified raw source, snapshot and dataset owners, constituent eligibility, publication and corporate-action handling. The existing pins bind only 32 training tickers. Approve further 300/500-symbol arms with their own eligible rosters and bounded processing budgets.
- **Longer training window.** For a separate exposed historical experiment, approve additional training dates from 2023-07-03 through 2023-12-28 for an explicitly pinned roster, and evaluation-only reuse of 2025-09-01 through 2026-06-30 on fixed eligible tickers. The proposal needs revised role authorization for the earlier calibration slice and a separately evidenced warm-up. Run both short and long training arms against the same later comparison rows. Neither proposed interval is unexposed. The later 201-date evaluation block alone cannot meet H20's 20 nonoverlap anchors.
- **Unexposed and H20 validation.** The existing source licenses and archived exposure map establish no separate eligible unexposed panel. An additional panel needs approved training and later validation roles, a prespecified frozen universe, receipt timing and at least 20 mutually disjoint complete H20 intervals after reserving warm-up and embargo. With the delayed H20 close contract, 440 observed dates is a minimum calendar-size planning estimate for 20 disjoint intervals before any exclusions. Dates after 2026-10-01 are not in the verified local archive. This request does not repurpose Original Validation, Final Test or Protected Q3.

## Registered research design

- Compare the same LR on the original 24 and expanded 32 training tickers. Test 84- and 154-session training windows and the full outer training window on the same data cutoffs. Features may use their causal lookback before the fitting window. Retain RF fallback and report joint direct rows. Identical training windows share the full-window forecast rather than creating another estimator.
- Compare global LR with a pooled ticker intercept shrunk toward the global prior by 40 training observations. Fix four of the 16 evaluation tickers by the original sorted roster and withhold their labels from the held-out fit. Their contemporaneous observed features can still contribute to common peer context. A ticker-only fit requires the existing training evidence minima, including 200 labeled rows and 20 dated nonoverlap anchors. At most two eligible ticker fits may run per fold.
- Restrict the same analog geometry to the current ticker, or the approved 16-, 24- and 32-ticker libraries. Use 12 equally weighted neighbors, with purged outcome intervals, archival availability and global interval nonoverlap. Those choices are fixed across scales.
- Compare zero, training mean, training median, historical analog, Ridge and Huber on the same all-return rows, including verified neutral returns. Regression scale variants use the same settings, earlier fit data and a disjoint interval calibration role. The zero forecast shares the 32-ticker empirical interval for coverage diagnostics. Return point performance and binary direction are separate.
- Use existing fold gates and paired comparisons, disjoint chronological blocks and per-ticker/month/regime summaries. The registered follow-up changes only LR class balancing when the 32-ticker model loses balanced accuracy or either direct class recall falls below 50%. The follow-up is exploratory because it observes the earlier exposed folds.

### Reproduction boundary

Use a new private study root and PIN directory with the immutable request fields `version`, `parent_root`, `parent_pin` and `parent_archive`. The parent archive is the extracted R11.2 `src` directory whose content hash matches its registered execution. The new request hash uses the repository's canonical digest. Keep each execution's source bundle and result separate.

```sh
dsv autonomous-research historical-scale-register --root "$STUDY" --pins-root "$PINS" --request "$REQUEST" --request-pin-file "$REQUEST_PIN"
dsv autonomous-research historical-scale-run --root "$STUDY" --plan-pin-file "$PINS/plan.pin"
dsv autonomous-research historical-scale-report --root "$STUDY" --plan-pin-file "$PINS/plan.pin" --source-root "$FROZEN_EXECUTION_SRC"
```

Registration and execution bind the two existing owners and their roles. Extending that scope requires new owner evidence and authorized roles. The replay command reads the frozen study without refitting or recording predictions.

## Results and decision

**Ticker count.** On the 2,029 joint direct H1 rows, 24- and 32-ticker LR both got 1,059 correct. The comparable H5 counts were 932 and 933 on 1,917 rows, with identical BA of 49.26% on that subset. Pooled H1 accuracy was 51.51% for both arms. Pooled H5 accuracy was 49.62% versus 49.64%, below RF's 49.85%. Coverage remained 2,029/3,112 for H1 and 1,917/3,916 for H5. Every first-fold direction forecast in these LR arms uses RF. The added tickers did not advance the first model's fit eligibility. The 32-ticker archive has 8,653 eligible binary H1 and 9,420 H5 labels, up from 6,413 and 7,015; temporal anchor counts stay at 110 and 47 over the source period.

**Training history length.** The 84-session H1 LR had the most correct directions among the new H1 comparisons at 1,649/3,112 (52.99% Accuracy, 52.48% BA, .51040 AP). It added 122 vs RF, seven vs R11.1 and 46 vs the full 32-ticker LR with the same forecast coverage. The 154-session arm was weaker than both the 84-session and full windows. H1's largest fold used 2,065 fitted labels in the 84-session arm, 3,896 at 154 and 4,765 in full. Balanced accuracy improved with the shorter window on the direct rows, while Brier (.25441) and upward recall (44.47%) still trailed RF (.25079 and 53.05%). The H1 majority reference had 1,655 correct and zero upward recall. No new model passed the fold gates throughout. In H5, the 84-session arm had only 12 nonoverlap anchors in the second fold and never fitted. The 154-session and full windows of the second fold used identical 4,043 eligible labels, 144 dates and 21 anchors. Their scores were identical. The first H5 fold had no multiscale training rows. These results give no H5 evidence for the effect of a longer eligible training window. Training-error gaps were not measured, so overfitting relief remains unverified.

**Ticker transfer, regimes and pooled effects.** With four fixed tickers' labels withheld, the no-label model got 230/478 H1 and 229/485 H5 correct on the joint direct rows. The global model trained with those tickers got 228/478 and 221/485. This tests transfer within an exposed date range, and the winning accuracy was still below 50%. The pooled ticker intercept added 15 H1 and 16 H5 correct on the joint direct rows. None of the individual ticker populations met the existing minimum training evidence. The size effect varied by regime. H1 gained seven on high-volatility rows and lost six on normal-volatility rows. H5 gained eight on high-volatility rows and lost seven on low-volatility rows. No stable improvement across regimes or time blocks was shown.

**Historical analog scale.** Expanding from a 24- to 32-ticker library reduced median distance from .3070 to .2925 on H1 and .3701 to .3526 on H5. It also reduced correct directions by 38 and 54. Median effective support stayed 12 on 12 separate dated outcomes. Ticker diversity increased from seven to eight for H1 and five to six for H5. Same-ticker H5 analog scored 1,963 directions correctly including fallback, below mean reversion's 2,009 and R11.1 mixed analog's 2,021. Larger search coverage, closer neighbors and more tickers did not translate to better direction or magnitude.

**Forecast magnitude.** H1 median and zero shared the lowest MAE of 1.456% across 3,628 all-return rows. H5 zero was best at 3.307% across 4,123 rows. Larger training populations lowered Huber MAE from 1.551% to 1.533% for H1 and from 3.683% to 3.637% for H5. Both remained above the best simple point baselines. 32-ticker Huber's empirical return intervals covered 79.33% H1 and 78.51% H5, with negative Pearson correlation at both horizons. H20 remains blocked at an upper bound of 17 full nonoverlap anchors under approved dates.

**Failure follow-up.** Class balancing after the initial low upward recall moved the new 32-ticker model from 1,603 to 1,614 H1 correct and 1,944 to 1,951 H5 correct. Upward recall rose from 46.53% to 54.43% H1 and from 36.43% to 43.67% H5. Downward recall declined. Brier moved from .25443 to .25481 H1 and from .26375 to .26063 H5. These shifts were measured on the same exposed folds; they did not pass the full existing gates.

**Research conclusion.** The 24→32 ticker effect was negligible on the matched panels. The shorter H1 fit found an internal gain with a probability and recall trade-off. The approved history does not establish the effect of one-to-three-year training expansion, independent ticker/time generalization, H20 performance or an R12 prospective candidate. RF Legacy remains the operating baseline.

## Execution, failures and custody

The successful worker generated 72 model–horizon readouts, including comparators and fallback views. There were 28 new estimator starts and completions (16 logistic, six Ridge and six Huber). One H5 fit duplicated the full feature-ready training population in the 154-session arm. Both produced the same checkpoint SHA and scores. The shipped code checks eligible features before making that fit, so a repeated study will reuse the full-window predictions. The frozen run and its fit count are preserved. Frozen forecasts tied to 20 distinct earlier model SHAs were carried forward, together with the archived mixed analog and naive references. The model-checkpoint fit cache was not adopted.

The first worker failed on an inconsistent target-date key in the anchor count before any fit. That journal and execution source remain separate. The corrected run completed without repeat training from the first run. The first and successful worker times were 45.09 and 153.34 seconds, totaling 198.43 seconds. The successful run recorded 18.01 seconds of fit/checkpoint time and 553.4 MiB peak worker RSS. Per-fit timings and model IDs are in the retained audit. Both workers confirmed Compute Lease release. The frozen successful execution source hash was `454b4af495e235c6daa8b3f39f2a4778c2a42da8922c0f2611c082f4609e42cd`.

The readback verifies the immutable ledger and 28 checkpoint receipts. Gemma calls, new KRX requests, prospective prediction recording, operational promotion and trading were zero. Final Test and Q3 remained sealed; inventory included only their date/ticker keys. Full local evidence includes model IDs, per-fold confusion matrices, paired date-block deltas, ticker/month/regime breakdowns and return quantiles.

## H5 matched directional evaluation

| Candidate or reference | Correct / total | Accuracy | BA | AP | AUC | Brier | MCC | Up recall | Down recall | FPR | Δ RF | Δ R11.1 | Δ R11.2 | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rf | 1,952/3,916 | 49.85% | 49.91% | 0.45106 | 0.50378 | 0.25151 | -0.0018 | 50.75% | 49.07% | 50.93% | +0 | -69 | -46 | 3916 |
| prior | 1,796/3,916 | 45.86% | 45.83% | 0.44310 | 0.45833 | 0.27027 | -0.0831 | 45.44% | 46.23% | 53.77% | -156 | -225 | -202 | 3916 |
| majority | 1,796/3,916 | 45.86% | 45.83% | 0.44310 | 0.45833 | 0.54137 | -0.0831 | 45.44% | 46.23% | 53.77% | -156 | -225 | -202 | 3916 |
| momentum | 1,905/3,916 | 48.65% | 48.30% | 0.45422 | 0.48381 | 0.25403 | -0.0340 | 43.78% | 52.82% | 47.18% | -47 | -116 | -93 | 3916 |
| reversion | 2,009/3,916 | 51.30% | 51.67% | 0.47079 | 0.51735 | 0.25138 | 0.0334 | 56.50% | 46.84% | 53.16% | +57 | -12 | +11 | 3916 |
| r11_relative | 1,898/3,916 | 48.47% | 48.84% | 0.46765 | 0.49414 | 0.25522 | -0.0232 | 53.79% | 43.90% | 56.10% | -54 | -123 | -100 | 1961 |
| lr_relative_price | 1,975/3,916 | 50.43% | 49.61% | 0.44951 | 0.48978 | 0.25907 | -0.0080 | 38.75% | 60.47% | 39.53% | +23 | -46 | -23 | 1917 |
| mixed20 | 2,021/3,916 | 51.61% | 52.08% | 0.47229 | 0.52099 | 0.26679 | 0.0418 | 58.26% | 45.89% | 54.11% | +69 | +0 | +23 | 3916 |
| hist_price_pattern | 2,000/3,916 | 51.07% | 50.55% | 0.47401 | 0.50881 | 0.25368 | 0.0110 | 43.62% | 57.48% | 42.52% | +48 | -21 | +2 | 1917 |
| multi16 | 1,998/3,916 | 51.02% | 50.70% | 0.47463 | 0.51100 | 0.25670 | 0.0140 | 46.49% | 54.91% | 45.09% | +46 | -23 | +0 | 1917 |
| multi24 | 1,954/3,916 | 49.90% | 49.34% | 0.46281 | 0.48963 | 0.25912 | -0.0134 | 41.96% | 56.72% | 43.28% | +2 | -67 | -44 | 1917 |
| original24 | 1,943/3,916 | 49.62% | 48.60% | 0.44449 | 0.47119 | 0.26506 | -0.0290 | 35.21% | 61.98% | 38.02% | -9 | -78 | -55 | 1917 |
| expanded32 | 1,944/3,916 | 49.64% | 48.71% | 0.44350 | 0.47473 | 0.26375 | -0.0266 | 36.43% | 60.99% | 39.01% | -8 | -77 | -54 | 1917 |
| short84 | 1,952/3,916 | 49.85% | 49.91% | 0.45106 | 0.50378 | 0.25151 | -0.0018 | 50.75% | 49.07% | 50.93% | +0 | -69 | -46 | 0 |
| short154 | 1,944/3,916 | 49.64% | 48.71% | 0.44350 | 0.47473 | 0.26375 | -0.0266 | 36.43% | 60.99% | 39.01% | -8 | -77 | -54 | 1917 |
| heldout | 1,954/3,916 | 49.90% | 49.57% | 0.44788 | 0.49435 | 0.25638 | -0.0087 | 45.22% | 53.92% | 46.08% | +2 | -67 | -44 | 485 |
| balanced32 | 1,951/3,916 | 49.82% | 49.39% | 0.45301 | 0.48742 | 0.26063 | -0.0123 | 43.67% | 55.10% | 44.90% | -1 | -70 | -47 | 1917 |
| pooled | 1,960/3,916 | 50.05% | 49.00% | 0.45361 | 0.48119 | 0.26262 | -0.0207 | 35.21% | 62.79% | 37.21% | +8 | -61 | -38 | 1917 |
| individual | 1,952/3,916 | 49.85% | 49.91% | 0.45106 | 0.50378 | 0.25151 | -0.0018 | 50.75% | 49.07% | 50.93% | +0 | -69 | -46 | 0 |
| analog_same | 1,963/3,916 | 50.13% | 50.52% | 0.46839 | 0.51011 | 0.26893 | 0.0105 | 55.72% | 45.33% | 54.67% | +11 | -58 | -35 | 3658 |
| analog16 | 1,956/3,916 | 49.95% | 50.37% | 0.46033 | 0.50842 | 0.26839 | 0.0074 | 55.89% | 44.85% | 55.15% | +4 | -65 | -42 | 3916 |
| analog24 | 1,947/3,916 | 49.72% | 50.29% | 0.46507 | 0.50995 | 0.26878 | 0.0059 | 57.82% | 42.76% | 57.24% | -5 | -74 | -51 | 3916 |
| analog32 | 1,893/3,916 | 48.34% | 49.08% | 0.45394 | 0.49096 | 0.27370 | -0.0186 | 58.87% | 39.30% | 60.70% | -59 | -128 | -105 | 3916 |

### Training sizes by fold

| Fold | Size arm | Training tickers | Training dates | Labels | Train anchors | Correct / total | Accuracy | BA | AP | Brier | Direct | Existing forecast alias |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | original24 | 0 | 0 | 0 | 0 | 978/1955 | 50.03% | 50.19% | 0.41284 | 0.25292 | 0 | — |
| 0 | expanded32 | 0 | 0 | 0 | 0 | 978/1955 | 50.03% | 50.19% | 0.41284 | 0.25292 | 0 | — |
| 0 | short84 | 0 | 0 | 0 | 0 | 978/1955 | 50.03% | 50.19% | 0.41284 | 0.25292 | 0 | expanded32 |
| 0 | short154 | 0 | 0 | 0 | 0 | 978/1955 | 50.03% | 50.19% | 0.41284 | 0.25292 | 0 | expanded32 |
| 0 | heldout | 0 | 0 | 0 | 0 | 978/1955 | 50.03% | 50.19% | 0.41284 | 0.25292 | 0 | — |
| 1 | original24 | 24 | 144 | 2974 | 21 | 965/1961 | 49.21% | 49.39% | 0.49122 | 0.27717 | 1917 | — |
| 1 | expanded32 | 32 | 144 | 4043 | 21 | 966/1961 | 49.26% | 49.43% | 0.49051 | 0.27456 | 1917 | — |
| 1 | short84 | 32 | 78 | 2285 | 12 | 974/1961 | 49.67% | 49.66% | 0.50391 | 0.25011 | 0 | — |
| 1 | short154 | 32 | 144 | 4043 | 21 | 966/1961 | 49.26% | 49.43% | 0.49051 | 0.27456 | 1917 | — |
| 1 | heldout | 28 | 144 | 3516 | 21 | 976/1961 | 49.77% | 49.83% | 0.50127 | 0.25982 | 485 | — |

### Joint direct evaluation

| Comparison | n | Before correct | After correct | Net correct | Before BA | After BA |
| --- | --- | --- | --- | --- | --- | --- |
| size_24_to_32 | 1917 | 932 | 933 | +1 | 49.26% | 49.26% |
| window_84_to_154 | 0 | — | — | — | — | — |
| window_154_to_full | 1917 | 933 | 933 | +0 | 49.26% | 49.26% |
| pooled | 1917 | 933 | 949 | +16 | 49.26% | 50.17% |
| after_failure | 1917 | 933 | 940 | +7 | 49.26% | 49.31% |
| analog_same_to_16 | 3658 | 1832 | 1837 | +5 | 50.44% | 50.51% |
| analog_16_to_24 | 3916 | 1956 | 1947 | -9 | 50.37% | 50.29% |
| analog_24_to_32 | 3916 | 1947 | 1893 | -54 | 50.29% | 49.08% |
| individual | 0 | — | — | — | — | — |
| heldout from seen to excluded | 485 | 221 | 229 | +8 | 46.69% | 48.53% |

### All-return evaluation

The all-return panel has 4,123 rows including 207 neutral outcomes. Asset and outcome identities match the archived prior study.

| Model | MAE | RMSE | Median AE | Sign agreement | Pearson | Spearman | Coverage | Width | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| zero | 3.31% | 4.71% | 2.29% | 1.94% | — | — | 76.74% | 9.95% | 4123 |
| train_mean24 | 3.42% | 4.84% | 2.41% | 45.19% | -0.1203 | -0.1069 | 76.98% | 10.02% | 4123 |
| train_median24 | 3.39% | 4.82% | 2.37% | 45.19% | -0.1203 | -0.1069 | 76.98% | 10.02% | 4123 |
| train_mean32 | 3.44% | 4.87% | 2.41% | 45.19% | -0.1203 | -0.1069 | 76.74% | 9.95% | 4123 |
| train_median32 | 3.43% | 4.86% | 2.38% | 45.19% | -0.1203 | -0.1069 | 76.74% | 9.95% | 4123 |
| analog_same | 3.58% | 5.07% | 2.54% | 47.85% | -0.0724 | -0.0312 | 65.44% | 8.79% | 3857 |
| analog16 | 3.53% | 4.93% | 2.56% | 48.82% | -0.0398 | -0.0265 | 63.72% | 8.16% | 4123 |
| analog24 | 3.54% | 4.97% | 2.51% | 49.07% | -0.0346 | -0.0181 | 63.52% | 8.23% | 4123 |
| analog32 | 3.58% | 5.02% | 2.54% | 47.80% | -0.0394 | -0.0367 | 63.91% | 8.31% | 4123 |
| ridge24 | 3.77% | 5.18% | 2.74% | 44.26% | -0.0919 | -0.0768 | 78.80% | 12.27% | 2034 |
| ridge32 | 3.69% | 5.11% | 2.66% | 45.11% | -0.0973 | -0.0894 | 78.27% | 11.77% | 2034 |
| huber24 | 3.68% | 5.09% | 2.66% | 44.58% | -0.0830 | -0.0647 | 79.07% | 11.98% | 2034 |
| huber32 | 3.64% | 5.06% | 2.62% | 45.16% | -0.0825 | -0.0765 | 78.51% | 11.78% | 2034 |

### Historical analog scale and neighbor diversity

| Library | Direct all-return rows | Median effective K | Median distance | Median matched tickers | Median matched dates |
| --- | --- | --- | --- | --- | --- |
| analog_same | 3857 | 12.00 | 0.6827 | 1 | 12 |
| analog16 | 4123 | 12.00 | 0.3872 | 5 | 12 |
| analog24 | 4123 | 12.00 | 0.3701 | 5 | 12 |
| analog32 | 4123 | 12.00 | 0.3526 | 6 | 12 |

## H1 matched directional evaluation

| Candidate or reference | Correct / total | Accuracy | BA | AP | AUC | Brier | MCC | Up recall | Down recall | FPR | Δ RF | Δ R11.1 | Δ R11.2 | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| rf | 1,527/3,112 | 49.07% | 49.31% | 0.46975 | 0.50216 | 0.25079 | -0.0139 | 53.05% | 45.56% | 54.44% | +0 | -115 | -76 | 3112 |
| prior | 1,655/3,112 | 53.18% | 50.00% | 0.46515 | 0.49602 | 0.24902 | — | 0.00% | 100.00% | 0.00% | +128 | +13 | +52 | 3112 |
| majority | 1,655/3,112 | 53.18% | 50.00% | 0.46819 | 0.50000 | 0.46819 | — | 0.00% | 100.00% | 0.00% | +128 | +13 | +52 | 3112 |
| momentum | 1,521/3,112 | 48.88% | 48.58% | 0.46106 | 0.48566 | 0.25361 | -0.0285 | 43.93% | 53.23% | 46.77% | -6 | -121 | -82 | 3112 |
| reversion | 1,594/3,112 | 51.22% | 51.40% | 0.47559 | 0.51435 | 0.25127 | 0.0279 | 54.15% | 48.64% | 51.36% | +67 | -48 | -9 | 3112 |
| r11_relative | 1,608/3,112 | 51.67% | 51.55% | 0.49708 | 0.53166 | 0.24949 | 0.0310 | 49.69% | 53.41% | 46.59% | +81 | -34 | +5 | 2065 |
| lr_relative_price | 1,642/3,112 | 52.76% | 52.16% | 0.49150 | 0.52911 | 0.25209 | 0.0439 | 42.62% | 61.69% | 38.31% | +115 | +0 | +39 | 2029 |
| mixed20 | 1,546/3,112 | 49.68% | 49.71% | 0.46523 | 0.49825 | 0.26324 | -0.0057 | 50.24% | 49.18% | 50.82% | +19 | -96 | -57 | 3112 |
| hist_price_pattern | 1,574/3,112 | 50.58% | 50.26% | 0.47795 | 0.51145 | 0.25187 | 0.0052 | 45.23% | 55.29% | 44.71% | +47 | -68 | -29 | 2029 |
| multi16 | 1,584/3,112 | 50.90% | 50.79% | 0.47422 | 0.51169 | 0.25883 | 0.0158 | 49.07% | 52.51% | 47.49% | +57 | -58 | -19 | 2029 |
| multi24 | 1,603/3,112 | 51.51% | 51.45% | 0.48029 | 0.52010 | 0.25565 | 0.0289 | 50.45% | 52.45% | 47.55% | +76 | -39 | +0 | 2029 |
| original24 | 1,603/3,112 | 51.51% | 51.29% | 0.47687 | 0.51907 | 0.25684 | 0.0259 | 47.91% | 54.68% | 45.32% | +76 | -39 | +0 | 2029 |
| expanded32 | 1,603/3,112 | 51.51% | 51.21% | 0.48108 | 0.52366 | 0.25443 | 0.0243 | 46.53% | 55.89% | 44.11% | +76 | -39 | +0 | 2029 |
| short84 | 1,649/3,112 | 52.99% | 52.48% | 0.51040 | 0.54843 | 0.25441 | 0.0502 | 44.47% | 60.48% | 39.52% | +122 | +7 | +46 | 2029 |
| short154 | 1,596/3,112 | 51.29% | 50.89% | 0.48009 | 0.51900 | 0.25534 | 0.0180 | 44.75% | 57.04% | 42.96% | +69 | -46 | -7 | 2029 |
| heldout | 1,526/3,112 | 49.04% | 49.08% | 0.46836 | 0.50010 | 0.25379 | -0.0185 | 49.69% | 48.46% | 51.54% | -1 | -116 | -77 | 478 |
| balanced32 | 1,614/3,112 | 51.86% | 52.02% | 0.48237 | 0.52525 | 0.25481 | 0.0403 | 54.43% | 49.61% | 50.39% | +87 | -28 | +11 | 2029 |
| pooled | 1,618/3,112 | 51.99% | 51.59% | 0.48470 | 0.52665 | 0.25410 | 0.0320 | 45.30% | 57.89% | 42.11% | +91 | -24 | +15 | 2029 |
| individual | 1,527/3,112 | 49.07% | 49.31% | 0.46975 | 0.50216 | 0.25079 | -0.0139 | 53.05% | 45.56% | 54.44% | +0 | -115 | -76 | 0 |
| analog_same | 1,555/3,112 | 49.97% | 50.01% | 0.46766 | 0.50295 | 0.26937 | 0.0003 | 50.72% | 49.31% | 50.69% | +28 | -87 | -48 | 3111 |
| analog16 | 1,552/3,112 | 49.87% | 49.60% | 0.45919 | 0.48911 | 0.26828 | -0.0080 | 45.37% | 53.84% | 46.16% | +25 | -90 | -51 | 3112 |
| analog24 | 1,530/3,112 | 49.16% | 49.04% | 0.45363 | 0.48224 | 0.27013 | -0.0192 | 47.08% | 51.00% | 49.00% | +3 | -112 | -73 | 3112 |
| analog32 | 1,492/3,112 | 47.94% | 47.97% | 0.45699 | 0.47565 | 0.26982 | -0.0404 | 48.46% | 47.49% | 52.51% | -35 | -150 | -111 | 3112 |

### Training sizes by fold

| Fold | Size arm | Training tickers | Training dates | Labels | Train anchors | Correct / total | Accuracy | BA | AP | Brier | Direct | Existing forecast alias |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | original24 | 21 | 27 | 449 | 9 | 523/1047 | 49.95% | 50.16% | 0.46795 | 0.25099 | 0 | — |
| 0 | expanded32 | 29 | 27 | 631 | 9 | 523/1047 | 49.95% | 50.16% | 0.46795 | 0.25099 | 0 | — |
| 0 | short84 | 29 | 27 | 631 | 9 | 523/1047 | 49.95% | 50.16% | 0.46795 | 0.25099 | 0 | expanded32 |
| 0 | short154 | 29 | 27 | 631 | 9 | 523/1047 | 49.95% | 50.16% | 0.46795 | 0.25099 | 0 | expanded32 |
| 0 | heldout | 25 | 27 | 544 | 9 | 523/1047 | 49.95% | 50.16% | 0.46795 | 0.25099 | 0 | — |
| 1 | original24 | 24 | 108 | 1981 | 36 | 533/1021 | 52.20% | 51.25% | 0.45403 | 0.26822 | 1000 | — |
| 1 | expanded32 | 32 | 108 | 2726 | 36 | 532/1021 | 52.11% | 50.92% | 0.46845 | 0.26054 | 1000 | — |
| 1 | short84 | 32 | 82 | 2120 | 28 | 540/1021 | 52.89% | 51.97% | 0.50248 | 0.25880 | 1000 | — |
| 1 | short154 | 32 | 108 | 2726 | 36 | 532/1021 | 52.11% | 50.92% | 0.46845 | 0.26054 | 1000 | expanded32 |
| 1 | heldout | 28 | 108 | 2363 | 36 | 492/1021 | 48.19% | 47.76% | 0.45829 | 0.25712 | 217 | — |
| 2 | original24 | 24 | 186 | 3521 | 62 | 547/1044 | 52.39% | 52.46% | 0.51779 | 0.25157 | 1029 | — |
| 2 | expanded32 | 32 | 186 | 4765 | 62 | 548/1044 | 52.49% | 52.54% | 0.50800 | 0.25190 | 1029 | — |
| 2 | short84 | 32 | 79 | 2065 | 27 | 586/1044 | 56.13% | 55.59% | 0.54598 | 0.25354 | 1029 | — |
| 2 | short154 | 32 | 149 | 3896 | 50 | 541/1044 | 51.82% | 51.68% | 0.50747 | 0.25461 | 1029 | — |
| 2 | heldout | 28 | 186 | 4185 | 62 | 511/1044 | 48.95% | 49.18% | 0.48282 | 0.25335 | 261 | — |

### Joint direct evaluation

| Comparison | n | Before correct | After correct | Net correct | Before BA | After BA |
| --- | --- | --- | --- | --- | --- | --- |
| size_24_to_32 | 2029 | 1059 | 1059 | +0 | 51.87% | 51.77% |
| window_84_to_154 | 2029 | 1105 | 1052 | -53 | 53.78% | 51.31% |
| window_154_to_full | 2029 | 1052 | 1059 | +7 | 51.31% | 51.77% |
| pooled | 2029 | 1059 | 1074 | +15 | 51.77% | 52.39% |
| after_failure | 2029 | 1059 | 1070 | +11 | 51.77% | 52.85% |
| analog_same_to_16 | 3111 | 1555 | 1552 | -3 | 50.03% | 49.62% |
| analog_16_to_24 | 3112 | 1552 | 1530 | -22 | 49.60% | 49.04% |
| analog_24_to_32 | 3112 | 1530 | 1492 | -38 | 49.04% | 47.97% |
| individual | 0 | — | — | — | — | — |
| heldout from seen to excluded | 478 | 228 | 230 | +2 | 47.70% | 48.12% |

### All-return evaluation

The all-return panel has 3,628 rows including 516 neutral outcomes. Asset and outcome identities match the archived prior study.

| Model | MAE | RMSE | Median AE | Sign agreement | Pearson | Spearman | Coverage | Width | Direct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| zero | 1.46% | 2.20% | 0.96% | 6.73% | — | — | 80.51% | 4.59% | 3628 |
| train_mean24 | 1.46% | 2.20% | 0.95% | 49.59% | -0.0212 | -0.0252 | 79.24% | 4.43% | 3628 |
| train_median24 | 1.46% | 2.20% | 0.96% | 6.73% | — | — | 79.24% | 4.43% | 3628 |
| train_mean32 | 1.46% | 2.20% | 0.95% | 49.59% | -0.0219 | -0.0252 | 80.51% | 4.59% | 3628 |
| train_median32 | 1.46% | 2.20% | 0.96% | 6.73% | — | — | 80.51% | 4.59% | 3628 |
| analog_same | 1.53% | 2.28% | 1.02% | 47.19% | -0.0016 | 0.0024 | 66.18% | 3.69% | 3627 |
| analog16 | 1.54% | 2.27% | 1.05% | 47.24% | 0.0162 | 0.0137 | 65.99% | 3.65% | 3628 |
| analog24 | 1.55% | 2.27% | 1.04% | 46.33% | 0.0095 | 0.0113 | 66.92% | 3.72% | 3628 |
| analog32 | 1.55% | 2.27% | 1.06% | 46.44% | -0.0034 | -0.0133 | 67.97% | 3.82% | 3628 |
| ridge24 | 1.57% | 2.30% | 1.08% | 46.64% | -0.0555 | -0.0666 | 78.36% | 4.71% | 2374 |
| ridge32 | 1.55% | 2.27% | 1.05% | 47.35% | -0.0395 | -0.0436 | 79.38% | 4.77% | 2374 |
| huber24 | 1.55% | 2.28% | 1.06% | 46.03% | -0.0444 | -0.0581 | 77.34% | 4.57% | 2374 |
| huber32 | 1.53% | 2.26% | 1.03% | 47.13% | -0.0244 | -0.0348 | 79.33% | 4.71% | 2374 |

### Historical analog scale and neighbor diversity

| Library | Direct all-return rows | Median effective K | Median distance | Median matched tickers | Median matched dates |
| --- | --- | --- | --- | --- | --- |
| analog_same | 3627 | 12.00 | 0.4849 | 1 | 12 |
| analog16 | 3628 | 12.00 | 0.3205 | 6.0 | 12.0 |
| analog24 | 3628 | 12.00 | 0.3070 | 7.0 | 12.0 |
| analog32 | 3628 | 12.00 | 0.2925 | 8.0 | 12.0 |
