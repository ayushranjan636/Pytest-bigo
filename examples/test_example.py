"""A realistic example: run with `pytest examples/ -v`.

`find_duplicates_slow` has the classic bug: membership tests on a list
inside a loop. Its test fails and the report shows why.
"""

import random

from pytest_bigo import Args, complexity


# ---- code under test ------------------------------------------------------
def find_duplicates_fast(items):
    seen, dupes = set(), set()
    for x in items:
        if x in seen:
            dupes.add(x)
        seen.add(x)
    return dupes


def find_duplicates_slow(items):
    seen, dupes = [], []
    for x in items:
        if x in seen:  # O(n) scan of a list, inside an O(n) loop
            dupes.append(x)
        seen.append(x)
    return dupes


def top_k(items, k):
    return sorted(items, reverse=True)[:k]


# ---- tests ----------------------------------------------------------------
def unique_ints(n):
    return random.sample(range(n * 10), n)


def test_fast_duplicates_are_linear(bigo):
    bigo.assert_complexity(find_duplicates_fast, inputs=unique_ints, max="n")


def test_slow_duplicates_are_caught(bigo):
    # This test FAILS on purpose: the function is O(n^2).
    bigo.assert_complexity(find_duplicates_slow, inputs=unique_ints, max="n log n")


def test_top_k_uses_args(bigo):
    bigo.assert_complexity(top_k, inputs=lambda n: Args(unique_ints(n), k=10), max="n log n")


@complexity(max="n")
def test_string_join_is_linear(n):
    "".join(["x"] * n)


def test_baseline_only(bigo):
    # No max=: run `pytest --bigo-save` once, then any later slowdown fails.
    bigo.assert_complexity(find_duplicates_fast, inputs=unique_ints)
