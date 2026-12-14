# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Prevent growing algorithms from being misclassified as O(1) when only 3–5 explicit sizes are used. The flat-growth safeguard now compares non-overlapping samples.
- Reject malformed baseline structures and non-finite measurement settings with clear errors.
- Validate `sizes=` without silently truncating floats or accepting booleans; reject invalid retry counts consistently.

## [1.0.0] - 2026-12-14

First stable release.

### Added
- `bigo` fixture with `assert_complexity()` and `measure()`.
- `@complexity(max=...)` decorator and `@pytest.mark.bigo` marker for timing a whole test body.
- Detection of O(1), O(log n), O(n), O(n log n), O(n²), O(n³) and O(cⁿ) with a fitted base.
- Baseline regression detection: `--bigo-save`, `--bigo-baseline`, versioned `.bigo.json`.
- Family-level comparison by default, `--bigo-strict` / `strict=True` for exact classes.
- Failure confirmation: failing checks are re-measured (`retries`, default 1).
- Outlier re-timing and a flat-growth guard against noise-induced false alarms.
- Two-phase automatic sizing that cannot hang on exponential code.
- Terminal report, JSON report (`--bigo-report`), GitHub Actions job summary.
- Project-wide defaults via `bigo_*` ini options; `BIGO_SKIP=1`; `--bigo-skip`.
- Automatic `bigo` marker on fixture-based checks, so `-m bigo` selects every check.
- `pytest-xdist` support, including `--bigo-save`.
- Async (`async def`) functions and multiple arguments via `Args`.
- `bigo` command-line tool (`python -m pytest_bigo`) with exit codes and JSON output.
- Clear errors: `InputFactoryError`, validated settings, unknown-option messages.
- Accuracy benchmark (`examples/accuracy_check.py`) gating CI.
- Type hints (`py.typed`), mypy strict, ruff, 95% test coverage, CI on Linux/macOS/Windows × Python 3.10–3.14.

[Unreleased]: https://github.com/ayushranjan636/Pytest-bigo/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/ayushranjan636/Pytest-bigo/releases/tag/v1.0.0
