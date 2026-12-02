# R11 Adaptive Research Agent

## Question and comparison

Does access to verified R8–R10 advice improve the candidates Gemma chooses under a fixed research budget? Each horizon allocates four slots to Control and four to Experience. Both groups use the same pinned local Gemma configuration, twelve logistic-regression candidates, chronological folds, and feedback from their own earlier R11 trials. Experience also receives the restored advisory. Groups alternate execution order by step. Candidate responses carry a reason and a testable hypothesis from a closed schema, plus a short reference validated against the actual prior experiment or advisory ID.

The evaluation reuses 3,112 H1 and 3,916 H5 retained R8 chronological observations. Each completed trial binds its comparisons to the same sample IDs, labels, prices and RF Legacy probabilities. Peer features use same-session observations and are available at the retrospective run time. Original PIT qualification remains false. R11 is a historical study of selection behaviour on previously exposed observations. Independent forecasting performance and the general effect of advice remain unverified.

## Evaluation registered before execution

The candidate ranking first maximizes the number of folds with both balanced accuracy and AP at least as high as the matched RF baseline. Ties use pooled balanced accuracy, pooled AP, then candidate ID. The existing internal evaluation gate is reported separately. Predictions use a fixed 0.5 threshold. Model coverage is reported because RF-only folds can meet the relative nonregression criterion by equality.

A new fit is counted by attempt, fold and regime. Each arm fits its candidates independently. A matching model SHA alone conveys no fit attribution. The R10 comparison matches solver settings, regularization, features, training population and horizon. A specialist that reproduces an R10 fit can still make different predictions when the combination differs. An insufficient subgroup uses the retained RF score.

## Execution and recovery

The sealed R10 advisory, source digests and execution code hash are bound to each plan. Durable slot and worker records prevent duplicate inference and fit starts. A stored accepted response can launch its worker after an interruption before worker start. An interrupted inference or worker with an unverified outcome is reported as blocked. A released worker that fails remains in the log, and remaining slots keep their original budget. Read-only reporting uses one consistent ledger snapshot and verifies every checkpoint digest. A receipt still in flight appears unverified in that snapshot. Recheck the runner result after the slot ends.

RF Legacy remained in place. Final Test and protected Q3 remained sealed. The runner uses its local compute coordinator and historical data only. Prospective predictions, operational model registration, data collection, external providers and trading are outside this study. General R5–R7 Experiment Memory remains outside the adaptive input.

## H1 findings

Both arms explored the same four settings, changing only the order of the first two. Experience picked relative-only C=1.0 first after citing the retained relative-feature advisory, correcting a net 79 more directions than RF. Control started with C=10.0 and corrected a net 78 more. The next Control trial matched the earlier Experience candidate. Both reached the same final selection, relative-only C=0.1, on the third trial.

That selection corrected 482 RF errors and introduced 401 errors on previously correct rows, for a net gain of 81 of 3,112. Fold 0 used RF on all 1,047 rows. The gains were +25 of 1,021 and +56 of 1,044 on the two folds where the new model applied. Pooled FPR fell by 7.85 percentage points and upward recall fell by 3.36 percentage points. In fold 1 upward recall fell by 15.51 points. Neither arm found a candidate that passed the existing internal improvement gate on every fold.

Control’s four hypotheses required both lower FPR and preserved upward recall. None met both requirements. Experience’s four hypotheses targeted higher pooled balanced accuracy and all met that narrower criterion. The different hypothesis targets do not imply a difference in final model quality. Both arms used 12 fits. Experience spent more Gemma inference time for the same final model. Exact R10 settings account for eight fits per arm. The C=1.0 specialist retested R10 component fits with a different prediction combination.

## H5 findings

The first three candidates again consisted of the same relative-only settings in both arms. At the first step Experience lost 54 correct directions relative to RF and Control lost 56. Each then tested the other arm's first candidate. On the fourth trial, Control moved to specialist C=10.0 and Experience to specialist C=1.0. Both improved on their earlier choices, and both trailed RF. Control's selected candidate corrected 439 RF errors and introduced 471 for a net loss of 32. Experience corrected 441 and introduced 476 for a net loss of 35. The only modeled fold contained 1,961 rows. The remaining 1,955 rows used RF.

