# Agent notes

## Commits
- Commit as the repository's configured git user only. Do not add
  `Co-Authored-By` trailers or "Generated with" lines to commit messages.
- Match the existing style: short lowercase subject lines.

## Verification
- Tests: `.venv/bin/python -m pytest -q`
- Lint: `.venv/bin/python -m ruff check .`
- Do not edit `calibration.py`, `final_test.py`, `models.py`, `selection.py`,
  `metrics.py`, or `experiment.py` casually: their hashes are recorded in the
  frozen final-test configuration. Never rerun or modify
  `artifacts/experiments/sel-cd5b7e11cb77/final_test/`.
- Full-data pipeline: `.venv/bin/demand-forecast build-data` then
  `.venv/bin/demand-forecast build-labels` (outputs under ignored `data/`).
