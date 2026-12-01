"""Command line entry point for source acquisition, audit, and data building."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import tomllib

from .audit import audit_source
from .download import download_source


def main() -> None:
    parser = argparse.ArgumentParser(prog="demand-forecast")
    parser.add_argument("--config", type=Path, default=Path("config/project.toml"))
    commands = parser.add_subparsers(dest="command", required=True)

    download = commands.add_parser("download", help="Download the unchanged UCI archive")
    download.add_argument("--output", type=Path, default=Path("data/raw/electricityloaddiagrams20112014.zip"))

    audit = commands.add_parser("audit", help="Audit a local UCI ZIP or text source")
    audit.add_argument("--source", type=Path, default=Path("data/raw/electricityloaddiagrams20112014.zip"))
    audit.add_argument("--output-dir", type=Path, default=Path("data/audit"))

    build = commands.add_parser(
        "build-data", help="Build analysis-ready Parquet tables and a DuckDB catalog"
    )
    build.add_argument(
        "--source",
        type=Path,
        default=Path("data/raw/electricityloaddiagrams20112014.zip"),
    )
    build.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    build.add_argument(
        "--audit-dir",
        type=Path,
        default=Path("data/audit"),
        help="Audit directory whose summary counts should be reconciled",
    )

    labels = commands.add_parser(
        "build-labels", help="Freeze client thresholds and build target labels"
    )
    labels.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    labels.add_argument("--output-dir", type=Path, default=Path("data/labels"))

    examples = commands.add_parser(
        "build-examples", help="Build leakage-safe modeling examples"
    )
    examples.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    examples.add_argument("--labels-dir", type=Path, default=Path("data/labels"))
    examples.add_argument("--output-dir", type=Path, default=Path("data/examples"))

    baselines = commands.add_parser(
        "run-baselines", help="Fit baseline models and score evaluation splits"
    )
    baselines.add_argument("--examples-dir", type=Path, default=Path("data/examples"))
    baselines.add_argument(
        "--output-root", type=Path, default=Path("artifacts/experiments")
    )

    selection = commands.add_parser(
        "select-models", help="Fit the model grid and select per family"
    )
    selection.add_argument("--examples-dir", type=Path, default=Path("data/examples"))
    selection.add_argument(
        "--output-root", type=Path, default=Path("artifacts/experiments")
    )

    calibration = commands.add_parser(
        "calibrate-models", help="Calibrate frozen models on calibration rows"
    )
    calibration.add_argument("--selection-dir", type=Path, required=True)
    calibration.add_argument("--examples-dir", type=Path, default=Path("data/examples"))

    signoff = commands.add_parser(
        "sign-off", help="Record human sign-off on the frozen test-ready config"
    )
    signoff.add_argument("--selection-dir", type=Path, required=True)
    signoff.add_argument("--by", required=True, help="Name of the approver")

    final_test = commands.add_parser(
        "evaluate-test",
        help="Run the one-shot final evaluation on the test split",
    )
    final_test.add_argument("--selection-dir", type=Path, required=True)
    final_test.add_argument("--examples-dir", type=Path, default=Path("data/examples"))

    interpretation = commands.add_parser(
        "interpret",
        help="Post-test subgroup, importance, and sensitivity analysis",
    )
    interpretation.add_argument("--selection-dir", type=Path, required=True)
    interpretation.add_argument("--examples-dir", type=Path, default=Path("data/examples"))
    interpretation.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    interpretation.add_argument("--labels-dir", type=Path, default=Path("data/labels"))
    interpretation.add_argument("--audit-dir", type=Path, default=Path("data/audit"))

    reproduction = commands.add_parser(
        "reproduce",
        help="Run every stage, from source to post-test analysis, in a fresh work directory",
    )
    reproduction.add_argument("--work-dir", type=Path, default=Path("reproduction"))
    reproduction.add_argument(
        "--source", type=Path, default=None,
        help="Existing UCI ZIP or text source; downloaded when omitted",
    )
    reproduction.add_argument("--signed-by", required=True, help="Name recorded on the sign-off")
    reproduction.add_argument(
        "--compare-to", type=Path, default=None,
        help="Reference selection directory to compare checksums and metrics against",
    )

    comparison = commands.add_parser(
        "compare-runs", help="Compare checksums and test metrics of two runs"
    )
    comparison.add_argument("--reference", type=Path, required=True)
    comparison.add_argument("--candidate", type=Path, required=True)

    args = parser.parse_args()
    with args.config.open("rb") as handle:
        config = tomllib.load(handle)

    if args.command == "download":
        result = download_source(config["source"]["url"], args.output)
        verb = "Already present" if result["already_present"] else "Downloaded"
        print(f"{verb}: {result['bytes']:,} bytes at {args.output}")
        print(f"SHA-256: {result['sha256']}")
    elif args.command == "audit":
        summary = audit_source(args.source, args.output_dir, config)
        print(f"Audited {summary['source']['timestamp_rows']:,} timestamp rows and "
              f"{summary['source']['client_columns']:,} clients")
        print(f"Eligible clients: {summary['eligibility']['eligible_clients']:,}")
        print(f"Audit outputs: {args.output_dir}")
    elif args.command == "build-data":
        from .build import build_data

        manifest = build_data(
            args.source,
            args.output_dir,
            config,
            audit_dir=args.audit_dir,
        )
        print(f"Built {manifest['counts']['interval_rows']:,} interval readings and "
              f"{manifest['counts']['client_day_rows']:,} client-days")
        print(f"Eligible clients: {manifest['counts']['eligible_clients']:,}")
        print(f"Processed outputs: {args.output_dir}")
    elif args.command == "build-labels":
        from .labels import build_labels

        manifest = build_labels(
            args.processed_dir,
            args.output_dir,
            config,
        )
        print(f"Frozen thresholds: {manifest['counts']['threshold_clients']:,} clients")
        print(f"Labeled days: {manifest['counts']['labeled_days']:,}")
        for split, stats in manifest["prevalence_by_split"].items():
            print(
                f"  {split}: n={stats['n']:,} positives={stats['positives']:,} "
                f"prevalence={stats['prevalence']:.4f}"
            )
        print(f"Label outputs: {args.output_dir}")
    elif args.command == "build-examples":
        from .examples import build_examples

        manifest = build_examples(
            args.processed_dir,
            args.labels_dir,
            args.output_dir,
            config,
        )
        print(f"Modeling examples: {manifest['counts']['examples']:,}")
        print(f"Excluded candidates: {manifest['counts']['excluded']:,}")
        for split, stats in manifest["counts"]["examples_by_split"].items():
            print(
                f"  {split}: n={stats['n']:,} positives={stats['positives']:,} "
                f"prevalence={stats['prevalence']:.4f}"
            )
        print(f"Example outputs: {args.output_dir}")
    elif args.command == "run-baselines":
        from .experiment import run_baselines

        record = run_baselines(
            args.examples_dir,
            args.output_root,
            config,
        )
        output_dir = args.output_root / record["experiment_id"]
        print(f"Experiment: {record['experiment_id']}")
        for row in record["metrics"]:
            print(
                f"  {row['model_id']} [{row['split']}]: n={row['n']:,} "
                f"prevalence={row['prevalence']:.4f} AP={row['average_precision']:.4f} "
                f"brier={row['brier']:.4f} "
                f"alert_precision={row['alert_precision']:.4f} "
                f"alert_recall={row['alert_recall']:.4f} "
                f"tied_at_cutoff={row['tied_at_cutoff_total']:,}"
            )
        print(f"Experiment outputs: {output_dir}")
    elif args.command == "select-models":
        from .selection import select_models

        record = select_models(
            args.examples_dir,
            args.output_root,
            config,
        )
        print(f"Selection: {record['selection_id']}")
        for family, choice in record["selected"].items():
            metrics = choice["metrics"]
            print(
                f"  {family}: {choice['config_id']} "
                f"AP={metrics['average_precision']:.4f} "
                f"brier={metrics['brier']:.4f} "
                f"alert_precision={metrics['alert_precision']:.4f} "
                f"alert_recall={metrics['alert_recall']:.4f}"
            )
        print(f"Selection outputs: {args.output_root / record['selection_id']}")
    elif args.command == "calibrate-models":
        from .calibration import calibrate_models

        test_ready = calibrate_models(
            args.selection_dir,
            args.examples_dir,
            config,
        )
        print(f"Calibrated selection: {test_ready['selection_id']}")
        for family, model in test_ready["calibration"]["models"].items():
            print(
                f"  {family}: slope={model['slope']:.4f} "
                f"intercept={model['intercept']:.4f} "
                f"primary={model['primary_probability']}"
            )
        print(f"Test-ready config: {args.selection_dir / 'test_ready.json'}")
    elif args.command == "sign-off":
        from .final_test import sign_off

        record = sign_off(args.selection_dir, args.by)
        print(
            f"Signed off {record['selection_id']} as {args.by} "
            f"at {record['sign_off']['signed_at']}"
        )
    elif args.command == "evaluate-test":
        from .final_test import evaluate_test

        record = evaluate_test(
            args.selection_dir,
            args.examples_dir,
            config,
        )
        test = record["test"]
        print(
            f"Final test for {record['selection_id']}: n={test['n']:,} "
            f"positives={test['positives']:,} prevalence={test['prevalence']:.4f}"
        )
        output_dir = args.selection_dir / "final_test"
        with (output_dir / "test_metrics.csv").open() as handle:
            for row in csv.DictReader(handle):
                if row["probability_kind"] == "raw":
                    print(
                        f"  {row['method']}: AP={float(row['average_precision']):.4f} "
                        f"brier={float(row['brier']):.4f} "
                        f"alert_precision={float(row['alert_precision']):.4f} "
                        f"alert_recall={float(row['alert_recall']):.4f}"
                    )
        print(f"Final test outputs: {output_dir}")
    elif args.command == "interpret":
        from .interpretation import interpret

        record = interpret(
            args.selection_dir,
            args.examples_dir,
            args.processed_dir,
            args.labels_dir,
            args.audit_dir,
            config,
        )
        clusters = record["clusters"]
        extremes = record["extreme_days"]
        print(
            f"Post-test analysis for {record['selection_id']}: "
            f"k={clusters['chosen_k']} clusters with sizes {clusters['sizes']}"
        )
        print(
            f"Extreme days: {extremes['flagged']} flagged, "
            f"{extremes['confirmed_errors']} confirmed errors"
        )
        print(f"Interpretation outputs: {args.selection_dir / 'interpretation'}")

    elif args.command == "reproduce":
        from .reproduce import compare_runs, reproduce

        record = reproduce(config, args.work_dir, args.signed_by, source=args.source)
        print(f"Reproduction: {record['selection_dir']}")
        if args.compare_to is not None:
            _report_comparison(
                compare_runs(args.compare_to, Path(record["selection_dir"]))
            )
    elif args.command == "compare-runs":
        from .reproduce import compare_runs

        _report_comparison(compare_runs(args.reference, args.candidate))


def _report_comparison(result: dict) -> None:
    failed = [entry for entry in result["checks"] if not entry["match"]]
    print(f"Checks: {len(result['checks'])}, mismatches: {len(failed)}")
    for entry in failed:
        print(
            f"  MISMATCH {entry['check']}: reference={entry['reference']} "
            f"candidate={entry['candidate']}"
        )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
