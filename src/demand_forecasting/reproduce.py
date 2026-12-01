"""Run every pipeline stage in dependency order, and compare two runs.

A reproduction writes into its own work directory, so it never touches the
original frozen final-test artifacts. Its sign-off is recorded as a
reproduction of an already approved protocol, not as a new approval.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .audit import audit_source
from .build import _sha256
from .download import download_source


STAGES = (
    "download",
    "audit",
    "build-data",
    "build-labels",
    "build-examples",
    "run-baselines",
    "select-models",
    "calibrate-models",
    "sign-off",
    "evaluate-test",
    "interpret",
)
METRIC_FIELDS = (
    "n",
    "positives",
    "average_precision",
    "brier",
    "alert_count",
    "alert_precision",
    "alert_recall",
)
METRIC_TOLERANCE = 1e-9


def reproduce(
    config: dict[str, Any],
    work_dir: Path,
    signed_by: str,
    *,
    source: Path | None = None,
    project_root: Path | None = None,
    log=print,
) -> dict[str, Any]:
    """Rebuild data, refit the frozen protocol, score the test split, analyse."""
    from .build import build_data
    from .calibration import calibrate_models
    from .examples import build_examples
    from .experiment import run_baselines
    from .final_test import evaluate_test, sign_off
    from .interpretation import interpret
    from .labels import build_labels
    from .selection import select_models

    work_dir = work_dir.resolve()
    project_root = (project_root or Path.cwd()).resolve()
    if (work_dir / "reproduction_record.json").exists():
        raise ValueError(f"Work directory already holds a reproduction: {work_dir}")
    data = work_dir / "data"
    experiments = work_dir / "experiments"
    started = datetime.now(timezone.utc)
    timings: dict[str, float] = {}

    def stage(name: str, function, *args, **kwargs):
        log(f"[{STAGES.index(name) + 1}/{len(STAGES)}] {name}")
        before = datetime.now(timezone.utc)
        result = function(*args, **kwargs)
        timings[name] = round(
            (datetime.now(timezone.utc) - before).total_seconds(), 3
        )
        return result

    if source is None:
        source = data / "raw" / config["source"]["filename"]
        stage("download", download_source, config["source"]["url"], source)
    elif not source.is_file():
        raise FileNotFoundError(f"Source not found: {source}")
    stage("audit", audit_source, source, data / "audit", config)
    stage(
        "build-data", build_data, source, data / "processed", config,
        audit_dir=data / "audit", project_root=project_root,
    )
    stage("build-labels", build_labels, data / "processed", data / "labels", config)
    stage(
        "build-examples", build_examples, data / "processed", data / "labels",
        data / "examples", config,
    )
    baselines = stage(
        "run-baselines", run_baselines, data / "examples", experiments, config
    )
    selection = stage(
        "select-models", select_models, data / "examples", experiments, config
    )
    selection_dir = experiments / selection["selection_id"]
    stage("calibrate-models", calibrate_models, selection_dir, data / "examples", config)
    stage("sign-off", sign_off, selection_dir, signed_by)
    stage("evaluate-test", evaluate_test, selection_dir, data / "examples", config)
    stage(
        "interpret", interpret, selection_dir, data / "examples",
        data / "processed", data / "labels", data / "audit", config,
        project_root=project_root,
    )

    record = {
        "record_version": 1,
        "kind": "reproduction",
        "signed_by": signed_by,
        "source_sha256": _sha256(source),
        "baseline_experiment_id": baselines["experiment_id"],
        "selection_id": selection["selection_id"],
        "selection_dir": str(selection_dir),
        "stage_seconds": timings,
        "started_at_utc": started.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    (work_dir / "reproduction_record.json").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return record


def _metrics(selection_dir: Path) -> dict[tuple[str, str], dict[str, float]]:
    path = selection_dir / "final_test" / "test_metrics.csv"
    with path.open(encoding="utf-8") as handle:
        return {
            (row["method"], row["probability_kind"]): {
                field: float(row[field]) for field in METRIC_FIELDS
            }
            for row in csv.DictReader(handle)
        }


def compare_runs(reference_dir: Path, candidate_dir: Path) -> dict[str, Any]:
    """Compare input checksums, frozen choices, and test metrics of two runs."""
    checks = []

    def check(name: str, reference: Any, candidate: Any, equal: bool | None = None):
        checks.append(
            {
                "check": name,
                "reference": reference,
                "candidate": candidate,
                "match": reference == candidate if equal is None else equal,
            }
        )

    ready = [
        json.loads((path / "test_ready.json").read_text(encoding="utf-8"))
        for path in (reference_dir, candidate_dir)
    ]
    check(
        "source_sha256",
        *(r["data"]["upstream_inputs"]["source_sha256"] for r in ready),
    )
    # client_thresholds.parquet stores its fit timestamp, so its checksum
    # differs between runs; labeled_days.parquet covers the threshold values.
    for name in ("client_day_parquet", "labeled_days_parquet"):
        check(
            f"{name}_sha256",
            *(r["data"]["upstream_inputs"][name]["sha256"] for r in ready),
        )
    check(
        "modeling_examples_sha256",
        *(r["data"]["modeling_examples_sha256"] for r in ready),
    )
    for family in sorted(ready[0]["selected"]):
        check(
            f"selected_config[{family}]",
            *(r["selected"][family]["config_id"] for r in ready),
        )
    reference, candidate = _metrics(reference_dir), _metrics(candidate_dir)
    check("metric_rows", sorted(reference), sorted(candidate))
    for key in sorted(set(reference) & set(candidate)):
        for field in METRIC_FIELDS:
            a, b = reference[key][field], candidate[key][field]
            check(
                f"{key[0]}/{key[1]}/{field}", a, b,
                abs(a - b) <= METRIC_TOLERANCE,
            )
    return {
        "reference": str(reference_dir),
        "candidate": str(candidate_dir),
        "metric_tolerance": METRIC_TOLERANCE,
        "all_match": all(entry["match"] for entry in checks),
        "checks": checks,
    }
