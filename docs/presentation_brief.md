# Presentation brief: probabilistic demand forecasting

This is a detailed narrative of the completed project on the `milestone-6-final-test` branch (commit `dd6c620`). The current `main` branch stops after the baseline milestone; the final results, figures, report, and slides are on that later branch. It explains the research question, the data and code pipeline, the choices made before the final test, the alternatives we set aside, the exact results, and how to present the conclusions. The authoritative numerical record is [results.md](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/results.md); the frozen protocol and run history are in [experiment.md](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/experiment.md).

## 1. The project in one minute

At the end of a local day, we estimate the probability that an electricity client's **highest 15-minute demand tomorrow** will be unusually high for that client. “Unusually high” has a precise meaning: the peak must be **strictly above that client's 90th-percentile daily peak from the 2012–2013 training period**. This is a client-specific event, not a claim about the electric grid's total peak.

We compared four ways to assign that probability: the client's historical spike rate, a smoothed weekday spike rate, logistic regression, and histogram gradient boosting (HGB). The two fitted models use 27 features built from past load and known calendar information. All methods were scored on exactly the same client-days.

The single frozen final test covered July–December 2014: **62,586 client-days**, **6,408 spikes**, and **342 clients**. At a budget of **6,259 alerts** (the highest-risk 10%), HGB found **4,157 spikes**: **66.4% alert precision** and **64.9% alert recall**. The weekly-pattern baseline found **1,118**. HGB also had the best average precision (0.7225) and Brier score (0.0485). This supports the primary claim that recent consumption is much more predictive than historical or weekday rates for clients already seen in training.

## 2. Why this question matters

A point forecast of tomorrow's load does not directly tell an operator how likely an unusual event is. A probability can be ranked, checked for calibration, and converted into an alert budget. The project therefore asks about **risk of a client-level spike**, rather than forecasting every 15-minute value.

The study has two questions:

1. Does recent consumption improve next-day spike prediction over a client's past spike prevalence and weekday pattern?
2. Does performance differ between clients with more regular and less regular daily use?

The first question was answered in the frozen evaluation. The second was explored after the test through training-defined regularity groups; that analysis is descriptive and was not used to tune the models.

## 3. Data: what came in and what we found

