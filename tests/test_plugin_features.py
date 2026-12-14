"""Production plugin features: config, env, markers, reports, xdist, baselines."""

import json

import pytest

IMPL = """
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
"""

SIZES = "sizes=[100, 200, 400, 800, 1600], repeats=2"

TESTS = f"""
from impl import linear, quadratic

def test_linear(bigo):
    bigo.assert_complexity(linear, inputs=lambda n: list(range(n)), max="n", {SIZES})

def test_quadratic(bigo):
    bigo.assert_complexity(quadratic, inputs=lambda n: list(range(n)), max="n", {SIZES})

def test_plain():
    assert True
"""


@pytest.fixture
def project(pytester):
    pytester.makepyfile(impl=IMPL, test_checks=TESTS)
    return pytester


def test_m_bigo_selects_fixture_tests(project):
    result = project.runpytest("-m", "bigo")
    result.assert_outcomes(passed=1, failed=1, deselected=1)


def test_m_not_bigo_excludes_them(project):
    project.runpytest("-m", "not bigo").assert_outcomes(passed=1, deselected=2)


def test_env_var_skips(project, monkeypatch):
    monkeypatch.setenv("BIGO_SKIP", "1")
    project.runpytest().assert_outcomes(passed=1, skipped=2)


def test_json_report(project):
    result = project.runpytest("--bigo-report", "out/bigo.json")
    result.assert_outcomes(passed=2, failed=1)
    data = json.loads((project.path / "out" / "bigo.json").read_text(encoding="utf-8"))
    statuses = sorted(c["status"] for c in data["checks"])
    # The linear check may read as O(n) or O(n log n): both pass (same family).
    assert statuses[0] == "FAIL"
    assert statuses[1] in ("ok", "ok (same family)")
    check = next(c for c in data["checks"] if c["status"] == "FAIL")
    assert check["complexity"] == "n^2"
    assert check["limit"] == "O(n)"
    assert check["result"]["sizes"] == [100, 200, 400, 800, 1600]
    assert check["result"]["attempts"] == 2  # confirmed before failing


def test_github_step_summary(project, monkeypatch, tmp_path):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    project.runpytest()
    text = summary.read_text(encoding="utf-8")
    assert "### pytest-bigo complexity report" in text
    assert "FAIL" in text and "2 checks, 1 failed" in text


def test_github_summary_can_be_disabled(project, monkeypatch, tmp_path):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    project.makeini("[pytest]\nbigo_github_summary = false\n")
    project.runpytest()
    assert not summary.exists()


def test_retries_option_controls_attempts(project):
    project.runpytest("--bigo-retries", "0", "--bigo-report", "r.json")
    data = json.loads((project.path / "r.json").read_text(encoding="utf-8"))
    failed = next(c for c in data["checks"] if c["status"] == "FAIL")
    assert failed["result"]["attempts"] == 1


def test_ini_defaults_apply(pytester):
    pytester.makepyfile(impl=IMPL)
    pytester.makepyfile(
        test_ini="""
        from impl import linear

        def test_it(bigo):
            bigo.assert_complexity(linear, inputs=lambda n: list(range(n)), max="n")
        """
    )
    pytester.makeini("[pytest]\nbigo_points = 4\nbigo_repeats = 2\nbigo_max_n = 4096\n")
    pytester.runpytest("--bigo-report", "r.json").assert_outcomes(passed=1)
    check = json.loads((pytester.path / "r.json").read_text(encoding="utf-8"))["checks"][0]
    assert len(check["result"]["sizes"]) <= 4
    assert max(check["result"]["sizes"]) <= 4096


@pytest.mark.parametrize(
    "ini, message",
    [
        ("bigo_repeats = many", "bigo_repeats = 'many' is not a valid number"),
        ("bigo_repeats = 0", "invalid config: repeats must be an integer >= 1"),
        ("bigo_retries = x", "bigo_retries must be an integer"),
    ],
)
def test_bad_ini_values_are_usage_errors(pytester, ini, message):
    pytester.makeini(f"[pytest]\n{ini}\n")
    pytester.makepyfile("def test_x(): pass")
    result = pytester.runpytest()
    assert result.ret != 0
    assert message in result.stderr.str()


