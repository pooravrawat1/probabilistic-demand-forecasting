"""Post-test interpretation and robustness analysis.

Everything here reads the frozen final-test predictions; nothing is refit,
retuned, or rescored under a different rule. Clusters, regularity groups, and
refit thresholds use training-period data only. All outputs are post-test
analysis, not a replacement final evaluation.
"""

from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pickle
import platform
from typing import Any, Sequence

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.cluster import KMeans
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    adjusted_rand_score,
    average_precision_score,
    silhouette_score,
)

from . import __version__
from .build import _git_state, _package_versions, _sha256, _sql_string
from .examples import FEATURE_REGISTRY
from .final_test import _iso_weeks
from .labels import percentile_nearest_rank
from .metrics import evaluate
from .selection import _load_examples


METHODS = ("client_prevalence", "weekly_pattern", "logistic", "hgb")
PRIMARY_METHOD = "hgb"
REGULARITY_GROUPS = ("regular", "intermediate", "irregular")
MAX_LOOKBACK_DAYS = max(int(entry[3]) for entry in FEATURE_REGISTRY)
EXAMPLE_FEATURES = (
    "lag1_peak_rel",
    "roll7_peak_mean_rel",
    "roll14_peak_max_rel",
    "spike_days_14",
    "high_use_days_7",
)
CLUSTER_RULE = (
    "k-means (n_init=10) on each eligible client's mean training-period "
    "time-of-day profile divided by its own mean; k is the candidate with the "
    "highest silhouette (ties keep the smaller k); stability is the adjusted "
    "Rand index between the full fit and refits on clients resampled with "
    "replacement"
)
EXTREME_RULE = (
    "confirmed_error only when the flagged day is a daylight-saving "
    "transition date (the source aggregates the repeated hour); "
    "suspected_catch_up when a zero reading lies within three intervals of "
    "the peak; isolated_peak when at most two intervals exceed the review "
    "cutoff; otherwise sustained_high_load. Only confirmed errors are treated "
    "as errors"
)


DIFFERENCE_METRICS = ("average_precision", "brier", "alert_precision", "alert_recall")
EXTREME_FIELDS = (
    "client_id", "local_date", "review_cutoff_kw", "peak_kw",
    "peak_interval_index", "second_highest_kw", "intervals_above_cutoff",
    "zero_within_3_intervals", "evidence", "confirmed_error",
    "previous_day_peak_kw", "next_day_peak_kw", "model_valid",
    "client_eligible", "post_activation",
)


def normalize_profiles(profiles: np.ndarray) -> np.ndarray:
    """Divide each row by its own mean; all-zero rows stay zero."""
    means = profiles.mean(axis=1, keepdims=True)
    return np.divide(
        profiles, means, out=np.zeros_like(profiles, dtype=float), where=means > 0
    )


def _relabel_by_size(labels: np.ndarray) -> np.ndarray:
    """Cluster 0 is the largest; ties keep the lower original label."""
    sizes = np.bincount(labels)
    order = sorted(range(len(sizes)), key=lambda label: (-sizes[label], label))
    mapping = {old: new for new, old in enumerate(order)}
    return np.asarray([mapping[int(label)] for label in labels])


def cluster_clients(
    profiles: np.ndarray,
    candidate_k: Sequence[int],
    seed: int,
    bootstraps: int,
) -> dict[str, Any]:
    """Choose k by silhouette and measure stability by client bootstrap."""
    n = len(profiles)
    candidates = [int(k) for k in candidate_k if 2 <= int(k) < n]
    if not candidates:
        raise ValueError("No cluster count is smaller than the client count")
    rng = np.random.default_rng(seed)
    summary = []
    fits = {}
    for k in candidates:
        model = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(profiles)
        silhouette = float(silhouette_score(profiles, model.labels_))
        scores = []
        for _ in range(bootstraps):
            sample = rng.integers(0, n, n)
            if len(np.unique(profiles[sample], axis=0)) < k:
                continue
            refit = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(
                profiles[sample]
            )
            scores.append(
                adjusted_rand_score(model.labels_, refit.predict(profiles))
            )
        fits[k] = model
        summary.append(
            {
                "k": k,
                "silhouette": silhouette,
                "stability_ari_mean": float(np.mean(scores)) if scores else None,
                "stability_ari_p05": (
                    float(np.percentile(scores, 5)) if scores else None
                ),
                "stability_bootstraps": len(scores),
                "smallest_cluster": int(np.bincount(model.labels_).min()),
            }
        )
    chosen = max(summary, key=lambda row: (row["silhouette"], -row["k"]))
    for row in summary:
        row["chosen"] = row["k"] == chosen["k"]
    model = fits[chosen["k"]]
    labels = _relabel_by_size(model.labels_)
    centroids = np.vstack(
        [profiles[labels == cluster].mean(axis=0) for cluster in range(chosen["k"])]
    )
    return {
        "k": chosen["k"],
        "labels": labels,
        "centroids": centroids,
        "summary": summary,
    }


