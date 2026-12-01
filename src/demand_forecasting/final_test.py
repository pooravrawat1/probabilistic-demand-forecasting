"""One-shot final test evaluation on July–December 2014."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import pickle
import platform
import shutil
import stat
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import average_precision_score, precision_recall_curve

from . import __version__
from .baselines import (
    fit_client_prevalence,
    fit_weekly_pattern,
    predict_client_prevalence,
    predict_weekly_pattern,
)
from .build import (
    _git_state,
    _package_versions,
    _schema,
    _sha256,
    _sql_string,
)
from .calibration import _logit, _platt_predict
from .experiment import assert_identical_keys
from .metrics import METRIC_DEFINITIONS, alert_ranking, evaluate
from .models import FAMILIES
from .selection import _load_examples, _write_predictions


NON_PAYLOAD_KEYS = (
    "config_sha256",
    "sign_off",
    "generated_at_utc",
    "duration_seconds",
    "git",
    "estimators",
    "outputs",
)

BOOTSTRAP_REPLICATES = 1000
PAIRED_PAIRS = (
    ("hgb", "logistic"),
    ("hgb", "weekly_pattern"),
    ("logistic", "weekly_pattern"),
    ("weekly_pattern", "client_prevalence"),
)
BOOTSTRAP_METRICS = ("average_precision", "brier", "alert_precision", "alert_recall")
TEST_SPLIT_LABEL = "test 2014-07-01–2014-12-31"


def _payload_hash(record: dict[str, Any]) -> str:
    payload = {
        key: value for key, value in record.items() if key not in NON_PAYLOAD_KEYS
    }
    # The hash covers the payload as frozen, before sign-off changed its status.
    payload["status"] = "ready_for_sign_off"
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def sign_off(selection_dir: Path, signed_by: str) -> dict[str, Any]:
    """Record human sign-off on the frozen test-ready configuration."""
    path = selection_dir / "test_ready.json"
    if not path.is_file():
        raise FileNotFoundError(f"Test-ready config not found: {path}")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record["status"] == "signed_off" or record["sign_off"].get("signed_by"):
        raise ValueError("Test-ready configuration is already signed off")
    if record["status"] != "ready_for_sign_off":
        raise ValueError(f"Unexpected test-ready status: {record['status']}")
    if _payload_hash(record) != record["config_sha256"]:
        raise ValueError("test_ready payload does not match its config_sha256")
    record["sign_off"] = {
        "signed_by": signed_by,
        "signed_at": datetime.now(timezone.utc).isoformat(),
        "config_sha256": record["config_sha256"],
    }
    record["status"] = "signed_off"
    path.write_text(
        json.dumps(record, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    return record


def _iso_weeks(dates: list[Any]) -> np.ndarray:
    return np.asarray(
        [f"{day.isocalendar().year}-W{day.isocalendar().week:02d}" for day in dates]
    )


def _bootstrap(
    probabilities: dict[str, np.ndarray],
    targets: np.ndarray,
    client_ids: list[str],
    dates: list[Any],
    budget_fraction: float,
    seed: int,
) -> tuple[dict[str, dict[str, np.ndarray]], dict[tuple[str, str], dict[str, np.ndarray]]]:
    """Paired calendar-week block bootstrap of AP/Brier/alert metrics."""
    weeks = _iso_weeks(dates)
    unique_weeks = sorted(set(weeks.tolist()))
    week_rows = {
        week: np.where(weeks == week)[0] for week in unique_weeks
    }
    n_blocks = len(unique_weeks)
    rng = np.random.default_rng(seed)
    methods = list(probabilities)
    distributions = {
        method: {metric: np.zeros(BOOTSTRAP_REPLICATES) for metric in BOOTSTRAP_METRICS}
        for method in methods
    }
    for replicate in range(BOOTSTRAP_REPLICATES):
        sampled = rng.integers(0, n_blocks, n_blocks)
        rows = np.concatenate(
            [week_rows[unique_weeks[block]] for block in sampled]
        )
        y = targets[rows]
        positives = int(y.sum())
        n = len(rows)
        alert_count = math.ceil(Fraction(str(budget_fraction)) * n)
        clients_res = [client_ids[int(i)] for i in rows]
        dates_res = [dates[int(i)] for i in rows]
        for method in methods:
            p = probabilities[method][rows]
            distributions[method]["average_precision"][replicate] = (
                average_precision_score(y, p) if positives else 0.0
            )
            distributions[method]["brier"][replicate] = float(
                np.mean((p - y) ** 2)
            )
            ranks = alert_ranking(p, clients_res, dates_res)
            tp = int(np.logical_and(ranks <= alert_count, y == 1).sum())
            distributions[method]["alert_precision"][replicate] = tp / alert_count
            distributions[method]["alert_recall"][replicate] = (
                tp / positives if positives else 0.0
            )
    paired = {}
    for left, right in PAIRED_PAIRS:
        paired[(left, right)] = {
            metric: distributions[left][metric] - distributions[right][metric]
            for metric in BOOTSTRAP_METRICS
        }
    return distributions, paired


def _plot_pr_curves(path: Path, curves: dict[str, tuple], prevalence: float,
                    n: int, positives: int) -> None:
    fig, ax = plt.subplots(figsize=(7, 6))
    for method, (recall, precision, ap) in curves.items():
        ax.plot(recall, precision, label=f"{method} (AP {ap:.3f})")
    ax.axhline(prevalence, linestyle="--", color="gray", label="prevalence")
    ax.set_xlabel("recall")
    ax.set_ylabel("precision")
    ax.set_title(f"Precision–recall on {TEST_SPLIT_LABEL} (n={n:,}, positives={positives:,})")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _plot_reliability(path: Path, binned: dict[str, list[tuple]],
                      n: int, positives: int) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11, 9), sharex=True, sharey=True)
    for ax, (method, bins) in zip(axes.flat, sorted(binned.items())):
        xs = [entry[0] for entry in bins if entry[2] > 0]
        ys = [entry[1] for entry in bins if entry[2] > 0]
        sizes = [max(20.0, entry[2] / 200.0) for entry in bins if entry[2] > 0]
        ax.scatter(xs, ys, s=sizes)
        counts = [entry[2] for entry in bins if entry[2] > 0]
        for x, y, count in zip(xs, ys, counts):
            ax.annotate(str(count), (x, y), fontsize=6, alpha=0.7)
        ax.plot([0, 1], [0, 1], linestyle="--", color="gray")
        ax.set_xlabel("mean predicted probability")
        ax.set_ylabel("observed frequency")
        ax.set_title(method)
    fig.suptitle(f"Reliability (10 bins) on {TEST_SPLIT_LABEL} (n={n:,}, positives={positives:,})")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _plot_prevalence(path: Path, labeled_path: Path, config: dict[str, Any]) -> bool:
    if not labeled_path.is_file():
        return False
    connection = duckdb.connect()
    try:
        rows = connection.execute(f"""
            SELECT
                date_trunc('week', target_date)::DATE AS week,
                split,
                avg(target::DOUBLE) AS prevalence
            FROM read_parquet({_sql_string(labeled_path)})
            GROUP BY week, split
            ORDER BY week
        """).fetchall()
    finally:
        connection.close()
    by_split: dict[str, list[tuple]] = {}
    for week, split, prevalence in rows:
        by_split.setdefault(split, []).append((week, float(prevalence)))
    fig, ax = plt.subplots(figsize=(11, 5))
    colors = {
        "train": "gray", "selection": "tab:blue",
        "calibration": "tab:orange", "test": "tab:red",
    }
    for split, entries in by_split.items():
        ax.plot([e[0] for e in entries], [e[1] for e in entries],
                color=colors.get(split), linewidth=1.2, label=split)
    study = config["study"]
    bounds = [
        ("train", "training_start", "training_end"),
        ("selection", "selection_start", "selection_end"),
        ("calibration", "calibration_start", "calibration_end"),
        ("test", "test_start", "test_end"),
    ]
    for split, start_key, end_key in bounds:
        ax.axvspan(
            np.datetime64(study[start_key]), np.datetime64(study[end_key]),
            alpha=0.08, color=colors[split],
        )
        ax.text(np.datetime64(study[start_key]), ax.get_ylim()[1] * 0.95,
                split, fontsize=8, color=colors[split])
    ax.set_xlabel("week")
    ax.set_ylabel("weekly spike prevalence")
    ax.set_title("Weekly spike prevalence by split, 2012–2014")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return True


def _plot_comparison(path: Path, methods: list[str], points: dict,
                     cis: dict, n: int, positives: int) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 5))
    for ax, metric in zip(axes, ("average_precision", "alert_precision")):
        x = np.arange(len(methods))
        values = [points[method][metric] for method in methods]
        low = [values[i] - cis[(methods[i], metric)][0] for i in range(len(methods))]
        high = [cis[(methods[i], metric)][1] - values[i] for i in range(len(methods))]
        ax.bar(x, values, yerr=[low, high], capsize=4,
               color=["#4c78a8", "#f58518", "#54a24b", "#b279a2"])
        ax.set_xticks(x)
        ax.set_xticklabels(methods, rotation=20, ha="right")
        ax.set_ylabel(metric.replace("_", " "))
        ax.set_title(f"{metric.replace('_', ' ')} with 95% bootstrap CI")
    fig.suptitle(f"Method comparison on {TEST_SPLIT_LABEL} (n={n:,}, positives={positives:,})")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def evaluate_test(
    selection_dir: Path,
    examples_dir: Path,
    config: dict[str, Any],
    *,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Score every frozen method once on the July–December 2014 test split."""
    ready_path = selection_dir / "test_ready.json"
    examples_path = examples_dir / "modeling_examples.parquet"
    for path in (ready_path, examples_path):
        if not path.is_file():
            raise FileNotFoundError(f"Input not found: {path}")
    project_root = (project_root or Path.cwd()).resolve()
    ready = json.loads(ready_path.read_text(encoding="utf-8"))

    # Every pre-check runs before a single test row is loaded.
    final_dir = selection_dir / "final_test"
    if final_dir.exists():
        raise ValueError("final test already run")
    study = config["study"]
    test_bounds = f"{study['test_start']}..{study['test_end']}"
    if study["test_end"] != ready["split_boundaries"]["test"]:
        raise ValueError("Configured test_end differs from the test-ready record")
    if ready["status"] != "signed_off" or not ready["sign_off"].get("signed_by"):
        raise ValueError("test_ready.json is not signed off")
    if _payload_hash(ready) != ready["config_sha256"]:
        raise ValueError("test_ready payload does not match its config_sha256")
    if ready["sign_off"].get("config_sha256") != ready["config_sha256"]:
        raise ValueError("sign-off hash does not match test_ready config_sha256")
    if _sha256(examples_path) != ready["data"]["modeling_examples_sha256"]:
        raise ValueError(
            "modeling_examples.parquet hash differs from the test-ready record"
        )
    for family in FAMILIES:
        pickle_path = selection_dir / "selected" / f"{family}.pkl"
        if _sha256(pickle_path) != ready["selected"][family]["pickle_sha256"]:
            raise ValueError(
                f"Pickle for {family} does not match the test-ready record"
            )

    started = datetime.now(timezone.utc)
    budget_fraction = float(ready["alert_budget_fraction"])
    seed = int(ready.get("random_seed") or config.get("run", {}).get("random_seed", 0))
    strength = next(
        float(method["weekly_smoothing_strength"])
        for method in ready["compared_methods"]
        if method["model_id"] == "weekly_pattern"
    )

    connection = duckdb.connect()
    try:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        # Only train (baseline fitting) and test (scoring) rows are loaded.
        data = _load_examples(connection, examples_path, ("train", "test"))
    finally:
        connection.close()

    is_train = np.asarray([s == "train" for s in data["splits"]])
    is_test = np.asarray([s == "test" for s in data["splits"]])
    train_clients = [c for c, f in zip(data["client_ids"], is_train) if f]
    train_targets = [int(t) for t, f in zip(data["targets"], is_train) if f]
    train_weekdays = [
        int(w) for w, f in zip(data["features"]["target_iso_weekday"], is_train) if f
    ]
    test_index = np.where(is_test)[0]
    test_clients = [c for c, f in zip(data["client_ids"], is_test) if f]
    test_dates = [d for d, f in zip(data["target_dates"], is_test) if f]
    test_targets = data["targets"][is_test]
    test_weekdays = [
        int(w) for w, f in zip(data["features"]["target_iso_weekday"], is_test) if f
    ]

    client_rates = fit_client_prevalence(train_clients, train_targets)
    weekday_table, client_prior = fit_weekly_pattern(
        train_clients, train_weekdays, train_targets, strength
    )

    probabilities: dict[str, np.ndarray] = {
        "client_prevalence": predict_client_prevalence(test_clients, client_rates),
        "weekly_pattern": predict_weekly_pattern(
            test_clients, test_weekdays, weekday_table, client_prior
        ),
    }
    calibrated: dict[str, np.ndarray] = {}
    for family in FAMILIES:
        model = pickle.loads(
            (selection_dir / "selected" / f"{family}.pkl").read_bytes()
        )
        features = ready["feature_sets"][family]
        x = np.column_stack(
            [data["features"][name][test_index] for name in features]
        )
        probabilities[family] = model.predict_proba(x)[:, 1]
        calibrator = ready["calibration"]["models"][family]
        calibrated[family] = _platt_predict(
            _logit(probabilities[family]),
            calibrator["slope"],
            calibrator["intercept"],
        )

    predictions_by_model = {
        method: {
            "client_ids": test_clients,
            "target_dates": test_dates,
            "splits": ["test"] * len(test_dates),
            "targets": test_targets,
        }
        for method in probabilities
    }
    assert_identical_keys(predictions_by_model)

    methods = ["client_prevalence", "weekly_pattern", "logistic", "hgb"]
    metrics_rows: list[dict[str, Any]] = []
    for method in methods:
        raw = evaluate(
            test_targets, probabilities[method], test_clients, test_dates,
            budget_fraction,
        )
        primary = method in ("client_prevalence", "weekly_pattern") or not ready[
            "calibration"
        ]["models"].get(method, {}).get("use_calibration", False)
        metrics_rows.append(
            {
                "method": method,
                "probability_kind": "raw",
                "primary": primary,
                **raw,
            }
        )
        if method in calibrated:
            platt = evaluate(
                test_targets, calibrated[method], test_clients, test_dates,
                budget_fraction,
            )
            metrics_rows.append(
                {
                    "method": method,
                    "probability_kind": "platt",
                    "primary": not primary,
                    **platt,
                }
            )

    distributions, paired_diffs = _bootstrap(
        {method: probabilities[method] for method in methods},
        test_targets,
        test_clients,
        test_dates,
        budget_fraction,
        seed,
    )

    # All scoring is done. Outputs are staged and renamed into the run-once
    # directory only after everything is written, so a crash cannot leave a
    # partial final_test/ that blocks the single permitted run.
    published_dir = final_dir
    final_dir = selection_dir / "final_test.partial"
    if final_dir.exists():
        shutil.rmtree(final_dir)
    final_dir.mkdir(parents=True)
    plots_dir = final_dir / "plots"
    plots_dir.mkdir()

    predictions_path = final_dir / "test_predictions.parquet"
    connection = duckdb.connect()
    try:
        connection.execute("SET threads = 1")
        connection.execute("SET preserve_insertion_order = true")
        _write_predictions(
            connection,
            predictions_path,
            ready["selection_id"],
            {
                method: {
                    **predictions_by_model[method],
                    "probabilities": probabilities[method],
                    **(
                        {
                            "calibrated": calibrated[method],
                            "rank_probabilities": (
                                calibrated[method]
                                if ready["calibration"]["models"][method][
                                    "use_calibration"
                                ]
                                else probabilities[method]
                            ),
                        }
                        if method in calibrated
                        else {}
                    ),
                }
                for method in methods
            },
            budget_fraction,
        )
        schemas = {"test_predictions": _schema(connection, predictions_path)}
    finally:
        connection.close()

    metric_fields = [
        "method", "probability_kind", "primary", "n", "positives", "negatives",
        "prevalence", "average_precision", "brier", "alert_budget_fraction",
        "alert_count", "alert_true_positives", "alert_precision",
        "alert_recall", "cutoff_probability", "tied_at_cutoff_total",
        "tied_at_cutoff_alerted",
    ]
    metrics_json = [
        {field: row[field] for field in metric_fields} for row in metrics_rows
    ]
    with (final_dir / "test_metrics.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(metric_fields)
        for row in metrics_rows:
            writer.writerow([row[field] for field in metric_fields])
    (final_dir / "test_metrics.json").write_text(
        json.dumps(metrics_json, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    point = {
        row["method"]: row
        for row in metrics_rows
        if row["probability_kind"] == "raw"
    }
    ci: dict[tuple[str, str], tuple[float, float]] = {}
    bootstrap_rows = []
    for method in methods:
        for metric in BOOTSTRAP_METRICS:
            dist = distributions[method][metric]
            low, high = np.percentile(dist, [2.5, 97.5])
            ci[(method, metric)] = (float(low), float(high))
            bootstrap_rows.append(
                {
                    "method": method,
                    "metric": metric,
                    "point": point[method][metric],
                    "ci_low": float(low),
                    "ci_high": float(high),
                    "replicates": BOOTSTRAP_REPLICATES,
                }
            )
    with (final_dir / "bootstrap_intervals.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["method", "metric", "point", "ci_low", "ci_high", "replicates"]
        )
        for row in bootstrap_rows:
            writer.writerow(
                [row["method"], row["metric"], row["point"],
                 row["ci_low"], row["ci_high"], row["replicates"]]
            )

    paired_rows = []
    for (left, right), diffs in paired_diffs.items():
        for metric, dist in diffs.items():
            low, high = np.percentile(dist, [2.5, 97.5])
            paired_rows.append(
                {
                    "pair": f"{left}-{right}",
                    "metric": metric,
                    "point": point[left][metric] - point[right][metric],
                    "ci_low": float(low),
                    "ci_high": float(high),
                    "share_positive": float((dist > 0).mean()),
                    "replicates": BOOTSTRAP_REPLICATES,
                }
            )
    with (final_dir / "paired_differences.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["pair", "metric", "point", "ci_low", "ci_high",
             "share_positive", "replicates"]
        )
        for row in paired_rows:
            writer.writerow(
                [row["pair"], row["metric"], row["point"], row["ci_low"],
                 row["ci_high"], row["share_positive"], row["replicates"]]
            )

    n = len(test_dates)
    positives = int(test_targets.sum())
    prevalence = positives / n

    _plot_pr_curves(
        plots_dir / "pr_curves.png",
        {
            method: (
                precision_recall_curve(test_targets, probabilities[method])[1],
                precision_recall_curve(test_targets, probabilities[method])[0],
                point[method]["average_precision"],
            )
            for method in methods
        },
        prevalence,
        n,
        positives,
    )
    binned = {}
    for method in methods:
        edges = np.linspace(0, 1, 11)
        assignments = np.clip(
            np.digitize(probabilities[method], edges) - 1, 0, 9
        )
        entries = []
        for bucket in range(10):
            mask = assignments == bucket
            count = int(mask.sum())
            entries.append(
                (
                    float(probabilities[method][mask].mean()) if count else float(
                        edges[bucket] + 0.05
                    ),
                    float(test_targets[mask].mean()) if count else float("nan"),
                    count,
                )
            )
        binned[method] = entries
    _plot_reliability(plots_dir / "reliability.png", binned, n, positives)
    prevalence_plot = _plot_prevalence(
        plots_dir / "prevalence_over_time.png",
        examples_dir.parent / "labels" / "labeled_days.parquet",
        config,
    )
    _plot_comparison(
        plots_dir / "model_comparison.png", methods, point, ci, n, positives
    )

    finished = datetime.now(timezone.utc)
    outputs = {}
    for path in sorted(final_dir.rglob("*")):
        if path.is_file():
            outputs[str(path.relative_to(final_dir))] = {
                "path": str((published_dir / path.relative_to(final_dir)).resolve()),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
    record = {
        "record_version": 1,
        "selection_id": ready["selection_id"],
        "test_ready_config_sha256": ready["config_sha256"],
        "sign_off": ready["sign_off"],
        "data": {
            "modeling_examples_sha256": ready["data"]["modeling_examples_sha256"],
            "examples_manifest_sha256": ready["data"]["examples_manifest_sha256"],
        },
        "test": {
            "split": "test",
            "bounds": test_bounds,
            "n": n,
            "positives": positives,
            "negatives": n - positives,
            "prevalence": round(prevalence, 6),
        },
        "methods": methods,
        "bootstrap": {
            "replicates": BOOTSTRAP_REPLICATES,
            "block": "ISO calendar week of target_date",
            "paired": "shared block draws across methods",
            "seed": seed,
        },
        "generated_at_utc": finished.isoformat(),
        "duration_seconds": round((finished - started).total_seconds(), 3),
        "estimators": {
            "package_version": __version__,
            "python": platform.python_version(),
            "dependencies": _package_versions(),
        },
        "prevalence_plot": prevalence_plot,
        "post_test_statement": (
            "no retuning after test; any later exploratory model is post-test "
            "analysis, not a replacement final evaluation"
        ),
        **_git_state(project_root),
        "outputs": outputs,
    }
    # The record is excluded from its own checksum table (self-reference).
    record_path = final_dir / "final_test_record.json"
    record_path.write_text(
        json.dumps(record, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    # Freeze the directory contents: the final run must be immutable.
    for path in sorted(final_dir.rglob("*")):
        if path.is_file():
            path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    final_dir.rename(published_dir)
    return record
