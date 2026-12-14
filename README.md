# pytest-bigo

[![CI](https://github.com/ayushranjan636/Pytest-bigo/actions/workflows/ci.yml/badge.svg)](https://github.com/ayushranjan636/Pytest-bigo/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/pytest-bigo.svg)](https://pypi.org/project/pytest-bigo/)
[![Python](https://img.shields.io/pypi/pyversions/pytest-bigo.svg)](https://pypi.org/project/pytest-bigo/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Catch slow algorithms before they ship.**

`pytest-bigo` measures how your code's running time grows with input size and fails the test when it grows too fast, for example when an `O(n)` function quietly becomes `O(n²)`.

```python
def test_unique_words(bigo):
    bigo.assert_complexity(unique_words, inputs=lambda n: [f"w{i}" for i in range(n)], max="n log n")
```

```
E   pytest_bigo.ComplexityError: unique_words is O(n^2), but the limit is O(n log n)
E     closest fits: O(n^2) (4.3% err), O(n^3) (54.0% err), O(n log n) (66.9% err)
E     confidence:   high
E     confirmed:    failed on all 2 attempts
E
E              n          time        fit O(n^2)
E            128      44.49 us          44.21 us
E            438     530.05 us         517.32 us
E            994      2.899 ms          2.664 ms
E          2,256     13.063 ms         13.723 ms
E          5,120     72.350 ms         70.684 ms
```

Tests usually run on 100 items, where O(n²) and O(n) look equally fast. Production runs on a million. Ordinary tests miss this kind of bug, and this plugin catches it.

## Install

Install directly from GitHub (works today, no PyPI account needed):

```bash
python -m pip install "pytest-bigo @ git+https://github.com/ayushranjan636/Pytest-bigo.git"
```

Or, once a release is published on PyPI:

```bash
python -m pip install pytest-bigo
```

For development:

```bash
git clone https://github.com/ayushranjan636/Pytest-bigo.git
cd Pytest-bigo
python -m pip install -e ".[dev]"
pytest
```

There's no configuration to do. The only runtime dependency is pytest. Supports Python 3.10–3.14 on Linux, macOS and Windows.

## Features

- **One-line checks:** the `bigo` fixture, a `@complexity(max="n")` decorator, or plain `assert_complexity()`.
- **Baseline mode:** `pytest --bigo-save` records today's complexity, and later runs fail if anything gets slower. You don't have to write any limits.
- **Doesn't fail at random:** noise-resistant fitting, outlier re-timing, family-level comparison, and every failure confirmed by a second measurement before it's reported.
- **Detects** O(1), O(log n), O(n), O(n log n), O(n²), O(n³) and O(cⁿ), and estimates the base (naive Fibonacci reads as `O(1.62^n)`).
- **Made for CI:** JSON reports, a GitHub Actions job summary, `-m bigo` selection, `pytest-xdist` support, and project-wide settings in `pyproject.toml`.
- **Async functions**, multiple arguments (`Args`), and a standalone **`bigo` CLI**.
- **No extra dependencies,** fully typed (`py.typed`), 95% test coverage, and accuracy checked in CI.

## Quick tour

```python
import random
from pytest_bigo import Args, complexity

# Fixture: only the function call is timed
def test_sort(bigo):
    bigo.assert_complexity(my_sort, inputs=lambda n: random.Random(n).sample(range(n), n),
                           max="n log n")

# Several arguments
def test_search(bigo):
    bigo.assert_complexity(find, inputs=lambda n: Args(list(range(n)), target=-1), max="n")

# Decorator: the whole test body is timed for each n
@complexity(max="n")
def test_render(n):
    render_table(rows=n)

# Baseline only: no limit, fails if it ever gets worse
def test_pipeline(bigo):
    bigo.assert_complexity(run_pipeline, inputs=make_rows)
```

```bash
pytest --bigo-save              # record the baseline (commit .bigo.json)
pytest                          # fail on any complexity regression
pytest -m "not bigo"            # fast run without complexity checks
pytest --bigo-report out.json   # JSON report for CI
```

Without a test:

```bash
bigo myapp.text:unique_words --inputs list --max "n log n"
```

## Documentation

📖 **[The full usage guide](docs/USAGE.md)** covers writing good inputs, choosing limits, baselines, reading the output, CI setup, configuration, the CLI, the Python API, how it works, and troubleshooting.

## How it works (short version)

The plugin calls your function at growing input sizes, keeps the best of several timings at each size, and fits `time = a + b·g(n)` for each complexity class. It picks the best fit, giving the simpler class the benefit of the doubt, re-times outliers, and confirms any failure with a second measurement. By default only a jump to a higher *family* fails (`{1, log n} < {n, n log n} < n² < n³ < cⁿ`), which catches real regressions without flaky failures. Details are in [the guide](docs/USAGE.md#12-how-it-works-and-how-reliable-it-is).

**Accuracy** is measured on every change by `examples/accuracy_check.py`: 10 reference algorithms, with configurable repeated runs and a zero-false-alarm gate. See the current reproducible results below.

## Benchmark and quality report

This is a reproducible engineering benchmark, not a claim that complexity can always be measured perfectly. It uses deterministic input data and a fixed seed; timing-based results still vary by hardware and workload.

### Classifier accuracy

Command:

```bash
python examples/accuracy_check.py --runs 3 --seed 0 --json accuracy.json
```

Environment: macOS 27.3 (Apple Silicon, arm64, 8 CPUs), CPython 3.15.2, December 2026. Each algorithm was measured 3 times: **30 classifications total**.

| Reference algorithm | Expected | Correct family | Exact class | Median check time |
|---|---|---:|---:|---:|
| List index | O(1) | 3/3 | 1/3 | 1.12 s |
| Binary search (`bisect`) | O(log n) | 3/3 | 1/3 | 2.01 s |
| Python loop sum | O(n) | 3/3 | 0/3 | 0.91 s |
| Built-in `sum` | O(n) | 3/3 | 2/3 | 1.47 s |
| `list.sort` | O(n log n) | 3/3 | 3/3 | 3.80 s |
| Merge sort | O(n log n) | 3/3 | 3/3 | 1.53 s |
| Pairwise comparison | O(n²) | 3/3 | 3/3 | 2.24 s |
| List membership in a loop | O(n²) | 3/3 | 3/3 | 1.70 s |
| Triple nested loop | O(n³) | 3/3 | 3/3 | 1.11 s |
| Naive Fibonacci | O(cⁿ) | 3/3 | 3/3 | 0.83 s |

- **Family accuracy: 100% (30/30)**. This is the metric used by the default CI comparison.
- **Exact-class accuracy: 73.3% (22/30)**. Exact O(1)/O(log n) and O(n)/O(n log n) neighbours are difficult to distinguish by timing; default mode deliberately avoids failing between them.
- **False alarms: 0**. No result was placed in a slower family than the truth.
- **Slowest median check: 3.80 s**.

### Engineering checks

- **151 automated tests**, including regression tests for false constant-time classification with only 3–5 input sizes.
- **95% measured statement/branch coverage**, enforced at 90% by configuration.
- **Ruff** lint and formatting, plus **mypy strict** type checking.
- CI matrix across **Linux, macOS and Windows × CPython 3.10–3.14**.
- Wheel and source distribution build, metadata validation, clean-install smoke tests, and an accuracy gate in CI.

Use these numbers as a starting point for evaluating the plugin on your own workloads. A passing classification is a useful regression signal, not a formal proof of complexity.

## Author

**Ayush Ranjan** ([@ayushranjan636](https://github.com/ayushranjan636)), an **IIT Madras student**, created this open-source project to give developers wings: catch performance regressions early, ship confidently, and spend less time debugging slow production code.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
