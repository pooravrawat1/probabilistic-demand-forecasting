from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from demand_forecasting.build import _sha256
from demand_forecasting.interpretation import (
    classify_extreme_day,
    cluster_clients,
    group_difference,
    normalize_profiles,
    regularity_groups,
    subgroup_metrics,
)
from demand_forecasting.reproduce import compare_runs, reproduce


CONFIG = {
    "run": {"random_seed": 42},
    "source": {"member": "LD2011_2014.txt"},
    "audit": {
        "interval_minutes": 360,
        "expected_intervals_per_day": 4,
        "activation_window_days": 14,
        "activation_positive_days": 10,
        "exclude_dst_transition_days": True,
        "extreme_median_multiplier": 2.0,
        "extreme_p99_multiplier": 1.5,
    },
    "study": {
        "training_start": "2013-01-01",
        "training_end": "2013-12-31",
        "minimum_valid_training_days": 180,
        "selection_start": "2014-01-01",
        "selection_end": "2014-02-28",
        "calibration_start": "2014-03-01",
        "calibration_end": "2014-04-30",
        "test_start": "2014-05-01",
        "test_end": "2014-06-30",
    },
    "labels": {"threshold_estimator": "nearest_rank", "threshold_percentile": 0.9},
    "examples": {
        "history_window_days": 14,
        "min_history_valid_days": 12,
        "weekly_lag_max_weeks": 4,
        "high_use_percentile": 0.75,
    },
    "experiment": {
        "evaluation_splits": ["selection"],
        "alert_budget_fraction": 0.10,
        "weekly_smoothing_strength": 10.0,
    },
    "models": {
        "selection_metric": "average_precision",
        "max_iter_logistic": 500,
        "hgb_max_iter": 20,
        "logistic_C": [1.0],
        "hgb_learning_rate": [0.1],
        "hgb_max_leaf_nodes": [15],
        "hgb_min_samples_leaf": [50],
        "hgb_l2_regularization": 1.0,
        "calibration_method": "platt",
        "calibration_cv_folds": 3,
    },
    "interpretation": {
        "cluster_k": [2, 3],
        "stability_bootstraps": 10,
        "permutation_repeats": 2,
        "example_count": 3,
        "difference_replicates": 20,
    },
}
CLIENTS = [f"MT_{index:03d}" for index in range(1, 11)]
SHAPES = ((0.4, 0.7, 1.0, 0.6), (1.0, 0.5, 0.3, 0.8))
EXTREME = ("MT_003", date(2013, 6, 12))
FALL_DST = date(2013, 10, 27)


