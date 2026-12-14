"""Engine features: settings validation, error handling, async, retries."""

import asyncio

import pytest

import pytest_bigo.engine as m
from pytest_bigo import (
    Args,
    InputFactoryError,
    Settings,
    classes,
    evaluate,
    exceeds,
    measure,
)
from pytest_bigo.fitting import fit_all, select

FAST = {"sizes": [1000, 4000, 16000, 64000], "repeats": 2}


# ---- settings ------------------------------------------------------------
@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"repeats": 0}, "repeats must be an integer >= 1"),
        ({"points": 2}, "points must be an integer >= 3"),
        ({"min_n": 1.5}, "min_n must be an integer"),
        ({"target_time": 0}, "target_time must be a positive number"),
        ({"target_time": float("nan")}, "target_time must be a positive number"),
        ({"target_time": float("inf")}, "target_time must be a positive number"),
        ({"budget": -1}, "budget must be a positive number"),
        ({"budget": True}, "budget must be a positive number"),
        ({"margin": 9}, "margin must be between 0 and 5"),
        ({"margin": float("nan")}, "margin must be between 0 and 5"),
        ({"min_n": 100, "max_n": 10}, "max_n (10) must be >= min_n (100)"),
        ({"sizes": [5, 5, 6]}, "at least 3 distinct"),
        ({"sizes": [-1, 2, 3]}, "negative"),
        ({"sizes": [1.5, 2.5, 3.5]}, "sequence of integers"),
        ({"sizes": [1, True, 3]}, "sequence of integers"),
        ({"sizes": "123"}, "not a string"),
    ],
)
def test_settings_validation(kwargs, message):
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace(")", r"\)")):
        Settings(**kwargs)


def test_unknown_option_lists_valid_ones():
    with pytest.raises(TypeError, match=r"unknown option.*repeets.*valid options are"):
        measure(len, repeets=3)


def test_sizes_are_sorted_and_deduplicated():
    assert Settings(sizes=[400, 100, 200, 100]).sizes == [100, 200, 400]


# ---- error handling --------------------------------------------------------
def test_non_callable_target():
    with pytest.raises(TypeError, match="expected a callable"):
        measure(42)  # type: ignore[arg-type]


def test_non_callable_inputs():
    with pytest.raises(TypeError, match="inputs must be a callable"):
        measure(len, [1, 2, 3])  # type: ignore[arg-type]


def test_input_factory_errors_are_explained():
    def bad_inputs(n):
        raise KeyError("missing")

    with pytest.raises(InputFactoryError, match=r"inputs\(1000\) raised KeyError"):
        measure(len, bad_inputs, **FAST)


def test_errors_in_the_function_propagate_unchanged():
    def broken(xs):
        raise ZeroDivisionError("boom")

    with pytest.raises(ZeroDivisionError, match="boom"):
        measure(broken, lambda n: [0] * n, **FAST)


# ---- async + Args ---------------------------------------------------------
async def async_linear(xs):
    total = 0
    for x in xs:
        total += x
    await asyncio.sleep(0)
    return total


def test_async_functions_are_supported():
    r = measure(async_linear, lambda n: list(range(n)))
    assert r.complexity.family == 1


def test_args_with_keywords():
    def search(items, *, target):
        return target in items

    r = measure(search, lambda n: Args(list(range(n)), target=-1))
    assert r.complexity.family == 1


# ---- result object --------------------------------------------------------
def test_result_to_dict_is_json_ready():
    import json

    r = _fake_result("n")
    r.times = [1e-6, 2e-6, 3e-6, 4e-6, 5e-6]
    r.seconds = 0.01
    d = r.to_dict()
    json.dumps(d)
    assert d["complexity"] == "n"
    assert d["sizes"] == [100, 200, 400, 800, 1600]
    assert [f["error"] for f in d["ranking"]] == sorted(f["error"] for f in d["ranking"])
    assert any(f["class"] == r.fit.label for f in d["ranking"])
    assert d["attempts"] == 1
    assert d["seconds"] == 0.01


def test_select_prefers_simpler_class_when_fits_are_close():
    # This is intentional: a more complex class must be meaningfully better,
    # not merely the lowest-error fit on a noisy machine.
    linear = classes.LINEAR
    nlogn = classes.LINEARITHMIC
    fits = [
        m.Fit(cls=linear, a=0.0, b=1.0, error=0.10),
        m.Fit(cls=nlogn, a=0.0, b=1.0, error=0.09),
    ]
    assert select(fits).cls is linear


