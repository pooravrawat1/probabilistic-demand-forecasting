# Experiment protocol and run ledger

**Status:** Frozen and executed. The protocol below was fixed in
`artifacts/experiments/sel-cd5b7e11cb77/test_ready.json` (configuration hash
`a0c76b380657646338d25ff5630fe3c59221ccd7e87220b39976da60da31ca96`) before the
test split was read. Results are in [results.md](results.md).

## Frozen protocol

### Question and unit

At the end of local day *d*, predict the probability that client *c*'s daily
peak 15-minute load on day *d + 1* exceeds that client's frozen threshold. The
unit is a client-day. Only the 342 eligible clients are studied.

### Data

| Item | Value |
| --- | --- |
| Source | UCI Electricity Load Diagrams 2011–2014, DOI 10.24432/C58C86 |
| Source archive SHA-256 | `f6c4d0e0df12ecdb9ea008dd6eef3518adb52c559d04a9bac2e1b81dcfc8d4e1` |
| `client_day.parquet` SHA-256 | `baa713b08c678e48ae1956472712fea5d7842d371d27aa4c8582312326090679` |
| `labeled_days.parquet` SHA-256 | `f5e6b36588331ddd85b30d1b7c16d645a7d554192474f8959fd9750af525b813` |
| `modeling_examples.parquet` SHA-256 | `6daa98e01fc5388d88ecc6b0f3cbfa2c36210865caee9eba355342b5b5e209b1` |
| Day assignment | Interval-end timestamps; `00:00` belongs to the preceding day |
| Excluded dates | Eight daylight-saving transition dates |
| Eligibility | Sustained activation and at least 180 valid training days |

Rules and counts are in the [data audit](data_audit.md) and
[data dictionary](data_dictionary.md).

### Splits

| Split | Target dates | Examples | Spikes | Use |
| --- | --- | ---: | ---: | --- |
| Training | 2012-01-01 to 2013-12-31 | 240,674 | 22,807 | Fit thresholds, scales, baselines, models |
| Selection | 2014-01-01 to 2014-03-31 | 30,438 | 2,232 | Choose features and settings |
| Calibration | 2014-04-01 to 2014-06-30 | 31,122 | 1,435 | Decide whether to calibrate |
| Test | 2014-07-01 to 2014-12-31 | 62,586 | 6,408 | One final evaluation |

### Target

Each client's threshold is the nearest-rank 90th percentile
(k = ceil(0.9·n)) of its model-valid, post-activation training daily peaks.
The target is 1 when the target day's peak is strictly greater than the
threshold.

### Features

27 past-only features listed in `data/examples/feature_registry.csv` with
units, source fields, lookback, and latest permissible source date. Load
features are divided by the client's frozen threshold. Rolling features need
at least 12 valid days among the previous 14. Lag features fall back to the
most recent valid same-type day and carry a flag. Client identity is not a
feature.

### Methods

| Method | Definition | Frozen choice |
| --- | --- | --- |
| Client prevalence | Client's training spike rate | No settings |
| Weekly pattern | Client's training spike rate for the target weekday, shrunk toward the client's overall rate | Pseudo-count 10 |
| Logistic regression | Standardized features, one-hot weekday, L2 penalty | Feature set `all`, C = 1.0 |
| Histogram gradient boosting | scikit-learn `HistGradientBoostingClassifier`, 200 iterations | Feature set `all`, learning rate 0.1, 31 leaves, 200 samples per leaf, L2 = 1.0 |

Selection scored 8 logistic and 24 gradient-boosting configurations on the
selection split and kept the highest average precision per family
(`selection_log.csv`). Random seed 42.

### Calibration

Platt scaling was compared with raw probabilities on the calibration split
using five folds grouped by ISO week. The rule, stated in advance, was to use
calibration only if its out-of-fold Brier score was lower. It was not lower for
either model, so raw probabilities are primary.

### Metrics and alert rule

- Average precision: `sklearn.metrics.average_precision_score`.
- Brier score: mean squared difference between probability and outcome.
- Alert rule: rank all client-days in the split by descending probability,
  break ties by ascending `(client_id, target_date)`, and alert the top
  ceil(0.10·n).
- Alert precision and recall: computed on those alerts.
- Uncertainty: 1,000 bootstrap replicates that resample ISO calendar weeks,
  with shared draws across methods, seed 42, 95% percentile intervals.

### Controls

- `sign-off` checks the configuration hash and records the approver. It
  refuses a second sign-off.
- `evaluate-test` requires a signed-off configuration, verifies the hash and
  the examples checksum before reading test rows, writes to a staging
  directory, records checksums, makes the files read-only, and refuses to run
  if `final_test/` already exists.
- Nothing was retuned after the test. Later analysis is labeled post-test and
  written to a separate `interpretation/` directory; it verifies the final-test
  checksums and never rewrites them.

