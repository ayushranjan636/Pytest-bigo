"""End-to-end timing tests on functions with obvious complexity."""

import random

import pytest

from pytest_bigo import Args, ComplexityError, assert_complexity, measure


def linear(xs):
    total = 0
    for x in xs:
        total += x
    return total


def quadratic(xs):
    c = 0
    for a in xs:
        for b in xs:
            c += a == b
    return c


def find(haystack, needle):
    return needle in haystack


def test_measure_linear():
    r = measure(linear, lambda n: list(range(n)))
    assert r.complexity.family == 1
    assert len(r.sizes) >= 4
    assert "O(n" in r.summary()


def test_measure_quadratic():
    r = measure(quadratic, lambda n: list(range(n)))
    assert r.complexity.key == "n^2"


def test_explicit_sizes_and_default_inputs():
    # No `inputs`: the function receives n itself.
    r = measure(lambda n: sum(range(n)), sizes=[1000, 4000, 16000, 64000, 256000])
    assert r.sizes == [1000, 4000, 16000, 64000, 256000]
    assert r.complexity.family == 1


def test_args_helper_passes_multiple_arguments():
    r = measure(find, lambda n: Args(list(range(n)), needle=-1))
    assert r.complexity.family == 1


def test_assert_complexity_passes_and_fails():
    assert_complexity(linear, lambda n: list(range(n)), max="n")
    with pytest.raises(ComplexityError) as exc:
        assert_complexity(quadratic, lambda n: list(range(n)), max="n log n")
    msg = str(exc.value)
    assert "O(n^2)" in msg and "limit is O(n log n)" in msg
    assert exc.value.result.complexity.key == "n^2"


def test_strict_mode_distinguishes_neighbours():
    sorter = lambda xs: sorted(xs)
    gen = lambda n: random.Random(n).sample(range(n), n)
    assert_complexity(sorter, gen, max="n")  # same family: passes by default
    r = measure(sorter, gen)
    if r.complexity.key == "n log n":  # strict only fails if it really saw n log n
        with pytest.raises(ComplexityError):
            assert_complexity(sorter, gen, max="n", strict=True)


def test_bad_sizes():
    with pytest.raises(ValueError):
        measure(linear, sizes=[10, 10])