def test_small_calls_warn_about_overhead():
    r = measure(lambda n: None, sizes=[10, 20, 40, 80])
    assert any("fixed overhead dominates" in w for w in r.warnings)


# ---- flat-growth safeguard -------------------------------------------------
@pytest.mark.parametrize("size", [3, 4, 5])
def test_growing_code_is_not_forced_to_constant_with_few_sizes(size):
    # Regression: 3-sample head/tail windows used to overlap, producing a
    # growth ratio of exactly 1.0 and falsely classifying this as O(1).
    def quadratic(n):
        return sum(i == j for i in range(n) for j in range(n))

    sizes = [10 * 4**i for i in range(size)]
    r = measure(quadratic, sizes=sizes, repeats=2)
    assert r.complexity.key == "n^2"
    assert r.times[-1] > 10 * r.times[0]


@pytest.mark.parametrize(
    "values, expected",
    [
        ([1.0, 1.0, 1.0], 1.0),
        ([1.0, 100.0, 10000.0], 10000.0),
        ([1.0, 2.0, 3.0, 4.0], 7 / 3),
        ([1.0, 2.0, 3.0, 4.0, 5.0], 3.0),
        ([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], 2.5),
    ],
)
def test_growth_ratio_uses_disjoint_samples(values, expected):
    assert m._growth_ratio(values) == expected


# ---- retries / confirmation (deterministic: measure is faked) -------------
def _fake_result(cls_key: str) -> m.Result:
    cls = classes.parse(cls_key)
    ns = [100, 200, 400, 800, 1600]
    ts = [1e-6 + 1e-9 * cls.g(n) for n in ns]
    fits = fit_all(ns, ts)
    best = next(f for f in fits if f.cls is cls)
    return m.Result("f", cls, best, fits, ns, ts)


@pytest.fixture
def scripted(monkeypatch):
    """Make `measure` return a scripted sequence of classes."""
    calls = []

    def install(*keys):
        seq = list(keys)

        def fake(func, inputs=None, *, name=None, **kw):
            calls.append(1)
            return _fake_result(seq.pop(0))

        monkeypatch.setattr(m, "measure", fake)
        return calls

    return install


def test_one_noisy_failure_is_retried_and_passes(scripted):
    calls = scripted("n^2", "n")
    v = evaluate(len, limit=classes.parse("n"), retries=1)
    assert v.violation is None
    assert v.result.complexity.key == "n"
    assert v.result.attempts == 2
    assert len(calls) == 2


def test_consistent_failure_fails_after_all_attempts(scripted):
    scripted("n^2", "n^3", "n^2")
    v = evaluate(len, limit=classes.parse("n"), retries=2)
    assert v.violation == "limit"
    assert v.result.attempts == 3
    assert v.result.complexity.key == "n^2"  # best of the attempts is reported
    assert "failed on all 3 attempts" in v.message


def test_no_retry_when_passing(scripted):
    calls = scripted("n")
    evaluate(len, limit=classes.parse("n"), retries=5)
    assert len(calls) == 1


def test_retries_zero_means_single_attempt(scripted):
    scripted("n^2")
    v = evaluate(len, limit=classes.parse("n"), retries=0)
    assert v.violation == "limit" and v.result.attempts == 1


def test_baseline_violation(scripted):
    scripted("n^2", "n^2")
    v = evaluate(len, previous=classes.parse("n"))
    assert v.violation == "baseline"
    assert "was O(n) in the baseline" in v.message


@pytest.mark.parametrize("retries", [-1, 1.5, True])
def test_invalid_retries_rejected(retries):
    with pytest.raises(ValueError, match="retries"):
        evaluate(len, retries=retries)


def test_exceeds_family_and_strict():
    n, nlogn, n2 = (classes.parse(k) for k in ("n", "n log n", "n^2"))
    assert not exceeds(nlogn, n, strict=False)
    assert exceeds(nlogn, n, strict=True)
    assert exceeds(n2, nlogn, strict=False)
    assert not exceeds(n, n2, strict=True)


def test_select_never_picks_infinite_fit():
    ns = [10**5, 10**6, 10**7]
    assert select(fit_all(ns, [1e-3, 1e-2, 1e-1])).cls.key == "n"