The H5 finalists improved pooled AP while accuracy, balanced accuracy, AUC and Brier moved against RF. Both had higher FPR and lower downward recall. The only modeled fold of either finalist also regressed on AP and failed the existing internal gate. All eight H5 hypotheses failed their registered metric conditions. Experience retested four exact R10 fit settings. Control retested one.

## Research decision

Both horizons showed a small first-step advantage for Experience on the matched historical rows. By the second trial either group had found those same settings. H1 finished tied, and H5 finished three correct directions behind Control. Experience consumed more Gemma inference time on both horizons with equal fit counts. The study provides no evidence of an efficiency advantage at the full four-slot budget. Both arms fed measured R11 results into later prompts and selected real prior IDs. Those references establish which evidence each response cited. A causal learning effect remains unverified.

Keep RF Legacy as the operational baseline. H1's observed gain warrants a descriptive record, with upward recall and temporal stability as the limitations. H5 regressed in directional accuracy and probability quality. The evidence is insufficient to advance R12 independent future validation.

The execution code was frozen before inference. Its implementation hash is `0b6615b89f457857475466e4a5487b876e987914f2e5723c8e7a743047427ea6`, based on the starting R11 revision `093d79fab255bfdd8f62e2c2109715d3ed2e9726`. The private output contains the sealed plans, fit receipts, verified checkpoint hashes and chronological decision trace. The repository records aggregate findings.


## Completed execution and audit

The historical input dates were 2022-05-17 to 2023-05-03 for H1 and 2022-04-18 to 2023-06-01 for H5. Both arms used the same verified rows at each horizon, down to the price, label and retained RF probability. All 16 candidate experiments completed. The 36 fit starts produced 36 verified checkpoints, including 21 fits whose settings and training populations exactly matched R10. Checkpoint reuse was zero.

The audit reconstructed and matched 16 prompt digests and checked the archives in both sealed plans. All 16 compute leases confirmed release. Wall time from the first inference record to the final worker receipt was 699.57 seconds. Summed Gemma inference time was 325.31 seconds, fit and checkpoint time was 37.48 seconds, lease wait was 3.15 seconds, and worker wall time was 343.66 seconds. Worker time includes source verification, feature generation, evaluation and artifact writes.

This run recorded zero new KRX requests, prospective predictions or operational registry actions. The required safeguards remained in effect.

## Execution counts and resource use

| H | Arm | Completed / requested | Failed | Fit starts / completions | Reuse | Gemma accepted / attempted | Gemma s | Fit s | Lease wait s | Worker s | Max worker RSS MiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| H1 | control | 4/4 | 0 | 12/12 | 0 | 4/4 | 81.23 | 10.04 | 0.60 | 85.18 | 249.8 |
| H1 | experience | 4/4 | 0 | 12/12 | 0 | 4/4 | 89.50 | 9.99 | 0.87 | 84.33 | 291.9 |
| H5 | control | 4/4 | 0 | 6/6 | 0 | 4/4 | 59.10 | 8.57 | 0.85 | 88.16 | 293.1 |
| H5 | experience | 4/4 | 0 | 6/6 | 0 | 4/4 | 95.48 | 8.88 | 0.83 | 85.98 | 291.6 |

## Highest-ranked candidates and matched RF