def write_source(path: Path) -> None:
    """Persistent daily levels with a weekday effect and two profile shapes."""
    rng = np.random.default_rng(7)
    level = np.zeros(len(CLIENTS))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["", *CLIENTS])
        day = date(2013, 1, 1)
        while day <= date(2014, 6, 30):
            level = 0.8 * level + rng.normal(0, 0.12, len(CLIENTS))
            weekday = 0.15 if day.isoweekday() <= 5 else -0.1
            for interval in range(4):
                stamp = datetime.combine(day, datetime.min.time()) + timedelta(
                    hours=6 * (interval + 1)
                )
                values = []
                for index, client in enumerate(CLIENTS):
                    base = 20.0 * (index + 1)
                    kw = base * SHAPES[index % 2][interval] * math.exp(
                        level[index] + weekday + rng.normal(0, 0.03)
                    )
                    if (client, day) == EXTREME and interval == 2:
                        kw = base * 12
                    if day == FALL_DST and interval == 0:
                        kw *= 2
                    values.append(f"{kw:.6f}".replace(".", ","))
                writer.writerow([stamp.isoformat(sep=" "), *values])
            day += timedelta(days=1)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class SyntheticEndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / "source.txt"
        write_source(cls.source)
        cls.records = [
            reproduce(
                CONFIG, cls.root / name, "Test Runner", source=cls.source,
                log=lambda message: None,
            )
            for name in ("first", "second")
        ]
        cls.selection_dir = Path(cls.records[0]["selection_dir"])
        cls.analysis = cls.selection_dir / "interpretation"

    @classmethod
    def tearDownClass(cls) -> None:
        for path in cls.root.rglob("*"):
            if path.is_file():
                path.chmod(0o644)
        cls.temporary.cleanup()

    def test_every_stage_ran_and_wrote_outputs(self) -> None:
        self.assertEqual(
            list(self.records[0]["stage_seconds"]),
            ["audit", "build-data", "build-labels", "build-examples",
             "run-baselines", "select-models", "calibrate-models", "sign-off",
             "evaluate-test", "interpret"],
        )
        record = json.loads(
            (self.analysis / "interpretation_record.json").read_text()
        )
        for name, entry in record["outputs"].items():
            self.assertEqual(_sha256(self.analysis / name), entry["sha256"], name)
        for name in (
            "client_groups.csv", "cluster_selection.csv", "subgroup_metrics.csv",
            "client_metrics.csv", "logistic_coefficients.csv",
            "permutation_importance.csv", "alert_outcome_summary.csv",
            "alert_examples.csv", "extreme_day_evidence.csv",
            "threshold_sensitivity.csv", "extreme_day_sensitivity.csv",
            "plots/cluster_profiles.png", "plots/permutation_importance.png",
        ):
            self.assertIn(name, record["outputs"])

    def test_reproduction_refuses_to_reuse_a_work_directory(self) -> None:
        with self.assertRaisesRegex(ValueError, "already holds"):
            reproduce(CONFIG, self.root / "first", "Test Runner", source=self.source)

    def test_two_reproductions_match(self) -> None:
        result = compare_runs(
            self.selection_dir, Path(self.records[1]["selection_dir"])
        )
        mismatches = [entry for entry in result["checks"] if not entry["match"]]
        self.assertEqual(mismatches, [])
        self.assertGreater(len(result["checks"]), 20)

    def test_final_test_outputs_are_unchanged_by_interpretation(self) -> None:
        final_dir = self.selection_dir / "final_test"
        record = json.loads((final_dir / "final_test_record.json").read_text())
        for name, entry in record["outputs"].items():
            self.assertEqual(_sha256(final_dir / name), entry["sha256"], name)

    def test_subgroups_partition_the_frozen_test_rows(self) -> None:
        frozen = {
            row["method"]: row
            for row in _rows(self.selection_dir / "final_test" / "test_metrics.csv")
            if row["probability_kind"] == "raw"
        }
        rows = _rows(self.analysis / "subgroup_metrics.csv")
        clients = _rows(self.analysis / "client_metrics.csv")
        for method, reference in frozen.items():
            for grouping in ("cluster", "regularity"):
                selected = [
                    row for row in rows
                    if row["method"] == method and row["grouping"] == grouping
                ]
                for field, target in (
                    ("n", "n"), ("positives", "positives"),
                    ("alerts", "alert_count"),
                    ("alert_true_positives", "alert_true_positives"),
                ):
                    self.assertEqual(
                        sum(int(row[field]) for row in selected),
                        int(reference[target]),
                    )
            per_client = [row for row in clients if row["method"] == method]
            self.assertEqual(
                sum(int(row["n"]) for row in per_client), int(reference["n"])
            )
        sensitivity = {
            (row["scenario"], row["method"]): row
            for row in _rows(self.analysis / "extreme_day_sensitivity.csv")
        }
        for method, reference in frozen.items():
            row = sensitivity[("frozen_final_test", method)]
            for field in ("average_precision", "brier", "alert_precision"):
                self.assertAlmostEqual(float(row[field]), float(reference[field]))

    def test_groups_use_every_eligible_client_once(self) -> None:
        groups = _rows(self.analysis / "client_groups.csv")
        self.assertEqual([row["client_id"] for row in groups], CLIENTS)
        by_shape = {row["client_id"]: row["cluster"] for row in groups}
        self.assertEqual(len({by_shape[c] for c in CLIENTS[0::2]}), 1)
        self.assertEqual(len({by_shape[c] for c in CLIENTS[1::2]}), 1)
        self.assertNotEqual(by_shape[CLIENTS[0]], by_shape[CLIENTS[1]])

    def test_extreme_days_are_classified_and_only_errors_are_confirmed(self) -> None:
        evidence = {
            (row["client_id"], row["local_date"]): row
            for row in _rows(self.analysis / "extreme_day_evidence.csv")
        }
        injected = evidence[(EXTREME[0], EXTREME[1].isoformat())]
        self.assertEqual(injected["evidence"], "isolated_peak")
        self.assertEqual(injected["confirmed_error"], "False")
        for row in evidence.values():
            self.assertEqual(
                row["confirmed_error"] == "True",
                row["local_date"] == FALL_DST.isoformat(),
            )
        scenarios = _rows(self.analysis / "extreme_day_sensitivity.csv")
        confirmed = [
            row for row in scenarios if row["scenario"] == "confirmed_errors_removed"
        ]
        # Transition days are never modeled, so removing them changes nothing.
        self.assertTrue(all(row["rows_removed"] == "0" for row in confirmed))


