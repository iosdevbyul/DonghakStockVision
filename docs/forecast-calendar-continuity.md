# Forecast calendar continuity

The collection grant and forecast calendar have different purposes. The collection
policy authorizes source requests only for its approved dates. A forecast request
also needs verified future trading sessions to calculate its entry date and full
outcome horizon. Do not extend collection authorization simply to make a forecast
calendar complete.

The rolling R12 forecast template may list separately pinned official calendar
months beyond the current collection policy. The scheduler combines those
months with the active collection calendar (bounded to the existing rolling
six-month window), and the original normalized calendar hashes are verified.

A `direction_shadow_request_v3` may additionally contain:

```json
"calendar_closures": {
  "document": "/absolute/private/reviewed-closures.json",
  "pin_file": "/absolute/independent/pins/closures.pin"
}
```

These reference the existing `reviewed_cash_market_closures_v1` evidence
contract used by prospective validation. Only reviewed official-source closure
dates are applied. Evidence outside the selected calendar range cannot add
dates to it; a missing date inside the range, bad pin, unapproved source or
incorrect hash fails closed. The semantic forecast calendar pin covers the
corrected session states in the forecast horizon; previously recorded forecasts
are not rewritten.

## Operator validation and rollout

1. Prepare the forecast template and its independent pin in a separate private
   review location. Retain existing historical calendar references and add
   verified future months and the reviewed closure reference.
2. Verify month-end and year-end dates using the existing R12 preflight, including
   holiday and next-trading-session alignment for H1 and H5. Verify matching
   input availability. Do not relax missing input or collection restrictions.
3. After operator review, deploy the tested runtime and template/pin together.
   Ensure both current and next collection scheduler configurations use the
   reviewed forecast template. Verify a real prediction was recorded; calendar
   preflight success alone does not establish prediction generation or accuracy.
4. Review new official calendar months before the available forecast horizon
   expires. Do not infer holidays or automatically extend collection grants.

This change does not alter price retrieval, model inputs, targets, training,
scoring, execution authorization or registered model identities.
