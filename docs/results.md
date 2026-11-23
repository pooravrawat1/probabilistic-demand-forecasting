# Results

**Status:** Final. The test split was scored once, on 2026-11-23 UTC, under
selection `sel-cd5b7e11cb77` after sign-off by Poorav Rawat. The protocol and
run ledger are in [experiment.md](experiment.md). Everything under
"Post-test analysis" was produced after the test results were seen and is
descriptive; it did not change any model, threshold, or metric.

Numbers come from the ignored local directory
`artifacts/experiments/sel-cd5b7e11cb77/` (`final_test/` and
`interpretation/`). Figures are copied to [figures/](figures/).

## Final test (July–December 2014)

62,586 client-days from 342 clients; 6,408 spikes (prevalence 10.24%). The
alert budget is the highest-risk 10% of client-days: 6,259 alerts per method.
All four methods were scored on identical client-day keys. Raw probabilities
are primary for both fitted models, as frozen before the test.

| Method | Average precision | Brier score | Alert precision | Alert recall | True positives in alerts | Ties at cutoff (alerted) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Client prevalence | 0.1195 | 0.0919 | 0.1741 | 0.1701 | 1,090 | 183 (37) |
| Weekly pattern | 0.1447 | 0.0908 | 0.1786 | 0.1745 | 1,118 | 25 (7) |
| Logistic regression | 0.6769 | 0.0528 | 0.6332 | 0.6184 | 3,963 | 1 (1) |
| Histogram gradient boosting (HGB) | 0.7225 | 0.0485 | 0.6642 | 0.6487 | 4,157 | 1 (1) |

A method that ranks at random has average precision near the prevalence
(0.102). Ties at the cutoff are resolved by ascending `(client_id,
target_date)`; they matter only for the two baselines.

### Uncertainty

Intervals are 95% percentile intervals from 1,000 bootstrap replicates that
resample ISO calendar weeks (27 blocks) with the same draws for every method
(seed 42). They describe variation over weeks for these 342 clients, not
sampling of new clients.

| Method | Average precision | Brier score | Alert precision | Alert recall |
| --- | --- | --- | --- | --- |
| Client prevalence | [0.095, 0.148] | [0.077, 0.106] | [0.143, 0.208] | [0.150, 0.189] |
| Weekly pattern | [0.126, 0.163] | [0.076, 0.105] | [0.156, 0.199] | [0.158, 0.194] |
| Logistic regression | [0.654, 0.699] | [0.044, 0.061] | [0.567, 0.682] | [0.564, 0.678] |
| HGB | [0.702, 0.743] | [0.040, 0.057] | [0.600, 0.717] | [0.589, 0.719] |

Paired differences (first minus second):

| Pair | Average precision | Brier score | Alert precision | Alert recall |
| --- | --- | --- | --- | --- |
| HGB − logistic | +0.046 [0.034, 0.058] | −0.0043 [−0.0054, −0.0033] | +0.031 [0.020, 0.044] | +0.030 [0.019, 0.047] |
| HGB − weekly pattern | +0.578 [0.553, 0.601] | −0.042 [−0.049, −0.036] | +0.486 [0.441, 0.527] | +0.474 [0.426, 0.531] |
| Logistic − weekly pattern | +0.532 [0.511, 0.553] | −0.038 [−0.045, −0.032] | +0.455 [0.406, 0.490] | +0.444 [0.401, 0.489] |
| Weekly pattern − client prevalence | +0.025 [0.008, 0.043] | −0.0011 [−0.0013, −0.0008] | +0.004 [−0.024, 0.034] | +0.004 [−0.022, 0.035] |

### Figures

- [Precision–recall curves](figures/pr_curves.png)
- [Reliability (calibration) curves](figures/reliability.png)
- [Spike prevalence over time](figures/prevalence_over_time.png)
- [Method comparison with intervals](figures/model_comparison.png)

## Answers to the research questions

**Primary: does recent consumption predict next-day spikes better than
historical and weekly-pattern baselines?** Yes, for clients observed in
training. Both models that use recent consumption beat both baselines on every
primary metric, and every paired interval against the weekly-pattern baseline
excludes zero. HGB places 4,157 spikes in its 6,259 alerts where the weekly
pattern places 1,118. HGB is also better than logistic regression on all four
metrics, by a much smaller margin (average precision +0.046).

The weekly pattern improves on client prevalence in average precision and
Brier score, but not detectably in alert precision or recall (intervals include
zero).