class InterpretationUnitTest(unittest.TestCase):
    def test_normalize_profiles(self) -> None:
        result = normalize_profiles(np.array([[1.0, 3.0], [0.0, 0.0]]))
        self.assertEqual(result.tolist(), [[0.5, 1.5], [0.0, 0.0]])

    def test_cluster_clients_recovers_separated_groups(self) -> None:
        rng = np.random.default_rng(0)
        profiles = np.vstack(
            [
                np.array([1.0, 0.0, 0.0]) + rng.normal(0, 0.01, (12, 3)),
                np.array([0.0, 1.0, 0.0]) + rng.normal(0, 0.01, (8, 3)),
                np.array([0.0, 0.0, 1.0]) + rng.normal(0, 0.01, (4, 3)),
            ]
        )
        result = cluster_clients(profiles, [2, 3, 4, 99], seed=1, bootstraps=5)
        self.assertEqual(result["k"], 3)
        self.assertEqual([row["k"] for row in result["summary"]], [2, 3, 4])
        self.assertEqual(result["labels"].tolist(), [0] * 12 + [1] * 8 + [2] * 4)
        chosen = next(row for row in result["summary"] if row["chosen"])
        self.assertAlmostEqual(chosen["stability_ari_mean"], 1.0)

    def test_regularity_groups_are_tertiles_with_stable_ties(self) -> None:
        groups = regularity_groups(
            {"a": 0.1, "b": 0.1, "c": 0.3, "d": 0.2, "e": 0.9, "f": 0.5}
        )
        self.assertEqual(
            groups,
            {"a": "regular", "b": "regular", "d": "intermediate",
             "c": "intermediate", "f": "irregular", "e": "irregular"},
        )

    def test_subgroup_metrics_hand_calculated(self) -> None:
        rows = subgroup_metrics(
            ["x", "x", "x", "y", "y"],
            ["c1", "c1", "c2", "c3", "c3"],
            np.array([1, 0, 1, 0, 0]),
            np.array([0.9, 0.2, 0.4, 0.5, 0.1]),
            np.array([1, 0, 0, 1, 0]),
        )
        x, y = rows
        self.assertEqual((x["clients"], x["n"], x["positives"], x["alerts"]), (2, 3, 2, 1))
        self.assertEqual(x["average_precision"], 1.0)
        self.assertAlmostEqual(x["brier"], (0.01 + 0.04 + 0.36) / 3)
        self.assertEqual((x["alert_precision"], x["alert_recall"]), (1.0, 0.5))
        self.assertIsNone(y["average_precision"])
        self.assertIsNone(y["alert_recall"])
        self.assertEqual(y["alert_precision"], 0.0)

    def test_group_difference_point_and_determinism(self) -> None:
        targets = np.array([1, 0, 1, 0, 1, 0, 0, 1])
        probabilities = np.array([0.9, 0.1, 0.2, 0.8, 0.7, 0.3, 0.4, 0.6])
        alerts = np.array([1, 0, 0, 1, 1, 0, 0, 0])
        first = np.array([True] * 4 + [False] * 4)
        weeks = np.array(["a", "b"] * 4)
        arguments = (first, ~first, targets, probabilities, alerts, weeks, 30, 3)
        rows = {row["metric"]: row for row in group_difference(*arguments)}
        self.assertAlmostEqual(rows["average_precision"]["point"], 5 / 6 - 1.0)
        self.assertAlmostEqual(
            rows["brier"]["point"],
            (0.01 + 0.01 + 0.64 + 0.64) / 4 - (0.09 + 0.09 + 0.16 + 0.16) / 4,
        )
        self.assertAlmostEqual(rows["alert_precision"]["point"], 0.5 - 1.0)
        self.assertAlmostEqual(rows["alert_recall"]["point"], 0.5 - 0.5)
        self.assertLessEqual(rows["brier"]["ci_low"], rows["brier"]["ci_high"])
        self.assertEqual(group_difference(*arguments), list(rows.values()))

    def test_classify_extreme_day(self) -> None:
        quiet = [1.0] * 8
        self.assertEqual(
            classify_extreme_day([*quiet, 9.0, *quiet], 5.0, False)["evidence"],
            "isolated_peak",
        )
        self.assertEqual(
            classify_extreme_day([1.0, 0.0, 0.0, 9.0, *quiet], 5.0, False)["evidence"],
            "suspected_catch_up",
        )
        self.assertEqual(
            classify_extreme_day([1.0, 9.0, 9.0, 9.0, 1.0], 5.0, False)["evidence"],
            "sustained_high_load",
        )
        dst = classify_extreme_day([1.0, 9.0, 9.0, 9.0, 1.0], 5.0, True)
        self.assertEqual((dst["evidence"], dst["confirmed_error"]), ("dst_aggregate", True))
        self.assertFalse(
            classify_extreme_day([1.0, 0.0, 9.0], 5.0, False)["confirmed_error"]
        )


if __name__ == "__main__":
    unittest.main()