| H | Arm | Candidate | Correct / total | Incorrect | Accuracy | BA | AP | AUC | Brier | Up recall | Down recall | FPR | Δ correct vs RF | BA/AP nonregressing folds | Internal gate passes |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| H1 | RF | RF Legacy | 1527/3112 | 1585 | 0.49068 | 0.49307 | 0.46975 | 0.50216 | 0.25079 | 0.53054 | 0.45559 | 0.54441 | 0 | — | — |
| H1 | control | relative_only-c0.1 | 1608/3112 | 1504 | 0.51671 | 0.51553 | 0.49708 | 0.53166 | 0.24949 | 0.49691 | 0.53414 | 0.46586 | +81 | 3/3 | 2/3 |
| H1 | experience | relative_only-c0.1 | 1608/3112 | 1504 | 0.51671 | 0.51553 | 0.49708 | 0.53166 | 0.24949 | 0.49691 | 0.53414 | 0.46586 | +81 | 3/3 | 2/3 |
| H5 | RF | RF Legacy | 1952/3916 | 1964 | 0.49847 | 0.49910 | 0.45106 | 0.50378 | 0.25151 | 0.50746 | 0.49075 | 0.50925 | 0 | — | — |
| H5 | control | specialist-c10.0 | 1920/3916 | 1996 | 0.49030 | 0.49151 | 0.46000 | 0.49047 | 0.26054 | 0.50746 | 0.47556 | 0.52444 | -32 | 1/2 | 0/2 |
| H5 | experience | specialist-c1.0 | 1917/3916 | 1999 | 0.48953 | 0.49072 | 0.45964 | 0.49037 | 0.26022 | 0.50636 | 0.47508 | 0.52492 | -35 | 1/2 | 0/2 |

## Metric maxima within the tested candidates

| H | Arm | Max Accuracy | Max BA | Max AP |
|---|---|---|---|---|
| H1 | control | 0.51671 (relative_only-c0.1) | 0.51553 (relative_only-c0.1) | 0.49728 (relative_only-c1.0) |
| H1 | experience | 0.51671 (relative_only-c0.1) | 0.51553 (relative_only-c0.1) | 0.49728 (relative_only-c1.0) |
| H5 | control | 0.49030 (specialist-c10.0) | 0.49151 (specialist-c10.0) | 0.46771 (relative_only-c10.0) |
| H5 | experience | 0.48953 (specialist-c1.0) | 0.49072 (specialist-c1.0) | 0.46771 (relative_only-c10.0) |

## Chronological candidate record

| H | Arm | Step | Candidate | Evidence | Hypothesis | Correct change | Nonregressing folds | New model / rows | Hypothesis supported |
|---|---|---:|---|---|---|---:|---:|---:|---|
| H1 | control | 1 | relative_only-c10.0 | catalog | fewer_false_positives | +78 | 3/3 | 2065/3112 | False |
| H1 | control | 2 | relative_only-c1.0 | prior_1 | fewer_false_positives | +79 | 3/3 | 2065/3112 | False |
| H1 | control | 3 | relative_only-c0.1 | prior_1 | fewer_false_positives | +81 | 3/3 | 2065/3112 | False |
| H1 | control | 4 | specialist-c1.0 | prior_2 | fewer_false_positives | +51 | 2/3 | 2065/3112 | False |
| H1 | experience | 1 | relative_only-c1.0 | advice_2 | higher_ba | +79 | 3/3 | 2065/3112 | True |
| H1 | experience | 2 | relative_only-c10.0 | advice_2 | higher_ba | +78 | 3/3 | 2065/3112 | True |
| H1 | experience | 3 | relative_only-c0.1 | prior_1 | higher_ba | +81 | 3/3 | 2065/3112 | True |
| H1 | experience | 4 | specialist-c1.0 | prior_2 | higher_ba | +51 | 2/3 | 2065/3112 | True |
| H5 | control | 1 | relative_only-c10.0 | catalog | fewer_false_positives | -56 | 1/2 | 1961/3916 | False |
| H5 | control | 2 | relative_only-c1.0 | prior_1 | fewer_false_positives | -54 | 1/2 | 1961/3916 | False |
| H5 | control | 3 | relative_only-c0.1 | prior_1 | fewer_false_positives | -55 | 1/2 | 1961/3916 | False |
| H5 | control | 4 | specialist-c10.0 | prior_1 | fewer_false_positives | -32 | 1/2 | 1961/3916 | False |
| H5 | experience | 1 | relative_only-c1.0 | advice_2 | higher_ba | -54 | 1/2 | 1961/3916 | False |
| H5 | experience | 2 | relative_only-c10.0 | advice_2 | higher_ba | -56 | 1/2 | 1961/3916 | False |
| H5 | experience | 3 | relative_only-c0.1 | prior_1 | higher_ba | -55 | 1/2 | 1961/3916 | False |
| H5 | experience | 4 | specialist-c1.0 | prior_2 | higher_ba | -35 | 1/2 | 1961/3916 | False |