def regularity_groups(variation: dict[str, float]) -> dict[str, str]:
    """Split clients into tertiles of training daily-peak variation."""
    ordered = sorted(variation, key=lambda client: (variation[client], client))
    n = len(ordered)
    return {
        client: REGULARITY_GROUPS[min(2, 3 * index // n)]
        for index, client in enumerate(ordered)
    }


def subgroup_metrics(
    groups: Sequence[Any],
    client_ids: Sequence[str],
    targets: np.ndarray,
    probabilities: np.ndarray,
    alerts: np.ndarray,
) -> list[dict[str, Any]]:
    """Score one method per group, using the global alert decisions."""
    group_array = np.asarray(groups)
    clients = np.asarray(client_ids)
    rows = []
    for group in sorted(set(group_array.tolist())):
        mask = group_array == group
        y = targets[mask]
        p = probabilities[mask]
        a = alerts[mask]
        n = int(mask.sum())
        positives = int(y.sum())
        alert_count = int(a.sum())
        true_positives = int(np.logical_and(a == 1, y == 1).sum())
        rows.append(
            {
                "group": group,
                "clients": len(set(clients[mask].tolist())),
                "n": n,
                "positives": positives,
                "prevalence": positives / n,
                "average_precision": (
                    float(average_precision_score(y, p))
                    if 0 < positives < n
                    else None
                ),
                "brier": float(np.mean((p - y) ** 2)),
                "alerts": alert_count,
                "alert_true_positives": true_positives,
                "alert_precision": (
                    true_positives / alert_count if alert_count else None
                ),
                "alert_recall": true_positives / positives if positives else None,
            }
        )
    return rows


def _group_scores(y: np.ndarray, p: np.ndarray, a: np.ndarray) -> np.ndarray:
    positives = int(y.sum())
    alerts = int(a.sum())
    hits = int(np.logical_and(a == 1, y == 1).sum())
    return np.array(
        [
            average_precision_score(y, p) if 0 < positives < len(y) else np.nan,
            float(np.mean((p - y) ** 2)),
            hits / alerts if alerts else np.nan,
            hits / positives if positives else np.nan,
        ]
    )


def group_difference(
    in_first: np.ndarray,
    in_second: np.ndarray,
    targets: np.ndarray,
    probabilities: np.ndarray,
    alerts: np.ndarray,
    weeks: np.ndarray,
    replicates: int,
    seed: int,
) -> list[dict[str, Any]]:
    """First-minus-second group metrics with calendar-week block intervals.

    Alert decisions stay as frozen. Weeks are resampled, clients are not, so
    the interval reflects variation over time within these clients only.
    """
    def difference(rows: np.ndarray) -> np.ndarray:
        scores = [
            _group_scores(
                targets[rows][mask[rows]],
                probabilities[rows][mask[rows]],
                alerts[rows][mask[rows]],
            )
            for mask in (in_first, in_second)
        ]
        return scores[0] - scores[1]

    point = difference(np.arange(len(targets)))
    unique = sorted(set(weeks.tolist()))
    week_rows = [np.where(weeks == week)[0] for week in unique]
    rng = np.random.default_rng(seed)
    draws = np.vstack(
        [
            difference(
                np.concatenate(
                    [week_rows[i] for i in rng.integers(0, len(unique), len(unique))]
                )
            )
            for _ in range(replicates)
        ]
    )
    rows = []
    for index, metric in enumerate(DIFFERENCE_METRICS):
        valid = draws[:, index][~np.isnan(draws[:, index])]
        rows.append(
            {
                "metric": metric,
                "point": float(point[index]),
                "ci_low": float(np.percentile(valid, 2.5)) if len(valid) else None,
                "ci_high": float(np.percentile(valid, 97.5)) if len(valid) else None,
                "replicates": len(valid),
            }
        )
    return rows


def classify_extreme_day(
    readings: Sequence[float],
    cutoff: float,
    dst_transition: bool,
) -> dict[str, Any]:
    """Describe one flagged day from its own interval readings."""
    values = np.asarray(readings, dtype=float)
    peak_index = int(np.argmax(values))
    window = values[max(0, peak_index - 3) : peak_index + 4]
    above = int((values > cutoff).sum())
    ordered = np.sort(values)[::-1]
    if dst_transition:
        evidence, confirmed = "dst_aggregate", True
    elif (window == 0).any():
        evidence, confirmed = "suspected_catch_up", False
    elif above <= 2:
        evidence, confirmed = "isolated_peak", False
    else:
        evidence, confirmed = "sustained_high_load", False
    return {
        "peak_kw": float(values[peak_index]),
        "peak_interval_index": peak_index,
        "second_highest_kw": float(ordered[1]) if len(ordered) > 1 else None,
        "intervals_above_cutoff": above,
        "zero_within_3_intervals": bool((window == 0).any()),
        "evidence": evidence,
        "confirmed_error": confirmed,
    }


def _write_csv(path: Path, fields: Sequence[str], rows: Sequence[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for row in rows:
            writer.writerow(["" if row[f] is None else row[f] for f in fields])


def _verify_final_test(final_dir: Path) -> dict[str, Any]:
    record_path = final_dir / "final_test_record.json"
    if not record_path.is_file():
        raise FileNotFoundError(f"Final test record not found: {record_path}")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    for name, entry in record["outputs"].items():
        if _sha256(final_dir / name) != entry["sha256"]:
            raise ValueError(f"Final test output changed after the run: {name}")
    return record


def _plot_profiles(path: Path, centroids: np.ndarray, sizes: list[int],
                   interval_minutes: int) -> None:
    fig, ax = plt.subplots(figsize=(9, 5))
    hours = np.arange(centroids.shape[1]) * interval_minutes / 60
    for cluster, centroid in enumerate(centroids):
        ax.plot(hours, centroid, label=f"cluster {cluster} (n={sizes[cluster]} clients)")
    ax.set_xlabel("hour of day (interval end, local time)")
    ax.set_ylabel("mean load / client mean load (unitless)")
    ax.set_title("Cluster mean daily profiles, training period only")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _plot_subgroups(path: Path, rows: list[dict], grouping: str, title: str) -> None:
    selected = [row for row in rows if row["grouping"] == grouping]
    groups = sorted({row["group"] for row in selected}, key=str)
    if grouping == "regularity":
        groups = [group for group in REGULARITY_GROUPS if group in groups]
    fig, ax = plt.subplots(figsize=(9, 5))
    width = 0.8 / len(METHODS)
    for offset, method in enumerate(METHODS):
        values = []
        for group in groups:
            match = next(
                row for row in selected
                if row["group"] == group and row["method"] == method
            )
            values.append(match["average_precision"] or 0.0)
        ax.bar(np.arange(len(groups)) + offset * width, values, width, label=method)
    labels = []
    for group in groups:
        match = next(row for row in selected if row["group"] == group)
        labels.append(
            f"{group}\n{match['clients']} clients, n={match['n']:,}\n"
            f"prevalence {match['prevalence']:.3f}"
        )
    ax.set_xticks(np.arange(len(groups)) + 0.4 - width / 2)
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("average precision (test split)")
    ax.set_title(title)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _plot_bars(path: Path, names: list[str], values: list[float],
               errors: list[float] | None, xlabel: str, title: str) -> None:
    fig, ax = plt.subplots(figsize=(8, 0.3 * len(names) + 1.5))
    positions = np.arange(len(names))[::-1]
    ax.barh(positions, values, xerr=errors, capsize=2)
    ax.set_yticks(positions)
    ax.set_yticklabels(names, fontsize=8)
    ax.axvline(0, color="gray", linewidth=0.8)
    ax.set_xlabel(xlabel)
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def interpret(
    selection_dir: Path,
    examples_dir: Path,
    processed_dir: Path,
    labels_dir: Path,
    audit_dir: Path,
    config: dict[str, Any],
    *,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Write subgroup, importance, error-example, and sensitivity outputs."""
    final_dir = selection_dir / "final_test"
    final_record = _verify_final_test(final_dir)
    ready = json.loads((selection_dir / "test_ready.json").read_text(encoding="utf-8"))
    predictions_path = final_dir / "test_predictions.parquet"
    examples_path = examples_dir / "modeling_examples.parquet"
    client_day_path = processed_dir / "client_day.parquet"
    interval_path = processed_dir / "interval_readings.parquet"
    thresholds_path = labels_dir / "client_thresholds.parquet"
    review_path = audit_dir / "extreme_day_review.csv"
    for path in (examples_path, client_day_path, interval_path, thresholds_path,
                 review_path):
        if not path.is_file():
            raise FileNotFoundError(f"Input not found: {path}")
    project_root = (project_root or Path.cwd()).resolve()
    started = datetime.now(timezone.utc)

    study = config["study"]
    settings = config.get("interpretation", {})
    candidate_k = settings.get("cluster_k", [3, 4, 5, 6])
    bootstraps = int(settings.get("stability_bootstraps", 200))
    repeats = int(settings.get("permutation_repeats", 5))
    example_count = int(settings.get("example_count", 5))
    difference_replicates = int(settings.get("difference_replicates", 1000))
    seed = int(ready.get("random_seed") or config.get("run", {}).get("random_seed", 0))
    interval_minutes = int(config["audit"]["interval_minutes"])
    budget_fraction = float(ready["alert_budget_fraction"])
    training = (
        f"BETWEEN DATE {_sql_string(study['training_start'])} "
        f"AND DATE {_sql_string(study['training_end'])}"
    )

    connection = duckdb.connect()
    try:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        prediction_rows = connection.execute(f"""
            SELECT model_id, client_id, target_date, target, raw_probability, alert
            FROM read_parquet({_sql_string(predictions_path)})
            ORDER BY model_id, client_id, target_date
        """).fetchall()
        test = _load_examples(connection, examples_path, ("test",))
        profile_rows = connection.execute(f"""
            SELECT
                readings.client_id,
                CAST((hour(readings.source_timestamp) * 60
                    + minute(readings.source_timestamp)) / {interval_minutes}
                    AS INTEGER) AS slot,
                avg(readings.kw) AS mean_kw
            FROM read_parquet({_sql_string(interval_path)}) AS readings
            JOIN read_parquet({_sql_string(client_day_path)}) AS days
                ON days.client_id = readings.client_id
                AND days.local_date = readings.assigned_local_date
            WHERE days.client_eligible AND days.model_valid
                AND days.post_activation AND days.local_date {training}
            GROUP BY 1, 2
            ORDER BY 1, 2
        """).fetchall()
        training_peaks = connection.execute(f"""
            SELECT client_id, local_date, daily_peak_kw
            FROM read_parquet({_sql_string(client_day_path)})
            WHERE client_eligible AND model_valid AND post_activation
                AND local_date {training}
            ORDER BY client_id, local_date
        """).fetchall()
        thresholds = dict(connection.execute(f"""
            SELECT client_id, threshold_kw
            FROM read_parquet({_sql_string(thresholds_path)})
        """).fetchall())
        test_peaks = {
            (client, day): peak
            for client, day, peak in connection.execute(f"""
                SELECT client_id, local_date, daily_peak_kw
                FROM read_parquet({_sql_string(client_day_path)})
                WHERE local_date BETWEEN DATE {_sql_string(study['test_start'])}
                    AND DATE {_sql_string(study['test_end'])}
            """).fetchall()
        }
        with review_path.open(encoding="utf-8") as handle:
            flagged = list(csv.DictReader(handle))
        extreme_rows = []
        for entry in flagged:
            client, day = entry["client_id"], entry["local_date"]
            readings = [
                row[0]
                for row in connection.execute(f"""
                    SELECT kw FROM read_parquet({_sql_string(interval_path)})
                    WHERE client_id = {_sql_string(client)}
                        AND assigned_local_date = DATE {_sql_string(day)}
                    ORDER BY source_timestamp
                """).fetchall()
            ]
            flags = connection.execute(f"""
                SELECT model_valid, dst_transition, client_eligible,
                    post_activation
                FROM read_parquet({_sql_string(client_day_path)})
                WHERE client_id = {_sql_string(client)}
                    AND local_date = DATE {_sql_string(day)}
            """).fetchone()
            neighbors = dict(connection.execute(f"""
                SELECT datediff('day', DATE {_sql_string(day)}, local_date),
                    daily_peak_kw
                FROM read_parquet({_sql_string(client_day_path)})
                WHERE client_id = {_sql_string(client)}
                    AND local_date BETWEEN DATE {_sql_string(day)} - 1
                        AND DATE {_sql_string(day)} + 1
            """).fetchall())
            cutoff = float(entry["review_cutoff_kw"])
            extreme_rows.append(
                {
                    "client_id": client,
                    "local_date": day,
                    "review_cutoff_kw": cutoff,
                    **classify_extreme_day(readings, cutoff, bool(flags[1])),
                    "previous_day_peak_kw": neighbors.get(-1),
                    "next_day_peak_kw": neighbors.get(1),
                    "model_valid": bool(flags[0]),
                    "client_eligible": bool(flags[2]),
                    "post_activation": bool(flags[3]),
                }
            )
    finally:
        connection.close()

    # Frozen predictions, aligned to the example rows by key.
    keys = list(zip(test["client_ids"], test["target_dates"]))
    probabilities: dict[str, np.ndarray] = {}
    alerts: dict[str, np.ndarray] = {}
    for method in METHODS:
        rows = [row for row in prediction_rows if row[0] == method]
        if [(row[1], row[2]) for row in rows] != keys:
            raise ValueError(f"Prediction keys differ from test examples: {method}")
        if [int(row[3]) for row in rows] != test["targets"].tolist():
            raise ValueError(f"Prediction labels differ from test examples: {method}")
        probabilities[method] = np.asarray([row[4] for row in rows], dtype=float)
        alerts[method] = np.asarray([row[5] for row in rows], dtype=int)
    targets = test["targets"]
    client_ids = test["client_ids"]
    dates = test["target_dates"]

    # Training-only client groupings.
    slots = sorted({row[1] for row in profile_rows})
    profile_clients = sorted({row[0] for row in profile_rows})
    client_index = {client: i for i, client in enumerate(profile_clients)}
    raw_profiles = np.zeros((len(profile_clients), len(slots)))
    for client, slot, mean_kw in profile_rows:
        raw_profiles[client_index[client], slots.index(slot)] = mean_kw
    profiles = normalize_profiles(raw_profiles)
    clustering = cluster_clients(profiles, candidate_k, seed, bootstraps)
    cluster_of = {
        client: int(clustering["labels"][client_index[client]])
        for client in profile_clients
    }
    peaks_by_client: dict[str, list[tuple[Any, float]]] = {}
    for client, day, peak in training_peaks:
        peaks_by_client.setdefault(client, []).append((day, peak))
    variation = {}
    for client, entries in peaks_by_client.items():
        values = np.asarray([peak for _, peak in entries])
        variation[client] = float(values.std() / values.mean()) if values.mean() else 0.0
    regularity_of = regularity_groups(variation)

    output_dir = selection_dir / "interpretation"
    plots_dir = output_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    cluster_sizes = np.bincount(clustering["labels"]).tolist()
    _write_csv(
        output_dir / "client_groups.csv",
        ["client_id", "cluster", "regularity_group", "training_peak_cv"],
        [
            {
                "client_id": client,
                "cluster": cluster_of[client],
                "regularity_group": regularity_of[client],
                "training_peak_cv": variation[client],
            }
            for client in profile_clients
        ],
    )
    _write_csv(
        output_dir / "cluster_selection.csv",
        ["k", "silhouette", "stability_ari_mean", "stability_ari_p05",
         "stability_bootstraps", "smallest_cluster", "chosen"],
        clustering["summary"],
    )

    subgroup_fields = [
        "grouping", "group", "method", "clients", "n", "positives", "prevalence",
        "average_precision", "brier", "alerts", "alert_true_positives",
        "alert_precision", "alert_recall",
    ]
    subgroup_rows = []
    client_rows = []
    groupings = {
        "cluster": [cluster_of[client] for client in client_ids],
        "regularity": [regularity_of[client] for client in client_ids],
    }
    for method in METHODS:
        for grouping, groups in groupings.items():
            for row in subgroup_metrics(
                groups, client_ids, targets, probabilities[method], alerts[method]
            ):
                subgroup_rows.append({"grouping": grouping, "method": method, **row})
        for row in subgroup_metrics(
            client_ids, client_ids, targets, probabilities[method], alerts[method]
        ):
            client_rows.append(
                {
                    "grouping": "client",
                    "method": method,
                    **row,
                    "cluster": cluster_of[row["group"]],
                    "regularity_group": regularity_of[row["group"]],
                }
            )
    _write_csv(output_dir / "subgroup_metrics.csv", subgroup_fields, subgroup_rows)
    _write_csv(
        output_dir / "client_metrics.csv",
        [*subgroup_fields, "cluster", "regularity_group"],
        client_rows,
    )

    regularity = np.asarray(groupings["regularity"])
    weeks = _iso_weeks(dates)
    difference_rows = [
        {"comparison": "irregular-regular", "method": method, **row}
        for method in METHODS
        for row in group_difference(
            regularity == "irregular", regularity == "regular", targets,
            probabilities[method], alerts[method], weeks, difference_replicates,
            seed,
        )
    ]
    _write_csv(
        output_dir / "regularity_differences.csv",
        ["comparison", "method", "metric", "point", "ci_low", "ci_high",
         "replicates"],
        difference_rows,
    )

    # Model summaries: association, not causation.
    logistic = pickle.loads((selection_dir / "selected" / "logistic.pkl").read_bytes())
    logistic_features = ready["feature_sets"]["logistic"]
    names = []
    if "target_iso_weekday" in logistic_features:
        names.extend(f"target_iso_weekday={day}" for day in range(1, 8))
    names.extend(
        name for name in logistic_features
        if name not in ("target_iso_weekday", "target_month")
    )
    coefficients = logistic.named_steps["model"].coef_[0]
    if len(names) != len(coefficients):
        raise ValueError("Logistic coefficient names do not match the model")
    coefficient_rows = sorted(
        (
            {
                "term": name,
                "coefficient": float(value),
                "odds_ratio": float(np.exp(value)),
                "scale": (
                    "indicator" if name.startswith("target_iso_weekday=")
                    else "per training standard deviation"
                ),
            }
            for name, value in zip(names, coefficients)
        ),
        key=lambda row: -abs(row["coefficient"]),
    )
    _write_csv(
        output_dir / "logistic_coefficients.csv",
        ["term", "coefficient", "odds_ratio", "scale"],
        coefficient_rows,
    )

    hgb = pickle.loads((selection_dir / "selected" / "hgb.pkl").read_bytes())
    hgb_features = ready["feature_sets"]["hgb"]
    matrix = np.column_stack([test["features"][name] for name in hgb_features])
    importance = permutation_importance(
        hgb, matrix, targets, scoring="average_precision",
        n_repeats=repeats, random_state=seed,
    )
    importance_rows = sorted(
        (
            {
                "feature": name,
                "importance_mean": float(importance.importances_mean[i]),
                "importance_std": float(importance.importances_std[i]),
                "repeats": repeats,
            }
            for i, name in enumerate(hgb_features)
        ),
        key=lambda row: -row["importance_mean"],
    )
    _write_csv(
        output_dir / "permutation_importance.csv",
        ["feature", "importance_mean", "importance_std", "repeats"],
        importance_rows,
    )

    # Alert outcomes for the primary method.
    p = probabilities[PRIMARY_METHOD]
    a = alerts[PRIMARY_METHOD]
    outcome_masks = {
        "correct_alert": (a == 1) & (targets == 1),
        "false_alert": (a == 1) & (targets == 0),
        "missed_spike": (a == 0) & (targets == 1),
        "correct_quiet": (a == 0) & (targets == 0),
    }
    peak_ratio = np.asarray(
        [
            test_peaks[(client, day)] / thresholds[client]
            if thresholds[client] else np.nan
            for client, day in keys
        ]
    )
    outcome_rows = []
    for outcome, mask in outcome_masks.items():
        row = {
            "outcome": outcome,
            "n": int(mask.sum()),
            "mean_probability": float(p[mask].mean()) if mask.any() else None,
            "median_target_peak_over_threshold": (
                float(np.nanmedian(peak_ratio[mask])) if mask.any() else None
            ),
        }
        for name in EXAMPLE_FEATURES:
            row[f"mean_{name}"] = (
                float(test["features"][name][mask].mean()) if mask.any() else None
            )
        outcome_rows.append(row)
    _write_csv(output_dir / "alert_outcome_summary.csv", list(outcome_rows[0]),
               outcome_rows)
    example_rows = []
    for outcome, descending in (
        ("correct_alert", True), ("false_alert", True), ("missed_spike", False),
    ):
        indexes = np.where(outcome_masks[outcome])[0]
        order = sorted(
            indexes.tolist(),
            key=lambda i: (-p[i] if descending else p[i], client_ids[i], str(dates[i])),
        )
        for i in order[:example_count]:
            example_rows.append(
                {
                    "outcome": outcome,
                    "client_id": client_ids[i],
                    "target_date": dates[i],
                    "target": int(targets[i]),
                    "probability": float(p[i]),
                    "target_peak_over_threshold": float(peak_ratio[i]),
                    **{name: float(test["features"][name][i])
                       for name in EXAMPLE_FEATURES},
                    "cluster": cluster_of[client_ids[i]],
                    "regularity_group": regularity_of[client_ids[i]],
                }
            )
    _write_csv(
        output_dir / "alert_examples.csv",
        ["outcome", "client_id", "target_date", "target", "probability",
         "target_peak_over_threshold", *EXAMPLE_FEATURES, "cluster",
         "regularity_group"],
        example_rows,
    )

    # Extreme-day review and sensitivity.
    _write_csv(output_dir / "extreme_day_evidence.csv", EXTREME_FIELDS, extreme_rows)
    date_of = {row["local_date"]: datetime.fromisoformat(row["local_date"]).date()
               for row in extreme_rows}

    def touched(rows: list[dict]) -> np.ndarray:
        """Test rows whose target day or feature lookback holds a flagged day."""
        by_client: dict[str, list[Any]] = {}
        for row in rows:
            if row["model_valid"]:
                by_client.setdefault(row["client_id"], []).append(
                    date_of[row["local_date"]]
                )
        mask = np.zeros(len(keys), dtype=bool)
        for i, (client, day) in enumerate(keys):
            for flagged_day in by_client.get(client, ()):
                if timedelta(0) <= day - flagged_day <= timedelta(days=MAX_LOOKBACK_DAYS):
                    mask[i] = True
        return mask

    threshold_rows = []
    relabeled = targets.copy()
    for client in sorted({row["client_id"] for row in extreme_rows}):
        if client not in peaks_by_client:
            continue
        flagged_days = {
            date_of[row["local_date"]]
            for row in extreme_rows if row["client_id"] == client
        }
        kept = [peak for day, peak in peaks_by_client[client] if day not in flagged_days]
        removed = len(peaks_by_client[client]) - len(kept)
        if not removed:
            continue
        refit = percentile_nearest_rank(kept, float(config["labels"]["threshold_percentile"]))
        flips = 0
        for i, (key_client, day) in enumerate(keys):
            if key_client == client:
                label = int(test_peaks[(client, day)] > refit)
                flips += int(label != targets[i])
                relabeled[i] = label
        threshold_rows.append(
            {
                "client_id": client,
                "flagged_training_days_removed": removed,
                "frozen_threshold_kw": thresholds[client],
                "refit_threshold_kw": refit,
                "test_labels_flipped": flips,
            }
        )
    _write_csv(
        output_dir / "threshold_sensitivity.csv",
        ["client_id", "flagged_training_days_removed", "frozen_threshold_kw",
         "refit_threshold_kw", "test_labels_flipped"],
        threshold_rows,
    )

    confirmed = [row for row in extreme_rows if row["confirmed_error"]]
    scenarios = {
        "frozen_final_test": (np.ones(len(keys), dtype=bool), targets),
        "confirmed_errors_removed": (~touched(confirmed), targets),
        "all_flagged_days_removed_upper_bound": (~touched(extreme_rows), relabeled),
    }
    sensitivity_rows = []
    for scenario, (mask, labels) in scenarios.items():
        kept_clients = [c for c, keep in zip(client_ids, mask) if keep]
        kept_dates = [d for d, keep in zip(dates, mask) if keep]
        for method in METHODS:
            scored = evaluate(
                labels[mask], probabilities[method][mask], kept_clients,
                kept_dates, budget_fraction,
            )
            sensitivity_rows.append(
                {
                    "scenario": scenario,
                    "method": method,
                    "rows_removed": int((~mask).sum()),
                    "labels_changed": int((labels[mask] != targets[mask]).sum()),
                    **{
                        field: scored[field]
                        for field in ("n", "positives", "average_precision",
                                      "brier", "alert_precision", "alert_recall")
                    },
                }
            )
    _write_csv(output_dir / "extreme_day_sensitivity.csv",
               list(sensitivity_rows[0]), sensitivity_rows)

    _plot_profiles(plots_dir / "cluster_profiles.png", clustering["centroids"],
                   cluster_sizes, interval_minutes)
    _plot_subgroups(
        plots_dir / "average_precision_by_cluster.png", subgroup_rows, "cluster",
        "Test average precision by training-profile cluster",
    )
    _plot_subgroups(
        plots_dir / "average_precision_by_regularity.png", subgroup_rows,
        "regularity", "Test average precision by training peak variability tertile",
    )
    _plot_bars(
        plots_dir / "permutation_importance.png",
        [row["feature"] for row in importance_rows],
        [row["importance_mean"] for row in importance_rows],
        [row["importance_std"] for row in importance_rows],
        "drop in test average precision when the feature is shuffled",
        f"HGB permutation importance (test split, n={len(keys):,}, "
        f"{repeats} repeats, bars = 1 SD)",
    )
    _plot_bars(
        plots_dir / "logistic_coefficients.png",
        [row["term"] for row in coefficient_rows],
        [row["coefficient"] for row in coefficient_rows],
        None,
        "coefficient (log-odds per training SD; weekday terms are indicators)",
        "Logistic regression coefficients (fitted on 2012–2013 training rows)",
    )

    finished = datetime.now(timezone.utc)
    outputs = {
        str(path.relative_to(output_dir)): {
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
        for path in sorted(output_dir.rglob("*"))
        if path.is_file() and path.name != "interpretation_record.json"
    }
    evidence_counts: dict[str, int] = {}
    for row in extreme_rows:
        evidence_counts[row["evidence"]] = evidence_counts.get(row["evidence"], 0) + 1
    record = {
        "record_version": 1,
        "analysis_kind": "post-test analysis; not a replacement final evaluation",
        "selection_id": ready["selection_id"],
        "final_test_generated_at_utc": final_record["generated_at_utc"],
        "test_ready_config_sha256": ready["config_sha256"],
        "primary_method": PRIMARY_METHOD,
        "clusters": {
            "rule": CLUSTER_RULE,
            "fit_period": f"{study['training_start']}..{study['training_end']}",
            "candidate_k": [row["k"] for row in clustering["summary"]],
            "chosen_k": clustering["k"],
            "sizes": cluster_sizes,
            "selection": clustering["summary"],
        },
        "regularity": {
            "rule": (
                "tertiles of the coefficient of variation of model-valid "
                "post-activation training daily peaks; defined after the final "
                "test from training data only"
            ),
            "difference_interval": (
                "irregular minus regular; calendar-week blocks resampled with "
                "replacement, clients held fixed, frozen alert decisions"
            ),
            "difference_replicates": difference_replicates,
        },
        "permutation_importance": {
            "model": "hgb", "split": "test", "scoring": "average_precision",
            "repeats": repeats, "seed": seed,
        },
        "extreme_days": {
            "rule": EXTREME_RULE,
            "flagged": len(extreme_rows),
            "evidence_counts": evidence_counts,
            "confirmed_errors": len(confirmed),
            "confirmed_errors_model_valid": sum(
                1 for row in confirmed if row["model_valid"]
            ),
            "lookback_days": MAX_LOOKBACK_DAYS,
        },
        "generated_at_utc": finished.isoformat(),
        "duration_seconds": round((finished - started).total_seconds(), 3),
        "estimators": {
            "package_version": __version__,
            "python": platform.python_version(),
            "dependencies": _package_versions(),
        },
        **_git_state(project_root),
        "outputs": outputs,
    }
    (output_dir / "interpretation_record.json").write_text(
        json.dumps(record, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    return record
