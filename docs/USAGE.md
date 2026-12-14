# pytest-bigo usage guide

This guide covers everything from your first check to running pytest-bigo in CI. For a quick overview see the [README](../README.md).

**Contents**

1. [Install](#1-install)
2. [Your first check in 2 minutes](#2-your-first-check-in-2-minutes)
3. [Writing good input factories](#3-writing-good-input-factories)
4. [Choosing a limit](#4-choosing-a-limit)
5. [Three ways to write a check](#5-three-ways-to-write-a-check)
6. [Baselines: catch regressions without writing limits](#6-baselines-catch-regressions-without-writing-limits)
7. [Reading the output](#7-reading-the-output)
8. [Running in CI](#8-running-in-ci)
9. [Project-wide configuration](#9-project-wide-configuration)
10. [The `bigo` command-line tool](#10-the-bigo-command-line-tool)
11. [Using it from plain Python](#11-using-it-from-plain-python)
12. [How it works and how reliable it is](#12-how-it-works-and-how-reliable-it-is)
13. [Troubleshooting and FAQ](#13-troubleshooting-and-faq)
14. [Reference](#14-reference)

---

## 1. Install

```bash
pip install pytest-bigo
```

- Requires Python 3.10+ and pytest 7+. pytest is the only dependency.
- The plugin activates automatically. Nothing needs registering in `conftest.py`.
- Check that it's installed: `pytest --help | grep bigo` should list the `--bigo-*` options.

---

## 2. Your first check in 2 minutes

Say your project has this function:

```python
# myapp/text.py
def unique_words(words):
    seen = []
    for w in words:
        if w not in seen:      # scans a list: O(n) per word
            seen.append(w)
    return seen
```

Add a test:

```python
# tests/test_perf.py
from myapp.text import unique_words

def test_unique_words_scales(bigo):
    bigo.assert_complexity(
        unique_words,
        inputs=lambda n: [f"word{i}" for i in range(n)],  # n distinct words
        max="n log n",
    )
```

Run it:

```bash
pytest tests/test_perf.py
```

It fails, because the function is O(n²):

```
E   ComplexityError: unique_words is O(n^2), but the limit is O(n log n)
E     closest fits: O(n^2) (2.1% err), O(n^3) (51.0% err), O(n log n) (64.8% err)
E     confidence:   high
E     confirmed:    failed on all 2 attempts
```

Change `seen = []` to `seen = set()` and `seen.append(w)` to `seen.add(w)` (or use `list(dict.fromkeys(words))` to keep the order), and the test passes.

---

## 3. Writing good input factories

`inputs` is a function that takes a size `n` and returns the argument for your function. **This is the most important part of a check.**

**The input must make the function do real work.** Complexity depends on the input. A search that finds its target at index 0 is O(1) whatever the algorithm.

| Function | Bad input (hides the cost) | Good input |
|---|---|---|
| search for `x` | `x` is the first element | `x` is absent, or last |
| sort | already sorted list (Timsort is O(n) here) | shuffled list |
| dedupe | all elements equal | all elements distinct |
| parse | empty or trivial text | realistic text of length n |

**Make inputs reproducible.** Derive any randomness from `n`, so every run uses the same data:

```python
import random
inputs = lambda n: random.Random(n).sample(range(n * 10), n)
```

**Several arguments:** return `Args`:

```python
from pytest_bigo import Args

bigo.assert_complexity(
    find_path,
    inputs=lambda n: Args(make_graph(n), start=0, goal=n - 1),
    max="n log n",
)
```

**No `inputs`?** Then the function receives `n` itself, which suits code like `fibonacci(n)` or `build_report(rows=n)`.

**Input building is never timed**, so an expensive factory is fine (but it does make the test slower).

**In-place mutation:** each call gets a freshly built input, so functions that sort or modify their argument are measured correctly. The one exception: for very fast calls on very large inputs (sub-microsecond calls with `n` in the hundreds of thousands), a few inputs are reused to save memory.

**Async functions** work as they are:

```python
async def fetch_all(ids): ...

def test_fetch_scales(bigo):
    bigo.assert_complexity(fetch_all, inputs=lambda n: list(range(n)), max="n")
```

---

## 4. Choosing a limit

`max=` is the slowest growth you accept.

| Write | Means | Typical code |
|---|---|---|
| `"1"` | O(1), constant | dict lookup, `len()`, append |
| `"log n"` | O(log n) | binary search, balanced-tree lookup |
| `"n"` | O(n), linear | one loop, `sum`, building a set |
| `"n log n"` | O(n log n) | sorting, heap operations over all items |
| `"n^2"` | O(n²), quadratic | nested loops, `x in list` inside a loop |
| `"n^3"` | O(n³), cubic | triple nested loops, naive matrix multiply |
| `"2^n"` | O(cⁿ), exponential | brute force over subsets, naive recursion |

Other spellings are accepted too: `"O(n log n)"`, `"nlogn"`, `"n**2"`, `"quadratic"`, `"linear"`, `"constant"`, `"exponential"`.

**Families.** By default a check fails only when the measured class is in a **higher family**:

```
{ O(1), O(log n) }  <  { O(n), O(n log n) }  <  O(n²)  <  O(n³)  <  O(cⁿ)
```

So with `max="n"`, a result of O(n log n) passes and shows as `ok (same family)`, while O(n²) fails. Neighbours within a family differ only slightly, and timing noise can blur them. Real-world regressions (a set replaced by a list, an accidental nested loop) almost always jump a whole family, and the family rule catches them without flaky failures.

Need the exact class? Use `strict=True` on a check, `--bigo-strict` on the command line, or `bigo_strict = true` in config.

**Tip:** set the limit one notch above what you expect, e.g. `max="n log n"` for code you believe is O(n). The test then documents intent and only fails on a real problem.

---

## 5. Three ways to write a check

### a) The `bigo` fixture (recommended)

Times only the function call:

```python
def test_sort(bigo):
    result = bigo.assert_complexity(my_sort, inputs=shuffled, max="n log n")
    print(result.summary())   # the Result is returned if you want it
```

Several checks in one test are fine. Each one is recorded separately.

### b) The decorator / marker

The test takes `n`, and **the whole test body** is timed:

```python
from pytest_bigo import complexity

@complexity(max="n")
def test_render(n):
    render_table(rows=n)
```

`@pytest.mark.bigo(max="n")` is the same thing. Keep the body to what you want measured: data built inside the body is timed too. If you need setup, use the fixture form.

### c) Just measure, assert yourself

```python
def test_custom(bigo):
    r = bigo.measure(my_func, inputs=make_data)
    assert r.complexity.key in ("n", "n log n"), r.summary()
```

`bigo.measure` doesn't record anything in the report or the baseline.

---

## 6. Baselines: catch regressions without writing limits

You don't need to know the right complexity in advance. Leave out `max=`:

```python
def test_pipeline(bigo):
    bigo.assert_complexity(run_pipeline, inputs=make_rows)
```

Then:

```bash
pytest --bigo-save            # 1. records what each check measures to .bigo.json
git add .bigo.json            # 2. commit it
pytest                        # 3. from now on, a check fails if it gets worse
```

A later slowdown fails like this:

```
E   ComplexityError: run_pipeline is O(n^2), was O(n) in the baseline
```

- **Faster code** shows `improved` in the report. Run `pytest --bigo-save` again to lock it in.
- **Limit plus baseline:** a check with `max=` is compared against both.
- **The baseline doesn't depend on the machine.** It stores the *class* ("n log n"), not times, so a baseline recorded on a laptop works in CI.
- **Partial saves are safe.** `pytest -k something --bigo-save` updates only the checks that ran and keeps the others.
- **Renaming a test** changes its key (`path::test_name::function_name`). Re-save after renames, and delete stale entries from `.bigo.json` by hand (it's plain JSON).
- **Custom location:** `--bigo-baseline perf/bigo.json` or `bigo_baseline = perf/bigo.json` in config.

---

## 7. Reading the output

### The failure message

```
ComplexityError: find_duplicates is O(n^2), but the limit is O(n log n)
  closest fits: O(n^2) (2.6% err), O(n^3) (54.5% err), O(n log n) (65.5% err)
  confidence:   high
  confirmed:    failed on all 2 attempts

           n          time        fit O(n^2)
         128      41.86 us          42.11 us
         ...
       6,144     85.417 ms         81.199 ms
```

- **closest fits:** the three best-fitting classes and their average error. A clear winner (2.6% against 54.5%) means the result is reliable.
- **confidence:** `high`, `medium` or `low`, based on how well the curve fits and how far ahead it is of the runner-up. Treat a failure with `low` confidence with suspicion. See [troubleshooting](#13-troubleshooting-and-faq).
- **confirmed:** failures are re-measured before they're reported (`retries`, default 1), so one noisy run can't fail the build.
- **The table:** measured time at each size next to what the winning curve predicts. Columns that track each other closely mean a good fit.

### The report at the end of the run

```
============================ bigo complexity report ============================
check                                     measured    limit       baseline  confidence status
tests/test_api.py::test_dedupe::dedupe    O(n)        O(n log n)  O(n)      high       ok
tests/test_api.py::test_sort::my_sort     O(n log n)  O(n)        -         high       ok (same family)
tests/test_api.py::test_lookup::find      O(n^2)      -           O(n)      high       REGRESSION

3 checks, 1 failed
```

| Status | Meaning |
|---|---|
| `ok` | Within the limit and the baseline |
| `ok (same family)` | Slightly above the limit, but in the same family, so it passes (see §4) |
| `new` | No limit and no baseline entry yet. Run `--bigo-save` |
| `improved` | Better than the baseline. Run `--bigo-save` to lock it in |
| `FAIL` | Above the `max=` limit |
| `REGRESSION` | Worse than the saved baseline |

Add `-v` to also see warnings, for example when sizes were too small to measure well.

---

## 8. Running in CI

### GitHub Actions

```yaml
- run: pip install -e . pytest-bigo
- run: pytest --bigo-report bigo-report.json
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: bigo-report
    path: bigo-report.json
```

On GitHub Actions, pytest-bigo also writes a table to the **job summary page** automatically, with failures listed first. To turn that off: `bigo_github_summary = false`.

### GitLab CI / others

```yaml
test:
  script:
    - pip install -e . pytest-bigo
    - pytest --bigo-report bigo-report.json
  artifacts:
    when: always
    paths: [bigo-report.json]
```

### Keeping CI fast and stable

- **Run complexity checks separately.** Tests using the fixture or marker are automatically tagged `bigo`:
  ```bash
  pytest -m "not bigo"     # fast unit-test job
  pytest -m bigo           # complexity job
  ```
- **Skip them locally:** `pytest --bigo-skip` or `BIGO_SKIP=1 pytest`.
- **Parallel runs:** works with `pytest-xdist` (`pytest -n auto`), including `--bigo-save`. For the steadiest timings, though, run complexity checks with fewer workers than CPU cores, since workers competing for the CPU add noise.
- **Noisy runners:** raise `bigo_retries` to 2, and add `bigo_repeats = 7` for more timings per size.
- **Time per check:** typically 0.5–3 s. Cap it with `bigo_max_n` and `bigo_target_time`.

### The JSON report

`--bigo-report PATH` writes every check with its status, limit, baseline, sizes, timings, all fits and warnings. You can use it for dashboards, PR comments, or tracking trends over time.

---

## 9. Project-wide configuration

Put defaults in `pytest.ini`, `pyproject.toml` (`[tool.pytest.ini_options]`), `tox.ini` or `setup.cfg`:

```toml
[tool.pytest.ini_options]
bigo_baseline = "perf/bigo.json"
bigo_strict = false
bigo_retries = 2
bigo_repeats = 7
bigo_max_n = 100000
```

Priority, highest first: **arguments in the check** → **command-line flags** → **config file** → **built-in defaults**.

| Config key | Default | Meaning |
|---|---|---|
| `bigo_baseline` | `.bigo.json` | Baseline file, relative to the rootdir |
| `bigo_strict` | `false` | Compare exact classes instead of families |
| `bigo_retries` | `1` | Re-measure a failing check this many times before failing |
| `bigo_github_summary` | `true` | Write the GitHub Actions job summary |
| `bigo_min_n` | `4` | First size probed |
| `bigo_max_n` | `262144` | Largest size ever used |
| `bigo_points` | `10` | Number of sizes measured |
| `bigo_repeats` | `5` | Timings per size (the fastest is kept) |
| `bigo_target_time` | `0.05` | Probe until one call takes about this many seconds |
| `bigo_budget` | `3.0` | Soft time cap for the probe phase, in seconds |
| `bigo_margin` | `0.15` | How much better a more complex class must fit to be chosen |

An invalid value (e.g. `bigo_repeats = 0`) stops pytest with a clear error instead of being silently ignored.

---

## 10. The `bigo` command-line tool

Measure any function without writing a test:

```bash
bigo myapp.text:unique_words --inputs list
bigo myapp.text:unique_words --inputs list --max "n log n"    # exit code 1 if slower
bigo myapp.text:unique_words --inputs myapp.bench:make_words  # your own input factory
python -m pytest_bigo myapp.text:unique_words --inputs list   # same thing
```

Built-in `--inputs`: `n` (default: the size itself), `list`, `reversed`, `shuffled`, `random-ints`, `string`, `random-string`, `dict`, `set`. All of them are seeded from `n`, so results are reproducible.

Useful flags: `--strict`, `--retries N`, `--sizes 1000,10000,100000`, `--json out.json` (or `--json -` for stdout), `-q` for a one-line verdict, plus every measurement option (`--repeats`, `--max-n`, …). See `bigo --help`.

Exit codes: `0` ok · `1` above `--max` · `2` usage error · `3` import error or the code raised.

The current directory is added to the import path, so run it from your project root.

---

## 11. Using it from plain Python

```python
from pytest_bigo import measure, assert_complexity, ComplexityError

r = measure(my_func, inputs=lambda n: list(range(n)))
print(r.summary())        # my_func: O(n) [confidence: high; closest fits: ...]
print(r.table())          # sizes, timings, fitted curve
print(r.complexity.key)   # "n"
print(r.to_dict())        # everything, JSON-ready

try:
    assert_complexity(my_func, inputs=make_data, max="n")
except ComplexityError as e:
    print(e.result.summary())
```

This works in scripts, notebooks and other test frameworks. `ComplexityError` is a subclass of `AssertionError`.

---

## 12. How it works and how reliable it is

1. **Probe.** The function runs at growing sizes until one call takes about `target_time`. Before each step the current growth rate is extrapolated, and steps shrink when growth looks explosive, so an exponential function can't hang the run.
2. **Measure.** It times `points` sizes spread geometrically over the useful range (up to 1024× wide), keeping the fastest of `repeats` runs at each size. Input building isn't timed, garbage collection is paused during timing, and fast calls are batched so timer resolution doesn't matter.
3. **Fit.** For every class it fits `time = a + b·g(n)` by least squares, weighting errors relatively. `a` absorbs fixed overhead. The exponential model also searches for the base `c` in `cⁿ`.
4. **Select.** The best fit wins, but a more complex class has to beat a simpler one by a clear margin. If time barely grew across a wide range, the answer is O(1) or O(log n).
5. **Clean up.** Points that don't fit are re-timed and the minimum is kept. Noise only ever makes code look slower, so this removes spikes.
6. **Confirm.** A failing check is measured again (`retries`) and fails only if every attempt fails.

**Accuracy.** `examples/accuracy_check.py` classifies 10 reference algorithms, from O(1) to O(cⁿ), and runs in CI on every change. In the December 2026 local benchmark (10 algorithms × 3 runs, seed 0), family accuracy was 100%, exact accuracy 73.3%, and there were 0 false alarms. The exact misses are mainly neighbouring classes such as O(n) read as O(n log n), which the default family comparison intentionally treats as equivalent. Results vary with hardware, Python version and workload; see the README for the full report and reproduction command.

**What it can't do.** It measures what your code does *on the inputs you give it*, not every possible input. It's a regression guard, not a proof. Pick inputs that show the worst case (§3).

---

## 13. Troubleshooting and FAQ

**"My O(n) function is reported as O(n log n)."**
That's normal and harmless: both are in the same family, and memory effects (cache misses, growing hash tables) add a small superlinear cost. It only fails under `strict` mode.

**"My O(log n) function shows as O(1)."**
Also normal. The difference is a few nanoseconds per doubling of n, below what timing can resolve. It's the same family, so it never fails.

**A failure with `low` confidence.**
The data was noisy or the range too narrow. Try `-v` to see warnings, raise `repeats`, or pass explicit `sizes=` covering a wider range (e.g. `sizes=[1000, 4000, 16000, 64000, 256000]`).

**Warning: "fixed overhead dominates".**
Even the largest calls were under 10 µs, so growth may be under-estimated. Increase `max_n` or pass larger `sizes=`.

**Warning: "probe phase hit the time budget".**
Building inputs or calling the function is slow. Raise `budget`, or pass `sizes=` directly.

**The check is slow.**
Lower `max_n`, `points`, `repeats` or `target_time`, or pass a small explicit `sizes=` list. Make sure the input factory isn't the slow part.

**Exponential code.**
Use small explicit sizes, e.g. `sizes=range(10, 26, 2)`. The automatic probe already guards against runaway growth, but explicit sizes are faster.

**Flaky in CI.**
Set `bigo_retries = 2`, use fewer xdist workers for the complexity job, and check for `low` confidence in the report. If a check is still flaky, please open an issue with the `--bigo-report` JSON attached.

**`InputFactoryError`.**
Your `inputs` function raised. The message shows which `n` triggered it.

**Does it work on Windows, macOS, PyPy?**
CI tests Linux, macOS and Windows on CPython 3.10–3.14. PyPy isn't officially supported yet: its JIT warm-up can distort timings at small sizes.

---

## 14. Reference

### `bigo.assert_complexity(func, inputs=None, *, max=None, strict=None, retries=None, name=None, **settings)`

Measures `func` and fails if it grows faster than `max` or than its saved baseline. Returns a `Result`. Settings are listed in §9 (without the `bigo_` prefix), plus `sizes=`.

### `bigo.measure(func, inputs=None, **settings)` → `Result`

Measures without asserting or recording.

### `@complexity(max, **options)` / `@pytest.mark.bigo(max=..., strict=..., retries=..., **settings)`

Marker form. The test must take `n`.

### `measure(func, inputs=None, *, name=None, **settings)` → `Result`

### `assert_complexity(func, inputs=None, *, max, strict=False, retries=1, **settings)` → `Result`

### `evaluate(func, inputs=None, *, limit=None, previous=None, strict=False, retries=1, **settings)` → `Verdict`

Lower-level check used by the plugin and the CLI. `Verdict.violation` is `None`, `"limit"` or `"baseline"`.

### `Result`

| Attribute | Description |
|---|---|
| `complexity` | `ComplexityClass` (`.key`, `.name`, `.rank`, `.family`) |
| `fit` | the winning fit (`.label`, e.g. `"O(1.62^n)"`; `.error`; `.predict(n)`) |
| `fits` | fits for every class |
| `sizes`, `times` | the measurements |
| `confidence` | `"high"`, `"medium"` or `"low"` |
| `warnings` | list of strings |
| `attempts`, `seconds` | how many measurements were made, and the wall time used |
| `summary()`, `table()`, `ranking()`, `to_dict()` | formatting helpers |

### Exceptions

- `ComplexityError(AssertionError)`: a check failed. `.result` holds the `Result`.
- `InputFactoryError(BigOError)`: the `inputs` function raised.
- `TypeError`: unknown option name. The message lists the valid ones.
- `ValueError`: invalid option value.

### Command-line flags

| Flag | Meaning |
|---|---|
| `--bigo-save` | Write results to the baseline |
| `--bigo-baseline PATH` | Baseline location |
| `--bigo-strict` | Exact-class comparison |
| `--bigo-retries N` | Re-measure failing checks N times |
| `--bigo-report PATH` | Write a JSON report |
| `--bigo-skip` | Skip all complexity checks (also `BIGO_SKIP=1`) |
| `-m bigo` / `-m "not bigo"` | Select or exclude complexity checks |