## Run ledger

Times are UTC. Artifacts are under ignored `artifacts/experiments/` unless
noted. Environment for all runs: Python 3.14.7, duckdb 1.5.6, numpy 2.5.4,
scikit-learn 1.9.1, matplotlib 3.11.2, macOS.

| # | Date | Command | Identifier | Code revision | Runtime | Outcome |
| ---: | --- | --- | --- | --- | ---: | --- |
| 1 | 2026-10-19 | `build-data` | `data/processed/manifest.json` | not recorded | 22 s | 51,894,720 readings, 540,570 client-days, 342 eligible clients; matches audit |
| 2 | 2026-11-04 | `build-labels` | `data/labels/labels_manifest.json` | not recorded | 0.4 s | 342 thresholds, 366,364 labeled days |
| 3 | 2026-11-12 | `build-examples` | `data/examples/examples_manifest.json` | not recorded | 3 s | 364,820 examples, 1,544 exclusions |
| 4 | 2026-11-18 | `run-baselines` | `exp-10fa28cb34bb` | `6469b24` | 24 s | Selection-split baselines |
| 5 | 2026-11-19 | `select-models` | `sel-cd5b7e11cb77` | `1d5b86c` | 82 s | 32 configurations scored; one winner per family |
| 6 | 2026-11-19 | `calibrate-models` | `sel-cd5b7e11cb77/test_ready.json` | `1d5b86c` (uncommitted changes) | 28 s | Raw probabilities kept; configuration frozen |
| 7 | 2026-11-23 | `sign-off --by "Poorav Rawat"` | configuration hash `a0c76b38…` | `2601391` | — | Signed off at 02:41 |
| 8 | 2026-11-23 | `evaluate-test` | `sel-cd5b7e11cb77/final_test/` | `2601391` (clean) | 286 s | **The final test.** Run once at 02:46; outputs read-only |
| 9 | 2026-11-23 | `interpret` | `sel-cd5b7e11cb77/interpretation/` | `8d0bf85` plus the regularity-difference addition | 53 s | Post-test analysis; final-test checksums verified |
| 10 | 2026-11-23 | `reproduce --compare-to` | `artifacts/clean-checkout/reproduction/`, `sel-094580f1cf50` | `8d0bf85` (clean clone) | 590 s | Reproduction: 49 checks, 0 mismatches |

Notes on the ledger:

- Runs 1–3 predate revision recording in the manifests; their inputs and
  outputs are identified by checksum instead.
- Run 6 was made with uncommitted changes to the working tree. Run 10 rebuilt
  the same configuration from committed code and obtained the same selected
  configurations and metrics.
- Run 9's directory is not immutable. It was regenerated when the
  irregular-minus-regular intervals were added. The final-test files were not
  touched.

### Selection-period results (run 5)

30,438 client-days, 2,232 spikes, 3,044 alerts.

| Method | Average precision | Brier | Alert precision | Alert recall |
| --- | ---: | ---: | ---: | ---: |
| Client prevalence | 0.0625 | 0.0687 | 0.0818 | 0.1116 |
| Weekly pattern | 0.1299 | 0.0673 | 0.1541 | 0.2101 |
| Logistic regression | 0.6318 | 0.0406 | 0.5135 | 0.7003 |
| Histogram gradient boosting | 0.6974 | 0.0363 | 0.5506 | 0.7509 |

### Clean-checkout reproduction (run 10)

A fresh clone of commit `8d0bf85` was given a new Python 3.14 environment,
downloaded the source archive from UCI, and ran

```sh
.venv/bin/demand-forecast reproduce --work-dir reproduction \
  --signed-by "Devin (reproduction of sel-cd5b7e11cb77)" \
  --compare-to <original>/artifacts/experiments/sel-cd5b7e11cb77
```

It finished in under 10 minutes and all 49 comparisons matched:

- Source archive, `client_day.parquet`, `labeled_days.parquet`, and
  `modeling_examples.parquet` checksums are identical.
- The same logistic and gradient-boosting configurations were selected.
- All test metrics match for every method. `test_metrics.csv`,
  `bootstrap_intervals.csv`, and `paired_differences.csv` are byte-identical
  to the originals, as are the post-test subgroup, cluster, importance,
  coefficient, and sensitivity tables.

Known differences that are expected:

- The selection identifier differs (`sel-094580f1cf50`) because it hashes the
  absolute paths of its inputs.
- `client_thresholds.parquet` and the manifests store timestamps, so their
  checksums differ between runs. The threshold values are covered by
  `labeled_days.parquet`.
- The reproduction's sign-off names the reproduction, not a new approval. It
  rescored the test split with the identical frozen protocol in a separate
  directory and did not alter the original final-test artifacts.
- The reproduction ran on the same machine and operating system as the
  original. Agreement on another platform has not been checked.
