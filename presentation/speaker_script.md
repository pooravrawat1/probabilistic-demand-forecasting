# Speaker script — probabilistic demand forecasting

This script follows [the local 12-slide deck](index.html). It is written for a roughly **10-minute talk** at a natural pace. Read the quoted paragraphs aloud; the cues in brackets are for you. The [presentation brief](../docs/presentation_brief.md) has the technical detail behind each claim.

## Slide 1 — Who will spike tomorrow? (about 40 seconds)

> Imagine we have electricity readings for hundreds of customers. At the end of today, we want to know which customers are most likely to have an unusually high demand peak tomorrow. We cannot predict the future perfectly, so this project produces a probability for each customer and day. That lets us rank the risks and focus attention on a manageable number of cases. I'll explain how we defined a spike, how we built and tested the forecasts, what the results were, and what they could mean in practice.

[Transition: define the event before discussing the model.]

## Slide 2 — A spike is relative to the client (about 55 seconds)

> Different customers have very different normal levels of electricity use. A large peak for one may be routine for another. So we gave each customer their own threshold: their 90th-percentile daily peak from the 2012 and 2013 training period. A day is called a spike only when its highest 15-minute reading is strictly above that frozen threshold. For example, if a customer's threshold is 20 kilowatts, a peak of 23 is a spike, but 20 is not. We make the forecast after today's readings are available and before tomorrow's readings arrive. This is about a customer exceeding their own usual high level, not about the whole grid reaching a peak.

[Point to “90th.” Say “kilowatts” when first using kW.]

## Slide 3 — Data and audit (about 50 seconds)

> We used a public dataset with 15-minute electricity readings for 370 customers from 2011 through 2014: about 51.9 million customer-readings. Before modeling, we checked timestamps, missing and invalid values, duplicates, long zero runs, and clock changes. The basic readings had no missing, negative, or duplicated values. But some customers showed long zero periods before sustained use, so we required a clear activation period and at least 180 valid training days. That left 342 eligible customers. We also excluded eight daylight-saving transition dates because the source represents their clock-change hours differently from ordinary days.

[If asked: 19 customers lacked sustained activation; 9 lacked enough valid training days.]

## Slide 4 — Time moves in one direction (about 55 seconds)

> A real forecast can only use information already available. We therefore kept the periods in chronological order. The 2012–2013 data trained the models and set each customer's threshold and scaling values. January through March 2014 was used to choose model settings. April through June was used to test whether adjusting the probabilities helped. July through December was the final test. For each prediction, the load-based inputs stop at the end of the day before the target. We assign the split by the day we are predicting. This matters because using tomorrow's load, or choosing settings based on the final test, would make the result unrealistically good.

[Trace the timeline from left to right. The 2011 data supplied history and audit context.]

## Slide 5 — Four methods, same client-days (about 55 seconds)

> We compared four ways to predict risk on exactly the same customer-days. The first simple reference is each customer's spike rate in the training data. The second asks whether spikes tend to happen on particular weekdays for that customer. Then we trained logistic regression and histogram gradient boosting using the same 27 inputs, including yesterday's peak, recent rolling summaries, and known calendar facts. Logistic regression gives us a relatively simple fitted comparison. Gradient boosting can represent more complex patterns. We tried settings on the selection period, then fixed the chosen version of each model before the final test.

[“Baseline” means a simple reference we expect a useful model to beat.]

## Slide 6 — The alert budget (about 50 seconds)

> We evaluated two aspects of the forecasts. Average precision tells us whether actual spikes are ranked near the top of the risk list. Brier score tells us how accurate the probability numbers are; lower is better. We also set a practical rule: alert on only the highest-risk ten percent of customer-days. In the final test, that means 6,259 alerts. Alert precision asks, “Of those alerts, how many were real spikes?” Alert recall asks, “Of all the spikes that happened, how many did we catch?” Every method got the same number of alerts, so the comparison is fair.

[Pause on the difference between precision and recall; it is easy to confuse them.]

## Slide 7 — Final results (about 65 seconds)