The source is the [UCI Electricity Load Diagrams 2011–2014 dataset](https://archive.ics.uci.edu/dataset/321/electricityloaddiagrams20112014.) by Artur Trindade ([DOI](https://doi.org/10.24432/C58C86), CC BY 4.0). It contains 15-minute **power** readings in kilowatts (kW), with 370 client columns and 140,256 timestamp rows. The audit checked **51,894,720 client-interval values** across 1,461 assigned local dates, 2011-01-01 through 2014-12-31. The original 261 MB archive is kept unchanged outside Git; its SHA-256 is recorded in the [audit](data_audit.md).

The source is wide, with one timestamp and one value per client on each row. The pipeline turns it into client-interval records and client-day summaries. Daily peak is the maximum 15-minute kW reading. Estimated daily energy is the sum of `kW × 0.25 hours`, in kWh; energy is a feature, but the spike target uses **peak kW**.

The audit found no duplicate timestamps, cadence gaps, missing or nonnumeric readings, negative values, or off-grid timestamps. It did find **10,457,342 zero values** and **105,670 all-zero client-days**. Some clients have long zero runs before meaningful activity, so “first nonzero reading” would be a fragile start date. The source timestamps label **interval ends**: `00:00` closes the previous local day. Assigning it that way yields 96 intervals on every assigned date.

The eight Portuguese daylight-saving transition dates need special treatment. The source still presents 96 labels, but its handling of the skipped/repeated hour is not equivalent to ordinary 15-minute consumption. We excluded those entire dates from modeling. This removes 2,960 client-days from the 540,570 source-valid client-days. We also screened 25 unusually extreme client-days for review, without automatically deleting them.

### Why only 342 clients?

We defined activation as the first day of the earliest 14 consecutive model-valid calendar days with positive use on at least 10 days. A client then needed at least **180 valid training days after activation**. That left 342 clients; 19 lacked sustained activation by the training end, and 9 lacked enough valid training days. A recorded exclusion ledger gives the reason for each omitted client. Fully zero days **after** activation remained in the study, because zero can be a real observed state.

## 4. Exact forecast and leakage controls

One prediction corresponds to one eligible **client × target day**. At the end of forecast day `d`, the model may use the readings assigned to `d` and earlier, plus facts already known about target day `d + 1`, such as weekday and month. It may not use target-day load. The split is assigned by **target date**, so a prediction made on June 30 for July 1 belongs to the test split.

Each client's frozen threshold is the **nearest-rank 90th percentile** of model-valid, post-activation daily peaks in 2012–2013. For `n` sorted values, the chosen rank is `ceil(0.9 × n)`. A valid target day gets label 1 only if its peak is **strictly greater** than that threshold. Equality is a negative. Invalid target days are excluded rather than treated as non-spikes. Later-period prevalence is measured from the data; it is not forced to 10%.

| Period | Purpose | Modeling examples | Spikes | Observed prevalence |
| --- | --- | ---: | ---: | ---: |
| 2011 | Audit and historical warm-up | — | — | — |
| 2012–2013 | Fit thresholds, scaling, baselines, and models | 240,674 | 22,807 | 9.48% |
| Jan–Mar 2014 | Select features and model settings | 30,438 | 2,232 | 7.33% |
| Apr–Jun 2014 | Check probability calibration | 31,122 | 1,435 | 4.61% |
| Jul–Dec 2014 | One frozen final evaluation | 62,586 | 6,408 | 10.24% |

The pipeline generated **366,364 labeled days** and **364,820 modeling examples**. The difference is 1,544 training candidates with insufficient earlier history. The 27 features include yesterday's peak, mean load and energy; same-weekday lags; 3-, 7-, and 14-day rolling summaries; variability and change; recent high-use counts; and target-calendar fields. Load features are divided by the client's frozen threshold. The high-use cutoff is a training-period 75th-percentile peak. The feature registry records units, source fields, lookback, fitting requirement, and latest permitted source date. Tests check that source dates never pass the forecast cutoff.

We allowed rolling features when at least **12 of the previous 14 days** were valid, using the available valid days and a history-count feature. Lag features can fall back to a recent valid same-type day and carry a fallback flag. Requiring all 14 days would have lost two weeks of coverage after each daylight-saving change; this rule preserved nearly all calibration coverage while making missing history visible to the model.

## 5. What we compared, and why

| Method | What it uses | Role |
| --- | --- | --- |
| Client prevalence | Each client's training spike rate | Checks whether any more complex approach beats historical frequency |
| Weekly pattern | Client × target-weekday training spike rate, smoothed toward that client's overall rate with pseudo-count 10 | Checks whether simple calendar regularity is enough |
| Logistic regression | The 27 features, standardized numeric inputs and one-hot weekday | Interpretable fitted reference with a linear log-odds structure |
| Histogram gradient boosting | The same 27 features and rows | Captures nonlinear relations and interactions without hand-writing them |

For fairness, all four methods receive identical evaluation keys and labels. The two fitted model families were selected using **January–March 2014 only**. We evaluated eight logistic and 24 HGB configurations, logged every candidate, and selected the highest average precision in each family. The frozen logistic choice used all features and `C=1.0`. The HGB choice used all features, 200 iterations, learning rate 0.1, 31 leaves, at least 200 samples per leaf, and L2 regularization 1.0. The random seed was 42.

We compared **raw probabilities** with Platt-scaled probabilities on April–June 2014. A five-fold, ISO-week-grouped comparison used out-of-fold Brier score as the predeclared choice rule. Calibration was worse for both models: logistic raw 0.0300 versus scaled 0.0310; HGB raw 0.0261 versus scaled 0.0265. We therefore kept raw probabilities as primary. The calibration-period spike rate was only 4.61%, much lower than the test's 10.24%, another reason to avoid claiming that calibration would transfer cleanly.

### Why these methods, and why not others?

The study first needed strong, reproducible reference points. The two baselines establish what can be achieved without recent-load features. Logistic regression tests whether a comparatively simple fitted relationship is enough. HGB tests a nonlinear tabular model on the **same information**. More complex sequence models were left outside the completed study: the four-method comparison already answers the stated research question, and adding a deep model after inspecting the final test would create a new exploratory study rather than improve the frozen result.

We did **not** use weather, holidays, tariffs, client type, or outage information because those fields are absent from the source. We did **not** use client identity as a feature. Client-specific thresholds and scales still require training history, so this is deliberately a known-client study. A cold-start study for unseen clients needs a different design and validation split.

## 6. How success was measured

- **Average precision (AP)** summarizes how well predicted risk ranks spikes ahead of non-spikes across thresholds. With 10.24% test prevalence, random ranking would have AP near 0.102.
- **Brier score** is the mean squared error of predicted probability against the 0/1 outcome; lower is better.
- **Alert precision** is the fraction of issued alerts that were actual spikes.
- **Alert recall** is the fraction of all spikes captured by alerts.

The operational rule alerts the **top `ceil(0.10 × n)` client-days in each split** by descending probability. Ties are broken by ascending `(client_id, target_date)`. This is a **global** budget, so alerts need not be distributed evenly among clients. The two baselines have tied probabilities at the cutoff, making the deterministic tie rule consequential for them.

Uncertainty intervals come from **1,000 bootstrap resamples of ISO calendar weeks**, with the same sampled weeks used for paired method differences. This respects shared day-to-day conditions better than treating every client-day as independent. The intervals describe variation over weeks for these clients; they do not measure uncertainty for a new population of clients.

## 7. The final result

The configuration was hashed, signed off, and checked before the test split was read. The original final-test directory is read-only and the evaluator refuses a second run into it. No model, threshold, metric, or alert rule was retuned after the test.

| Method | AP ↑ | Brier ↓ | Alert precision ↑ | Alert recall ↑ | Spikes caught |
| --- | ---: | ---: | ---: | ---: | ---: |
| Client prevalence | 0.1195 | 0.0919 | 0.1741 | 0.1701 | 1,090 |
| Weekly pattern | 0.1447 | 0.0908 | 0.1786 | 0.1745 | 1,118 |
| Logistic regression | 0.6769 | 0.0528 | 0.6332 | 0.6184 | 3,963 |
| HGB | **0.7225** | **0.0485** | **0.6642** | **0.6487** | **4,157** |

HGB's AP advantage over the weekly baseline was **+0.578** (95% week-bootstrap interval **[0.553, 0.601]**). Its advantage over logistic regression was smaller, **+0.046 [0.034, 0.058]**. HGB's alert precision was **+0.031 [0.020, 0.044]** above logistic. The weekly baseline improved AP and Brier over client prevalence, but its alert-precision and recall differences had intervals crossing zero. Thus, weekday alone gave little extra value at this alert budget.

Useful visual references: [precision–recall curves](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/pr_curves.png), [model comparison](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/model_comparison.png), [reliability](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/reliability.png), and [prevalence over time](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/prevalence_over_time.png). AP addresses ranking; the reliability plot and Brier score address probability quality. They should not be presented as interchangeable.

## 8. What the post-test analysis showed

All material in this section was produced **after** the frozen test result and is descriptive. It was kept separate in `interpretation/` and did not change the final evaluation.

### Regular versus irregular clients

We sorted clients by the coefficient of variation of their **training-period daily peaks** and split them into three equal groups of 114. Irregular clients had higher test spike prevalence (13.2% versus 9.1% for regular clients). For HGB, their AP was higher (**0.775 versus 0.691**) and alert recall was higher (**0.702 versus 0.610**), while their Brier score was worse (**0.0553 versus 0.0462**). The week-bootstrap irregular-minus-regular AP difference was **+0.084 [0.055, 0.110]**. Higher prevalence can itself raise AP and Brier, so the data do **not** show that irregular clients are inherently easier or harder to forecast.

Pooled metrics hide variation. Among the 293 clients with at least one test spike, per-client HGB AP had median 0.49, 10th percentile 0.06, and 90th percentile 0.85. Another 49 clients had no test spike, making their individual AP undefined.

### Training-derived clusters

We clustered normalized mean training-period time-of-day profiles using k-means. A prewritten maximum-silhouette rule chose **six clusters** from candidates 3–6. That choice is weakly determined: silhouette scores were close, six clusters had the least stable candidate fit, and two clusters had only four clients and one client. The cluster results illustrate heterogeneity, but the tiny groups should not support broad claims. See [cluster profiles](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/cluster_profiles.png) and [cluster AP](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/figures/average_precision_by_cluster.png).

### Features and actual alert outcomes

When test feature values were shuffled one at a time, HGB's largest average-precision loss came from **yesterday's peak divided by the client threshold** (0.185). The next largest were the same-weekday peak (0.050) and seven-day maximum peak (0.040). This is **model reliance, not causality**; correlated features can share credit. Logistic coefficients show associations too, but correlated rolling features can have opposite signs because the model uses contrasts between time windows.

Of the 6,259 HGB alerts, **4,157 were correct** and **2,102 were false alerts**. There were **2,251 missed spikes**. Correct alerts often continued a run of high days. False alerts were often near misses: their median target-day peak was 95.8% of the threshold. Missed spikes were often marginal and followed quiet history: their median peak was only 3.6% above the threshold. A day with zero load after a long high-use run illustrates missing contextual information that past load alone could not reveal.

### Extreme-day sensitivity

All **25 audit-flagged extreme client-days** were reviewed against their 96 readings and neighboring days. Four were confirmed errors caused by the source's fall daylight-saving treatment; all four dates were **already excluded** from targets and features. Twelve zero-adjacent cases were suspicious but lacked enough evidence to call them errors, so they were retained. Removing confirmed errors therefore changed **zero** final-test rows and metrics.

An intentionally aggressive upper-bound check treated all 25 flagged days as errors. It removed 29 affected test client-days, changed five labels through a refitted threshold, and moved no method's metric by more than 0.0015. Predictions were not refit in this sensitivity check, so it bounds evaluation sensitivity, not the effect of retraining.

## 9. What we deliberately did not do

| Choice | Reason and consequence |
| --- | --- |
| No target-day load in features | It would leak the outcome into the forecast. Every feature is tied to a source-date cutoff. |
| No random train/test split | Adjacent days and clients are dependent; chronology better represents a future forecast. |
| No redefinition of “spike” after results | The training-period 90th-percentile rule was fixed before the test. It measures unusual load for each client, not absolute grid demand. |
| No automatic deletion of extreme readings | A large load is not necessarily an error. Only four cases had positive evidence of source distortion, and they were already excluded as daylight-saving dates. |
| No requirement for 14 perfectly valid history days | That would remove many forecasts after daylight-saving gaps. The 12-of-14 rule retains coverage and exposes missingness. |
| No use of Platt-scaled probabilities as primary | The predeclared calibration-period out-of-fold Brier check did not improve either model. |
| No retuning after the final test | Doing so would turn the final period into another selection set and invalidate its one-shot interpretation. |
| No unseen-client claim | Every evaluated client had enough training history to fit its own threshold and scale. |
| No claim about causes of spikes | Feature importance and alert examples show associations; the data lack the context needed to establish cause. |
| No claim about other years or seasons | The final test covers one July–December period in 2014. |

## 10. Reproducibility and deliverables

The repository includes source checks, data construction, label fitting, feature generation, baseline and model runs, calibration comparison, a signed test-ready configuration, one-shot evaluation, post-test interpretation, figures, an IEEE-format [report](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/report/report.pdf), and a [10-minute slide deck](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/slides/slides.pdf). Intermediate data and full experiment artifacts are ignored locally; small figures and documentation are committed.

A clean checkout reproduced the original source and modeling-table checksums, selected the same configurations, and matched every final metric. The comparison made **49 checks with zero mismatches** on the same machine and operating system. Some timestamp-bearing files and the path-derived selection identifier naturally differ. Cross-platform byte-for-byte agreement has not been tested.

To run a new reproduction in a separate directory:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/demand-forecast reproduce --work-dir reproduction --signed-by "<your name>"
```

The command downloads the source and runs the stages in order. Use `--source <file>` to reuse an existing archive and `--compare-to <selection directory>` to compare against a recorded selection. The original `artifacts/experiments/sel-cd5b7e11cb77/final_test/` is frozen and should not be modified or rerun.

## 11. Suggested presentation flow

A ten-minute presentation can use roughly one minute per content slide:

1. **Hook and question:** what does a next-day client spike mean, and why produce a probability?
2. **Data:** 370 raw clients, 51.9 million readings, audit findings, and 342 eligible clients.
3. **Leakage-safe design:** forecast cutoff, client-specific threshold, and chronological split diagram.
4. **Methods:** two simple baselines versus two fitted models on identical rows.
5. **Metrics:** AP, Brier, and the 10% alert budget in plain language.
6. **Main result:** the four-method table and 4,157 versus 1,118 detected spikes.
7. **Strength of evidence:** paired week-bootstrap intervals and the precision–recall plot.
8. **Who differs:** regularity groups, with prevalence and the descriptive-analysis caveat.
9. **Why predictions succeed or fail:** yesterday's peak, continuation runs, near misses, missing context.
10. **Limits and close:** known clients, one test season, client-relative target, and reproducibility.

A useful spoken close: “Recent load contains strong day-ahead signal for clients with history. In the highest-risk tenth of client-days, gradient boosting found about 65% of spikes. The result is reproducible and limited to this client-relative definition and this test period.”

## 12. Questions you may get

**Why was test spike prevalence 10.24% if the target uses a 90th percentile?** The threshold was fitted on 2012–2013, then frozen. Later-period prevalence changes with load drift and season; it is not mechanically fixed at 10%.

**Why did you exclude daylight-saving dates?** The source represents transition hours specially while keeping 96 labels. Those readings are not comparable with ordinary days, and some fall peaks are aggregates. We excluded the eight whole dates before modeling.

**Does 66.4% precision mean the probability estimates are calibrated?** No. Alert precision is the share of actual spikes among the selected alerts. Brier score and reliability plots address probability quality.

**Could a new customer use this model immediately?** The study does not test that. It requires a per-client training threshold and scale and evaluates only clients with enough prior history.

**Was HGB selected because it looked best on the final test?** No. Configurations were selected on January–March 2014, calibration was checked on April–June, and the signed protocol was frozen before July–December was read.

**Why not say irregular clients are easier to predict?** They had more spikes, which changes AP and Brier even without a difference in intrinsic difficulty. Their subgroup analysis was also post-test and descriptive.

## Further reading

- [Results and limitations](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/results.md)
- [Frozen experiment protocol and run ledger](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/docs/experiment.md)
- [Source audit](data_audit.md)
- [Data dictionary](data_dictionary.md)
- [Project roadmap](tasks.md)
- [Report source](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/report/report.tex) and [slide source](https://github.com/pooravrawat1/probabilistic-demand-forecasting/blob/dd6c620/slides/slides.tex)
