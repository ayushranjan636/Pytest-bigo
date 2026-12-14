"""Deterministic tests of the curve-fitting maths (synthetic data, no timing)."""

import math
import random

import pytest

from pytest_bigo import classes
from pytest_bigo.fitting import fit_all, select

SIZES = [2**k for k in range(6, 17)]


def synth(g, a=2e-6, growth=200.0, noise=0.05, ns=SIZES, seed=0):
    """Timings a + b*g(n) where the largest size is `growth` x the overhead."""
    rng = random.Random(seed)
    b = a * growth / g(max(ns))
    return [(a + b * g(n)) * (1 + rng.uniform(0, noise)) for n in ns]


@pytest.mark.parametrize(
    "cls",
    [classes.CONSTANT, classes.LINEAR, classes.LINEARITHMIC, classes.QUADRATIC, classes.CUBIC],
    ids=lambda c: c.key,
)
@pytest.mark.parametrize("seed", range(5))
def test_recovers_polynomial_classes(cls, seed):
    ns = SIZES if cls.rank <= 3 else [16 * k for k in range(1, 12)]
    ts = synth(cls.g, ns=ns, seed=seed)
    assert select(fit_all(ns, ts)).cls is cls


@pytest.mark.parametrize("base", [1.3, 1.618, 2.0, 3.0])
def test_recovers_exponential_base(base):
    ns = list(range(6, 26, 2))
    ts = synth(lambda n: base**n, ns=ns)
    best = select(fit_all(ns, ts))
    assert best.cls is classes.EXPONENTIAL
    assert best.base == pytest.approx(base, abs=0.03)


def test_fixed_overhead_does_not_fool_the_fit():
    # Huge constant overhead: only the largest sizes show linear growth.
    ts = synth(classes.LINEAR.g, a=1e-3, growth=5.0)
    assert select(fit_all(SIZES, ts)).cls is classes.LINEAR


def test_occam_prefers_simpler_class_on_flat_noise():
    rng = random.Random(1)
    ts = [1e-6 * (1 + rng.uniform(0, 0.1)) for _ in SIZES]
    assert select(fit_all(SIZES, ts)).cls.family == 0


def test_exponential_impossible_for_huge_sizes():
    ns = [10**5, 10**6, 10**7]
    fits = {f.cls.key: f for f in fit_all(ns, [1e-3, 1e-2, 1e-1])}
    assert math.isinf(fits["2^n"].error)


def test_input_validation():
    with pytest.raises(ValueError):
        fit_all([1, 2], [1.0, 2.0])
    with pytest.raises(ValueError):
        fit_all([1, 2, 3], [1.0, 0.0, 2.0])


@pytest.mark.parametrize(
    "text, key",
    [
        ("1", "1"),
        ("O(1)", "1"),
        ("constant", "1"),
        ("log n", "log n"),
        ("O(log n)", "log n"),
        ("n", "n"),
        ("linear", "n"),
        ("n log n", "n log n"),
        ("nlogn", "n log n"),
        ("O(n log n)", "n log n"),
        ("n^2", "n^2"),
        ("n**2", "n^2"),
        ("O(n²)", "n^2"),
        ("quadratic", "n^2"),
        ("n^3", "n^3"),
        ("2^n", "2^n"),
        ("exponential", "2^n"),
    ],
)
def test_parse(text, key):
    assert classes.parse(text).key == key


def test_parse_rejects_unknown():
    with pytest.raises(ValueError, match="Unknown complexity"):
        classes.parse("n^4")