> This table is the main result. The final period contains 62,586 customer-days and 6,408 spikes. The two simple methods have average precision around 0.12 to 0.14. Logistic regression rises to 0.677, and gradient boosting reaches 0.723. Gradient boosting also has the lowest Brier score, so it performs best here on both ranking and probability error. At the fixed alert budget, about 66 percent of its alerts were actual spikes, and it caught about 65 percent of all spikes. The most important conclusion is that recent consumption carries far more predictive information than historical frequency or weekday alone for these customers.

[Point to the highlighted row. Do not read every cell aloud.]

## Slide 8 — Spikes captured (about 55 seconds)

> Here is the same result in more concrete terms. Each method could issue 6,259 alerts. The historical-rate method found 1,090 spikes, and the weekday method found 1,118. Logistic regression found 3,963. Gradient boosting found 4,157. So with the same review workload, gradient boosting identified nearly four times as many spikes as the weekday method. It still missed 2,251 spikes, and 2,102 of its alerts were false alarms. Those errors matter if an organization plans to act on the alerts.

[The bars count true spikes in alerts; they do not show total electricity saved.]

## Slide 9 — How certain is the comparison? (about 50 seconds)

> Days close together, and customers on the same day, can share conditions. To avoid pretending that every row is independent, we repeatedly resampled whole calendar weeks and compared methods using the same sampled weeks. Gradient boosting's average-precision advantage over the weekday baseline was large: 0.578, with a 95-percent interval from 0.553 to 0.601. Its advantage over logistic regression was smaller, 0.046, but the interval still stayed above zero. These intervals describe variation over weeks for the customers in this dataset. They do not tell us how well the model would work for entirely new customers.

[Say “HGB” as “histogram gradient boosting” if the audience has not learned the abbreviation.]

## Slide 10 — What the model used, and where it failed (about 55 seconds)

> After the final test, we studied what the model seemed to rely on. Yesterday's peak compared with the customer's threshold was its strongest individual signal. That makes sense: a run of high-use days often continues. Correct alerts frequently came from those runs. Many false alerts were close to the threshold but did not cross it. Many missed spikes happened after quieter days and crossed the threshold only slightly. These patterns explain some errors, but feature importance is an association inside the model. It does not show that yesterday's use caused tomorrow's peak.

[Keep “post-test” explicit: this analysis describes the frozen model and did not change it.]

## Slide 11 — Potential real-world use (about 45 seconds)

> A possible use is a daily review list. At the end of each day, a team could rank customers with enough history by tomorrow's predicted spike probability and review the highest-risk ten percent. Depending on the setting, that might help prioritize capacity planning or decide where more investigation is worthwhile. But our experiment tested prediction, not an intervention. It did not show that contacting a customer, moving load, or issuing an alert would prevent a spike. Those actions would need their own evaluation, along with a check that the model still works on current data.

[This is a potential workflow, not a claim that the project was deployed.]

## Slide 12 — Strong signal, defined scope (about 45 seconds)

> To close: recent electricity use was very informative for forecasting next-day customer-specific spikes. Gradient boosting caught about 65 percent of spikes while alerting on only ten percent of customer-days. The pipeline was frozen before the final test and reproduced with matching results. The limits are equally important: we tested customers who already had history, during one half-year in 2014, with a target defined relative to each customer's own past use. We had no weather, holiday, tariff, or outage information. The result is a strong proof of predictive signal within that scope and a basis for a future, real-world validation.

[End here. Do not imply the model predicts system-wide emergencies or has already saved energy.]

## Short answers for likely questions

**Why is the test spike rate about 10 percent?** The 90th-percentile thresholds were fitted on 2012–2013 and frozen. The later rate happened to be 10.24 percent; it was measured, not forced.

**What is the difference between alert precision and recall?** Precision is the share of alerts that were right. Recall is the share of all spikes we caught.

**Why didn't you use weather?** It was not present in the source dataset. It is a reasonable extension, but it was not part of this frozen comparison.

**Why not test completely new customers?** Each customer's spike threshold and feature scale require prior history. A new-customer study would need a different design.

**Was the model tuned on the final period?** No. Settings were selected before July–December 2014 was read, and the signed final test was run once.

**Would a real alert prevent a spike?** We did not test that. The project demonstrates better risk ranking, not the effect of any intervention.
