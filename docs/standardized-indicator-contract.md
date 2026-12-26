# Versioned standard indicator calculation

The historical `causal_daily_closed_observed_periods_v2` feature vector is
immutable. Existing registered/fitted models continue to consume exactly the
same v2 values. Mixing new values with an old fitted checkpoint would invalidate
its lineage and inference.

The explicit `standard_vector(history, snapshot, as_of)` entry point implements
`causal_daily_closed_observed_periods_wilder_sma_seed_v3`. The existing causal
quality and collection-time checks still run. The 46 feature positions and
normalizations remain identical; eight values change:

- RSI14: close-price differences, initial average gains/losses over 14 changes,
  Wilder recurrence with alpha 1/14. Range 0–1 (multiply by 100 for chart points);
  both zero is neutral 0.5.
- ATR14: true range includes the previous closing price; Wilder average with
  a 14-range initial mean, divided by the latest closing price.
- EMA12/26 gaps and their distance: seed each EMA with its initial SMA and
  use alpha 2/(n+1).
- MACD, signal, histogram: subtract the aligned 12/26 EMAs; seed the signal
  EMA9 from the first nine valid MACD observations. Divide all three by last close.

All recurrences are explicitly bounded to the previous 35 observed bars, not an
assertion of exact parity with a chart initialized from a longer price history.
The prior first-price EMA seed is a valid distinct convention; it is not a
mathematical failure. SMA and normalized population-standard-deviation
Bollinger features are unchanged, as are other intentional custom transforms.

Formula references: [TA-Lib RSI](https://github.com/TA-Lib/ta-lib/blob/main/ta_codegen/input/rsi/rsi.md),
[TA-Lib ATR](https://github.com/TA-Lib/ta-lib/blob/main/ta_codegen/input/atr/atr.md).
No third-party code is copied.

This is a calculation contract, **not** a trained model, performance improvement,
or change to the current forecasting registration. Any use for fitting/inference
must bind the new version and use a matched feature pipeline; no active model
promotion, target change, or scheduler change is implied.

The existing R16 57-position signal path can now explicitly select
`r16_causal_signal_groups_wilder_sma_seed_v2` through
`predictive_signals.path(..., feature_version=...)` and
`signal_discovery_fit.frames(..., feature_version=...)`. The original default
path and pins are preserved, the 11 path/liquidity/peer values are unchanged,
and mixed feature-version peer panels are rejected. Newly fitted models and
their forecast artifacts must bind the selected feature version; an existing
v1 checkpoint is not a valid v2 model.