**Secondary: does performance differ between clients with regular and
irregular use?** Yes, but not in one direction. See
[Regular and irregular clients](#regular-and-irregular-clients): the models
rank spikes better for irregular clients and their probabilities are less
accurate for them. The grouping was defined after the test, so this is
descriptive.

## Post-test analysis

Produced by `demand-forecast interpret`. It reads the frozen predictions and
verifies the final-test checksums before and after; it refits nothing. Groups
use training-period data only.

### Client clusters

Clients were clustered with k-means on each client's mean training-period
time-of-day profile (96 intervals) divided by its own mean. The rule, written
before looking at any subgroup result, picks the candidate k with the highest
silhouette. Stability is the adjusted Rand index (ARI) between the full fit and
200 refits on clients resampled with replacement.

| k | Silhouette | Mean ARI | 5th-percentile ARI | Smallest cluster | Chosen |
| ---: | ---: | ---: | ---: | ---: | --- |
| 3 | 0.403 | 0.922 | 0.718 | 35 | |
| 4 | 0.410 | 0.964 | 0.885 | 4 | |
| 5 | 0.416 | 0.914 | 0.865 | 1 | |
| 6 | 0.426 | 0.851 | 0.562 | 1 | yes |

The silhouette values are close and k = 6 is the least stable candidate, so the
cluster count is weakly determined. The rule was not changed after seeing this.
Clusters 4 and 5 hold 4 clients and 1 client; their rows are listed for
completeness and should not be interpreted.

| Cluster | Clients | Client-days | Prevalence | HGB average precision | HGB Brier | HGB alert precision | HGB alert recall | Logistic average precision | Weekly-pattern average precision |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 194 | 35,502 | 0.098 | 0.709 | 0.0475 | 0.645 | 0.651 | 0.658 | 0.136 |
| 1 | 79 | 14,457 | 0.093 | 0.694 | 0.0462 | 0.670 | 0.607 | 0.673 | 0.137 |
| 2 | 33 | 6,039 | 0.077 | 0.578 | 0.0465 | 0.582 | 0.529 | 0.551 | 0.088 |
| 3 | 31 | 5,673 | 0.167 | 0.855 | 0.0556 | 0.757 | 0.773 | 0.814 | 0.227 |
| 4 | 4 | 732 | 0.101 | 0.471 | 0.0693 | 0.574 | 0.365 | 0.404 | 0.209 |
| 5 | 1 | 183 | 0.503 | 0.843 | 0.1885 | 0.767 | 0.717 | 0.808 | 0.697 |

HGB is ahead of logistic regression and far ahead of the weekly pattern in
every cluster. Average precision rises with prevalence, so differences between
clusters partly reflect how common spikes were in each one. Alert precision and
recall here use the global alert decisions, not a per-cluster budget.
Figures: [cluster profiles](figures/cluster_profiles.png),
[average precision by cluster](figures/average_precision_by_cluster.png).

### Regular and irregular clients

Clients were split into three equal groups (114 each) by the coefficient of
variation of their training-period daily peaks. Intervals for the difference
resample calendar weeks and keep clients fixed.

| Group | Client-days | Prevalence | HGB average precision | HGB Brier | HGB alert precision | HGB alert recall | Logistic average precision | Weekly-pattern average precision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Regular | 20,862 | 0.091 | 0.691 | 0.0462 | 0.641 | 0.610 | 0.669 | 0.112 |
| Intermediate | 20,862 | 0.084 | 0.672 | 0.0441 | 0.635 | 0.608 | 0.653 | 0.134 |
| Irregular | 20,862 | 0.132 | 0.775 | 0.0553 | 0.697 | 0.702 | 0.703 | 0.189 |

| Irregular − regular | Average precision | Brier score | Alert precision | Alert recall |
| --- | --- | --- | --- | --- |
| HGB | +0.084 [0.055, 0.110] | +0.0091 [0.0008, 0.0169] | +0.056 [0.028, 0.078] | +0.092 [0.061, 0.121] |
| Logistic regression | +0.034 [0.003, 0.058] | +0.0161 [0.0076, 0.0243] | +0.010 [−0.031, 0.044] | +0.071 [0.023, 0.110] |
| Weekly pattern | +0.078 [0.048, 0.108] | +0.0309 [0.0209, 0.0405] | +0.082 [0.035, 0.127] | +0.033 [0.006, 0.064] |
| Client prevalence | −0.018 [−0.048, 0.002] | +0.0333 [0.0230, 0.0435] | −0.143 [−0.186, −0.103] | +0.118 [0.075, 0.151] |

Irregular clients had more spikes in the test period (13.2% against 9.1%).
Spikes among them were ranked better (higher average precision and recall), but
the probabilities were less accurate (higher Brier score). Higher prevalence
raises both average precision and Brier score on its own, so this comparison
does not show that irregular clients are intrinsically easier or harder.
Figure: [average precision by regularity](figures/average_precision_by_regularity.png).

### Per-client results

`client_metrics.csv` has one row per client and method with size and
prevalence. Each client has at most 183 test days. 49 of the 342 clients had no
test spike, so average precision is undefined for them. Among the other 293,
HGB average precision has median 0.49, 10th percentile 0.06, and 90th
percentile 0.85. Per-client values rest on few positives and are noisy; the
pooled figure (0.7225) is higher than the typical client because it also
rewards ranking high-prevalence clients above low-prevalence ones.

### What the models rely on

These summaries describe association inside fitted models. They are not causal
effects, and correlated features share or trade credit.

**HGB permutation importance** (drop in test average precision when one feature
is shuffled; 5 repeats):

| Feature | Mean drop | SD |
| --- | ---: | ---: |
| `lag1_peak_rel` (yesterday's peak / threshold) | 0.185 | 0.003 |
| `lag7_peak_rel` | 0.050 | 0.002 |
| `roll7_peak_max_rel` | 0.040 | 0.001 |
| `lag1_mean_rel` | 0.034 | 0.002 |
| `target_iso_weekday` | 0.025 | 0.000 |
| `high_use_days_7` | 0.022 | 0.001 |
| `roll14_peak_max_rel` | 0.016 | 0.001 |
| `spike_days_14` | 0.015 | 0.000 |

Fallback flags, lag ages, `lag1_energy_rel`, `target_is_weekend`, and
`target_month_sin` have drops indistinguishable from zero. A near-zero drop
means the model's ranking did not depend on that feature given the others; for
example `lag1_energy_rel` is a constant multiple of `lag1_mean_rel`.

**Logistic coefficients** (log-odds per training standard deviation; weekday
terms are indicators). The largest are `roll14_peak_mean_rel` (−1.64),
`roll7_peak_mean_rel` (+0.92), `lag1_peak_rel` (+0.91), `lag7_peak_rel`
(+0.84), and weekday indicators (−0.22 to −0.65). The peak-level features are
strongly correlated, so opposite signs among them reflect contrasts (recent
level against the two-week level), not separate effects. `lag1_energy_rel` and
`lag1_mean_rel` are collinear and split one coefficient (0.234 each).
Figures: [permutation importance](figures/permutation_importance.png),
[logistic coefficients](figures/logistic_coefficients.png).

### Alert outcomes (HGB)

| Outcome | Client-days | Mean probability | Median target-day peak / threshold | Mean yesterday's peak / threshold | Mean spike days in last 14 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Correct alert | 4,157 | 0.687 | 1.080 | 1.093 | 8.60 |
| False alert | 2,102 | 0.534 | 0.958 | 1.018 | 6.09 |
| Missed spike | 2,251 | 0.175 | 1.036 | 0.902 | 2.87 |
| No alert, no spike | 54,076 | 0.036 | 0.801 | 0.770 | 0.59 |

The full row for every outcome is in `alert_outcome_summary.csv`.

- **Correct alerts** mostly continue a run: yesterday was already above the
  threshold and most of the last 14 days were spikes. The five most confident
  are `MT_288` (four days in July–September) and `MT_007` on 2014-07-29.
- **False alerts** are typically near misses. The median false-alert day
  peaked at 96% of the threshold. The most confident one, `MT_288` on
  2014-12-02 (probability 0.975), followed 14 straight spike days and then
  recorded zero load all day, which nothing in past readings signals.
- **Missed spikes** are typically marginal and start from a quiet state: the
  median missed spike exceeded the threshold by 3.6%, with yesterday's peak at
  90% of it. The least expected were `MT_084` on 2014-09-01 (yesterday at 56%
  of the threshold, target day at 121%) and `MT_347` on 2014-11-17, which
  followed a period of zero readings.

The examples are the highest-probability correct and false alerts and the
lowest-probability missed spikes (`alert_examples.csv`), so they show the
extremes of each outcome, not a random sample.

### Extreme-day review and sensitivity

All 25 audit-flagged client-days were compared with their own 96 readings and
the neighboring days' peaks (`extreme_day_evidence.csv`). A day is a confirmed
error only when there is positive evidence that the value is not the client's
load.

| Evidence | Days | Clients and dates | Confirmed error |
| --- | ---: | --- | --- |
| Fall daylight-saving aggregate | 4 | `MT_144`, `MT_146`, `MT_157` on 2014-10-26; `MT_149` on 2012-10-28 | Yes |
| Zero reading within three intervals of the peak | 12 | `MT_131` (11 days in 2011), `MT_336` on 2014-04-03 | No (suspected) |
| At most two intervals above the review cutoff | 8 | `MT_002` (5 days in 2012), `MT_131` on 2011-08-31, `MT_142` on 2013-07-05, `MT_333` on 2013-07-22 | No |
| Sustained high load | 1 | `MT_196` on 2014-08-19 | No |

The four confirmed errors are on fall transition dates, where the source
description states that the repeated hour is summed; the peak falls in that
hour and is about twice the neighboring days' peak. The 12 suspected cases look
like a meter reporting accumulated load after a gap, but the source does not
document this, so they are not treated as errors.

| Scenario | Rows removed | Labels changed | HGB average precision | HGB Brier | HGB alert precision | HGB alert recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen final test | 0 | 0 | 0.7225 | 0.0485 | 0.6642 | 0.6487 |
| Confirmed errors removed | 0 | 0 | 0.7225 | 0.0485 | 0.6642 | 0.6487 |
| All 25 flagged days removed (upper bound) | 29 | 5 | 0.7225 | 0.0485 | 0.6646 | 0.6488 |

**Confirmed errors removed.** The four confirmed errors are daylight-saving
dates, which the frozen pipeline already excludes from targets, thresholds, and
features. Removing them therefore changes nothing: this confirms that no
confirmed error reached the final test, and it is not an independent
robustness result.

**Upper bound.** Treating every flagged day as an error removes the 29 test
client-days whose target day or feature lookback (28 days) contains a flagged
day, and refits the training threshold of the clients with flagged training
days. Only `MT_002`'s threshold moves (45.52 to 44.81 kW), which flips 5 test
labels. Predictions are not refit, so this bounds the effect on evaluation, not
on training. No metric for any method moves by more than 0.0015. The other
three methods are in `extreme_day_sensitivity.csv`.

## Limitations

- **Drift.** Spike prevalence was 9.5% in training, 7.3% in the selection
  period, 4.6% in the calibration period, and 10.2% in the test period, with
  strong seasonality (26% in August 2013, 1% in May 2013). A threshold frozen
  on 2012–2013 means later prevalence tracks load growth and season. Platt
  scaling fitted on April–June did not improve the calibration-period Brier
  score and was not used; the reliability figure shows the remaining
  miscalibration. The test covers one July–December period, so results for
  other seasons or years are untested.
- **Client heterogeneity.** Pooled metrics hide wide variation between clients
  (HGB per-client average precision from 0.06 at the 10th percentile to 0.85 at
  the 90th). 49 clients had no test spike. The pooled 10% alert budget is not
  spread evenly across clients.
- **Missing context.** The data hold only load. There is no weather, holiday,
  tariff, client type, or outage information. Events such as the all-zero day
  after a long spike run cannot be anticipated from past readings.
- **Client-specific target.** A spike is a peak above the client's own
  training-period 90th percentile. It is unusual for that client, not large in
  kW, and says nothing about system-level peaks. Many errors are within a few
  percent of the threshold, where the label is sensitive to small differences.
- **Daylight-saving exclusions.** The eight transition dates are never targets
  and never enter features. The models make no prediction for them.
- **Dependence.** Client-days are correlated within a client over time and
  across clients on the same day. The intervals resample calendar weeks to
  respect the second kind; with 27 weekly blocks they are approximate, and they
  do not reflect uncertainty from which clients were studied.
- **Unseen clients.** Every evaluated client was observed in training, and
  thresholds and feature scales are per client. The results do not describe
  performance for a client with no history.
- **Post-test analysis.** Clusters, regularity groups, importances, and the
  examples were produced after the test results were known. They are
  descriptive and were not used to change the evaluation.
- **Feature importance.** Permutation importance and coefficients describe
  what the fitted models use. They are not causal and are unreliable for
  correlated features.

## Conclusions

1. Recent consumption carries most of the usable signal. Both fitted models
   detect about 62–65% of spikes within a 10% alert budget, against 17% for the
   baselines.
2. HGB is the best of the four on every primary metric, and its advantage over
   logistic regression is small but consistent across weeks and client groups.
3. Calendar information alone adds little: the weekly pattern barely improves
   on a client's historical rate.
4. Yesterday's peak relative to the client's threshold is the single feature
   the HGB ranking depends on most.
5. Results hold for these 342 clients in July–December 2014 and should not be
   extended to new clients or to system-level peaks.
