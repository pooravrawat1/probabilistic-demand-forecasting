from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

import duckdb
import numpy as np

from demand_forecasting.final_test import (
    _iso_weeks,
    _payload_hash,
    evaluate_test,
    sign_off,
)
from demand_forecasting.calibration import calibrate_models
from demand_forecasting.models import FEATURE_SETS
from demand_forecasting.selection import select_models


FEATURE_NAMES = FEATURE_SETS["all"]


def _range(start: date, end: date) -> list[date]:
    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


class FinalTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.examples_dir = self.root / "examples"
        self.examples_dir.mkdir()
        self.output_root = self.root / "experiments"
        self.config = {
            "run": {"random_seed": 42},
            "study": {
                "training_start": "2024-01-01",
                "training_end": "2024-03-31",
                "selection_start": "2024-04-01",
                "selection_end": "2024-04-30",
                "calibration_start": "2024-05-01",
                "calibration_end": "2024-05-31",
                "test_start": "2024-06-01",
                "test_end": "2024-06-30",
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
                "logistic_C": [0.1],
                "hgb_learning_rate": [0.1],
                "hgb_max_leaf_nodes": [15],
                "hgb_min_samples_leaf": [50],
                "hgb_l2_regularization": 1.0,
                "calibration_method": "platt",
                "calibration_cv_folds": 3,
            },
        }

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _split(self, day: date) -> str:
        if day <= date(2024, 3, 31):
            return "train"
        if day <= date(2024, 4, 30):
            return "selection"
        if day <= date(2024, 5, 31):
            return "calibration"
        return "test"

    def _write_examples(
        self, *, seed: int = 0, corrupt: set[str] | None = None
    ) -> None:
        corrupt = corrupt or set()
        rng = np.random.default_rng(seed)
        numeric = [
            name for name in FEATURE_NAMES if name not in (
                "target_iso_weekday", "target_is_weekend", "target_month",
                "target_month_sin", "target_month_cos",
            )
        ]
        rows = []
        for client_id in ("MT_A", "MT_B", "MT_C", "MT_D"):
            offset = rng.standard_normal()
            for day in _range(date(2024, 1, 1), date(2024, 6, 30)):
                split = self._split(day)
                lag1 = rng.standard_normal() + offset
                features = {name: rng.standard_normal() for name in numeric}
                features["lag1_peak_rel"] = lag1
                if split in corrupt:
                    target = int(rng.random() < 0.9)
                else:
                    probability = 1 / (1 + math.exp(-2 * lag1))
                    target = int(rng.random() < probability)
                weekday = day.isoweekday()
                month_angle = 2 * math.pi * (day.month - 1) / 12
                values = {
                    "target_iso_weekday": weekday,
                    "target_is_weekend": int(weekday >= 6),
                    "target_month": day.month,
                    "target_month_sin": math.sin(month_angle),
                    "target_month_cos": math.cos(month_angle),
                    **features,
                }
                rows.append(
                    (client_id, day, split, target)
                    + tuple(values[name] for name in FEATURE_NAMES)
                )
        connection = duckdb.connect()
        try:
            connection.execute("SET threads = 1")
            columns = (
                "client_id VARCHAR, target_date DATE, split VARCHAR, "
                "target TINYINT, " + ", ".join(
                    f"{name} DOUBLE" for name in FEATURE_NAMES
                )
            )
            connection.execute(f"CREATE TEMP TABLE stage ({columns})")
            placeholders = ", ".join("?" * (4 + len(FEATURE_NAMES)))
            connection.executemany(
                f"INSERT INTO stage VALUES ({placeholders})", rows
            )
            connection.execute(
                "COPY (SELECT * FROM stage ORDER BY client_id, target_date) "
                f"TO '{self.examples_dir / 'modeling_examples.parquet'}' "
                "(FORMAT PARQUET)"
            )
        finally:
            connection.close()
        (self.examples_dir / "examples_manifest.json").write_text(
            json.dumps(
                {
                    "policy": "test policy text",
                    "inputs": {
                        "source_sha256": "fakesource",
                        "client_day_parquet": {"sha256": "fake"},
                    },
                }
            ),
            encoding="utf-8",
        )
        # Minimal labeled_days fixture for the prevalence plot.
        labeled = [
            (row[0], row[1], row[2], row[3])
            for row in rows
            if row[2] == "train" and row[1] <= date(2024, 1, 7)
        ]
        connection = duckdb.connect()
        try:
            connection.execute(
                "CREATE TEMP TABLE labeled ("
                "client_id VARCHAR, target_date DATE, split VARCHAR, "
                "target TINYINT)"
            )
            connection.executemany(
                "INSERT INTO labeled VALUES (?, ?, ?, ?)", labeled
            )
            labels_dir = self.examples_dir.parent / "labels"
            labels_dir.mkdir(exist_ok=True)
            connection.execute(
                f"COPY (SELECT * FROM labeled) "
                f"TO '{labels_dir / 'labeled_days.parquet'}' (FORMAT PARQUET)"
            )
        finally:
            connection.close()

    def _pipeline(self) -> tuple[dict, Path]:
        self._write_examples()
        selection = select_models(
            self.examples_dir, self.output_root, self.config,
            project_root=Path.cwd(),
        )
        selection_dir = self.output_root / selection["selection_id"]
        calibrate_models(
            selection_dir, self.examples_dir, self.config,
            project_root=Path.cwd(),
        )
        return selection, selection_dir

    def _signed(self) -> tuple[dict, Path]:
        selection, selection_dir = self._pipeline()
        sign_off(selection_dir, "Test User")
        return selection, selection_dir

    def _metrics(self, selection_dir: Path) -> list[dict]:
        with (selection_dir / "final_test" / "test_metrics.csv").open() as handle:
            return list(csv.DictReader(handle))

    def test_sign_off(self) -> None:
        _, selection_dir = self._pipeline()
        record = sign_off(selection_dir, "Poorav Rawat")
        self.assertEqual(record["status"], "signed_off")
        self.assertEqual(record["sign_off"]["signed_by"], "Poorav Rawat")
        self.assertIsNotNone(record["sign_off"]["signed_at"])
        self.assertEqual(
            record["sign_off"]["config_sha256"], record["config_sha256"]
        )
        with self.assertRaises(ValueError):
            sign_off(selection_dir, "Someone Else")

    def test_sign_off_refuses_tampered_payload(self) -> None:
        _, selection_dir = self._pipeline()
        path = selection_dir / "test_ready.json"
        record = json.loads(path.read_text())
        record["alert_budget_fraction"] = 0.5
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            sign_off(selection_dir, "Test User")

    def test_evaluate_test_requires_sign_off(self) -> None:
        _, selection_dir = self._pipeline()
        with self.assertRaises(ValueError):
            evaluate_test(
                selection_dir, self.examples_dir, self.config,
                project_root=Path.cwd(),
            )
        self.assertFalse((selection_dir / "final_test").exists())

    def test_evaluate_test_refuses_tampering(self) -> None:
        _, selection_dir = self._signed()
        path = selection_dir / "test_ready.json"
        record = json.loads(path.read_text())
        record["sign_off"]["config_sha256"] = "bad"
        path.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            evaluate_test(
                selection_dir, self.examples_dir, self.config,
                project_root=Path.cwd(),
            )
        self.assertFalse((selection_dir / "final_test").exists())

    def test_final_test_end_to_end(self) -> None:
        _, selection_dir = self._signed()
        record = evaluate_test(
            selection_dir, self.examples_dir, self.config,
            project_root=Path.cwd(),
        )
        final_dir = selection_dir / "final_test"
        for filename in (
            "test_predictions.parquet",
            "test_metrics.csv",
            "test_metrics.json",
            "bootstrap_intervals.csv",
            "paired_differences.csv",
            "final_test_record.json",
            "plots/pr_curves.png",
            "plots/reliability.png",
            "plots/prevalence_over_time.png",
            "plots/model_comparison.png",
        ):
            path = final_dir / filename
            self.assertTrue(path.is_file(), filename)
            self.assertGreater(path.stat().st_size, 0, filename)

        self.assertEqual(record["test"]["n"], 4 * 30)
        metrics = self._metrics(selection_dir)
        methods = {row["method"] for row in metrics}
        self.assertEqual(
            methods,
            {"client_prevalence", "weekly_pattern", "logistic", "hgb"},
        )
        kinds = {
            (row["method"], row["probability_kind"], row["primary"])
            for row in metrics
        }
        self.assertEqual(len(metrics), 6)
        ready = json.loads((selection_dir / "test_ready.json").read_text())
        for row in metrics:
            use_calibration = ready["calibration"]["models"].get(
                row["method"], {}
            ).get("use_calibration", False)
            expected_primary = (row["probability_kind"] == "platt") == use_calibration
            self.assertEqual(row["primary"], str(expected_primary))

        connection = duckdb.connect()
        try:
            predictions = connection.execute(
                "SELECT DISTINCT split, count(*) FROM read_parquet(?) "
                "GROUP BY split",
                [str(final_dir / "test_predictions.parquet")],
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(predictions, [("test", 4 * 30 * 4)])

        with self.assertRaises(ValueError):
            evaluate_test(
                selection_dir, self.examples_dir, self.config,
                project_root=Path.cwd(),
            )
        # All outputs are read-only.
        for path in final_dir.rglob("*"):
            if path.is_file():
                self.assertEqual(path.stat().st_mode & 0o222, 0, path)
        # Record checksums match the files.
        for name, entry in record["outputs"].items():
            digest = hashlib.sha256(Path(entry["path"]).read_bytes()).hexdigest()
            self.assertEqual(digest, entry["sha256"], name)

    def test_examples_changed_after_sign_off_are_refused(self) -> None:
        _, selection_dir = self._signed()
        self._write_examples(corrupt={"selection", "calibration"})
        with self.assertRaises(ValueError):
            evaluate_test(
                selection_dir, self.examples_dir, self.config,
                project_root=Path.cwd(),
            )
        self.assertFalse((selection_dir / "final_test").exists())
        self.assertFalse((selection_dir / "final_test.partial").exists())

    def test_iso_week_blocks(self) -> None:
        dates = [date(2014, 12, 28), date(2014, 12, 29), date(2015, 1, 4)]
        weeks = _iso_weeks(dates)
        self.assertEqual(list(weeks), ["2014-W52", "2015-W01", "2015-W01"])

    def test_bootstrap_determinism_and_pairs(self) -> None:
        from demand_forecasting.final_test import _bootstrap

        rng = np.random.default_rng(7)
        dates = [date(2024, 6, 1) + timedelta(days=i) for i in range(120)]
        clients = ["MT_A", "MT_B", "MT_C", "MT_D"] * 30
        targets = (rng.random(120) < 0.2).astype(int)
        p1 = rng.random(120)
        probabilities = {
            "client_prevalence": rng.random(120),
            "weekly_pattern": rng.random(120),
            "logistic": p1,
            "hgb": p1.copy(),
        }
        distributions, paired = _bootstrap(
            probabilities, targets, clients, dates, 0.1, 42
        )
        # Identical probabilities produce exactly zero paired differences.
        for metric, diffs in paired[("hgb", "logistic")].items():
            self.assertTrue((diffs == 0).all(), metric)
        distributions2, paired2 = _bootstrap(
            probabilities, targets, clients, dates, 0.1, 42
        )
        for metric in distributions["hgb"]:
            np.testing.assert_array_equal(
                distributions["hgb"][metric], distributions2["hgb"][metric]
            )
        # Point estimate lands inside its own interval for a typical case.
        low, high = np.percentile(distributions["hgb"]["brier"], [2.5, 97.5])
        point = np.mean((p1 - targets) ** 2)
        self.assertLessEqual(low, point)
        self.assertLessEqual(point, high)


if __name__ == "__main__":
    unittest.main()
