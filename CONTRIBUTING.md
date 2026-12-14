# Contributing to pytest-bigo

Thanks for helping. Bug reports, wrong classifications and docs fixes are all valuable.

## Set up

```bash
git clone https://github.com/ayushranjan636/Pytest-bigo.git
cd pytest-bigo
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install                                    # lint + types on every commit
```

## Before you open a pull request

```bash
pytest -n auto                          # all tests
ruff check src tests examples           # lint
ruff format src tests examples          # format
mypy                                    # types (strict)
coverage run -m pytest -p no:xdist && coverage report   # must stay >= 90%
```

If you changed anything in `engine.py` or `fitting.py` (measuring, sizing, fitting, selection), also run the accuracy benchmark:

```bash
python examples/accuracy_check.py --runs 5
```

It must pass, meaning ≥ 95% family accuracy and **zero false alarms**. CI enforces the same rule. Include the before and after numbers in your PR.

## Project layout

```
src/pytest_bigo/
  classes.py    complexity classes, parsing of "n log n" etc.
  fitting.py    curve fitting and model selection (pure maths, no timing)
  engine.py     timing, automatic sizing, outlier handling, retries, public API
  plugin.py     pytest integration: fixture, marker, baseline, reports, xdist
  cli.py        the `bigo` command
tests/          unit tests (fitting is tested with synthetic data, so it's deterministic)
examples/       a sample test file and the accuracy benchmark
docs/USAGE.md   user guide
```

## Principles

- **Never fail at random.** A flaky perf test gets deleted. Any change that raises the false-alarm rate is a regression, even if it improves exact accuracy.
- **No extra runtime dependencies.** Only pytest.
- **Errors must say what to do.** Every error message should tell the user how to fix the problem.
- **User-facing changes** go in `CHANGELOG.md` and `docs/USAGE.md`.

## Reporting a wrong classification

Please include the function, its `inputs` factory, and the JSON from `pytest --bigo-report report.json` (or `bigo module:func --json -`). The issue template asks for these.