def test_strict_ini(pytester):
    pytester.makeini("[pytest]\nbigo_strict = true\n")
    pytester.makepyfile(
        """
        import random

        def test_sort(bigo):
            bigo.assert_complexity(
                sorted, lambda n: random.Random(n).sample(range(n), n), max="n", retries=0
            )
        """
    )
    result = pytester.runpytest("--bigo-report", "r.json")
    check = json.loads((pytester.path / "r.json").read_text(encoding="utf-8"))["checks"][0]
    # strict: n log n against max n must fail; n against n passes
    expected_fail = check["complexity"] == "n log n"
    result.assert_outcomes(passed=0 if expected_fail else 1, failed=1 if expected_fail else 0)


def test_baseline_future_version_rejected(project):
    (project.path / ".bigo.json").write_text(json.dumps({"version": 99, "tests": {}}))
    result = project.runpytest()
    assert result.ret != 0
    assert "format version 99" in result.stderr.str()


def test_baseline_corrupt_rejected(project):
    (project.path / ".bigo.json").write_text("{not json")
    result = project.runpytest()
    assert "cannot read baseline" in result.stderr.str()


def test_baseline_bad_entry_rejected(project):
    (project.path / ".bigo.json").write_text(
        json.dumps({"version": 1, "tests": {"x": {"complexity": "n^7"}}})
    )
    assert "bad entry for 'x'" in project.runpytest().stderr.str()


@pytest.mark.parametrize(
    "payload, message",
    [
        ([], "must contain a JSON object"),
        ({"version": 1, "tests": []}, "'tests' must be an object"),
        ({"version": True, "tests": {}}, "format version True"),
    ],
)
def test_malformed_baseline_structure_rejected(project, payload, message):
    (project.path / ".bigo.json").write_text(json.dumps(payload))
    result = project.runpytest()
    assert result.ret != 0
    assert message in result.stderr.str()


def test_baseline_merge_keeps_other_entries(project):
    other = {"elsewhere.py::test_old::f": {"complexity": "n"}}
    (project.path / ".bigo.json").write_text(json.dumps({"version": 1, "tests": other}))
    project.runpytest("--bigo-save", "-k", "linear")
    tests = json.loads((project.path / ".bigo.json").read_text(encoding="utf-8"))["tests"]
    assert "elsewhere.py::test_old::f" in tests
    assert any(k.endswith("test_linear::linear") for k in tests)


def test_marker_on_fixture_test_is_only_a_tag(pytester):
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.bigo
        def test_tagged(bigo):
            bigo.assert_complexity(len, inputs=lambda n: [0] * n, max="1",
                                   sizes=[100, 1000, 10000], repeats=2)
        """
    )
    pytester.runpytest().assert_outcomes(passed=1)


def test_multiple_checks_in_one_test_get_distinct_keys(pytester):
    pytester.makepyfile(
        """
        def f(xs):
            return len(xs)

        def test_twice(bigo):
            for _ in range(2):
                bigo.assert_complexity(f, inputs=lambda n: [0] * n,
                                       sizes=[100, 1000, 10000], repeats=2)
        """
    )
    pytester.runpytest("--bigo-save").assert_outcomes(passed=1)
    keys = json.loads((pytester.path / ".bigo.json").read_text(encoding="utf-8"))["tests"]
    assert sorted(k.rsplit("::", 1)[1] for k in keys) == ["f", "f#1"]


def test_measure_on_fixture_does_not_record(pytester):
    pytester.makepyfile(
        """
        def test_m(bigo):
            r = bigo.measure(len, inputs=lambda n: [0] * n, sizes=[10, 100, 1000])
            assert r.complexity.family == 0
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    assert "bigo complexity report" not in result.stdout.str()


def test_verbose_shows_warnings(pytester):
    pytester.makepyfile(
        """
        def test_w(bigo):
            bigo.assert_complexity(lambda n: None, sizes=[10, 20, 40])
        """
    )
    result = pytester.runpytest("-v")
    result.stdout.fnmatch_lines(["*warning: *fixed overhead dominates*"])


def test_xdist_records_reach_controller_and_baseline(project):
    result = project.runpytest_subprocess("-n", "2", "--bigo-save", "-p", "xdist")
    result.assert_outcomes(passed=2, failed=1)
    result.stdout.fnmatch_lines(["*bigo complexity report*", "*2 checks, 1 failed*"])
    assert "gw0" in result.stdout.str() or "workers" in result.stdout.str()
    tests = json.loads((project.path / ".bigo.json").read_text(encoding="utf-8"))["tests"]
    assert len(tests) == 2
