"""Plugin behaviour, exercised through pytest's own `pytester` fixture."""

import json

LINEAR_IMPL = """
def process(xs):
    seen = set()
    out = []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
"""

# The classic accidental regression: a set became a list.
QUADRATIC_IMPL = """
def process(xs):
    seen = []
    out = []
    for x in xs:
        if x not in seen:
            seen.append(x)
            out.append(x)
    return out
"""

FIXTURE_TEST = """
from impl import process

def test_dedupe(bigo):
    bigo.assert_complexity(process, inputs=lambda n: list(range(n)){max})
"""


def _write(pytester, impl, max_arg=', max="n log n"'):
    pytester.makepyfile(impl=impl)
    pytester.makepyfile(test_dedupe=FIXTURE_TEST.format(max=max_arg))


def test_fixture_passes(pytester):
    _write(pytester, LINEAR_IMPL)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["*bigo complexity report*", "*process  O(n*ok*"])


def test_fixture_fails_with_readable_message(pytester):
    _write(pytester, QUADRATIC_IMPL)
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*ComplexityError*process is O(n^2), but the limit is O(n log n)*", "*FAIL*"]
    )


def test_baseline_catches_regression(pytester):
    _write(pytester, LINEAR_IMPL, max_arg="")  # no max: baseline only
    pytester.runpytest("--bigo-save").assert_outcomes(passed=1)

    data = json.loads((pytester.path / ".bigo.json").read_text(encoding="utf-8"))
    (entry,) = data["tests"].values()
    assert entry["complexity"] in ("n", "n log n")

    pytester.makepyfile(impl=QUADRATIC_IMPL)
    result = pytester.runpytest("-p", "no:cacheprovider")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*process is O(n^2), was O(n*in the baseline*", "*REGRESSION*"])


def test_improvement_is_reported(pytester):
    _write(pytester, QUADRATIC_IMPL, max_arg="")
    pytester.runpytest("--bigo-save").assert_outcomes(passed=1)
    pytester.makepyfile(impl=LINEAR_IMPL)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["*improved*", "*--bigo-save*"])


def test_marker_form(pytester):
    pytester.makepyfile(
        """
        import pytest
        from pytest_bigo import complexity

        @complexity(max="n")
        def test_linear(n):
            sum(range(n))

        @pytest.mark.bigo(max="n")
        def test_quadratic(n):
            for i in range(n):
                for j in range(n):
                    pass
        """
    )
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["*test_linear?bigo? PASSED*", "*test_quadratic?bigo? FAILED*"])


def test_marker_requires_n(pytester):
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.bigo(max="n")
        def test_no_n():
            pass
        """
    )
    result = pytester.runpytest()
    assert result.ret != 0
    assert "must take an `n` argument" in result.stdout.str() + result.stderr.str()


def test_skip_flag(pytester):
    _write(pytester, QUADRATIC_IMPL)
    pytester.runpytest("--bigo-skip").assert_outcomes(skipped=1)


def test_custom_baseline_path(pytester):
    _write(pytester, LINEAR_IMPL, max_arg="")
    (pytester.path / "perf").mkdir()
    result = pytester.runpytest("--bigo-save", "--bigo-baseline", "perf/bigo.json")
    result.assert_outcomes(passed=1)
    assert (pytester.path / "perf" / "bigo.json").exists()
    assert not (pytester.path / ".bigo.json").exists()
