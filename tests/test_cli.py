"""The `bigo` command-line tool."""

import json
import subprocess
import sys

import pytest

from pytest_bigo import __version__
from pytest_bigo.cli import EXIT_ERROR, EXIT_EXCEEDS, EXIT_OK, main

MODULE = """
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

def make(n):
    return list(range(n))

def boom(xs):
    raise RuntimeError("kaboom")

def bad_inputs(n):
    raise ValueError("no data")

not_callable = 42
"""

FAST = ["--sizes", "100,200,400,800,1600", "--repeats", "2"]


@pytest.fixture
def mod(tmp_path, monkeypatch):
    (tmp_path / "algos_cli.py").write_text(MODULE)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "algos_cli"
    sys.modules.pop("algos_cli", None)


def test_ok(mod, capsys):
    assert main([f"{mod}:linear", "--inputs", "list", "--max", "n", *FAST]) == EXIT_OK
    out = capsys.readouterr().out
    assert "algos_cli:linear: O(n" in out
    assert "fit O(n" in out


def test_exceeds_limit(mod, capsys):
    code = main([f"{mod}:quadratic", "--inputs", "list", "--max", "n log n", *FAST])
    assert code == EXIT_EXCEEDS
    assert "is O(n^2), but the limit is O(n log n)" in capsys.readouterr().err


def test_quiet_output(mod, capsys):
    main([f"{mod}:quadratic", "--inputs", f"{mod}:make", "--max", "n", "-q", *FAST])
    assert capsys.readouterr().out.strip() == "FAIL algos_cli:quadratic: O(n^2) > O(n)"
    main([f"{mod}:linear", "--inputs", "list", "-q", *FAST])
    assert capsys.readouterr().out.startswith("OK algos_cli:linear: O(n")


def test_json_to_file_and_stdout(mod, tmp_path, capsys):
    main([f"{mod}:linear", "--inputs", "list", "--json", "r.json", "-q", *FAST])
    data = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert data["passed"] is True
    assert data["pytest_bigo"] == __version__
    capsys.readouterr()
    main([f"{mod}:linear", "--inputs", "list", "--json", "-", *FAST])
    assert json.loads(capsys.readouterr().out)["result"]["sizes"] == [100, 200, 400, 800, 1600]


@pytest.mark.parametrize(
    "args, message",
    [
        (["nocolon"], "expected module:function"),
        (["missing_mod_xyz:f"], "cannot import 'missing_mod_xyz'"),
        (["algos_cli:nope"], "has no attribute 'nope'"),
        (["algos_cli:not_callable"], "is not callable"),
        (["algos_cli:boom", "--inputs", "list"], "raised RuntimeError: kaboom"),
        (["algos_cli:linear", "--inputs", "algos_cli:bad_inputs"], "raised ValueError: no data"),
    ],
)
def test_errors_exit_3(mod, capsys, args, message):
    assert main([*args, *FAST]) == EXIT_ERROR
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    "args",
    [
        ["algos_cli:linear", "--max", "n^9"],
        ["algos_cli:linear", "--repeats", "0"],
        ["algos_cli:linear", "--retries", "-1"],
        ["algos_cli:linear", "--sizes", "a,b"],
    ],
)
def test_usage_errors_exit_2(mod, args):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


def test_builtin_inputs_all_work():
    from pytest_bigo.cli import BUILTIN_INPUTS

    for name, factory in BUILTIN_INPUTS.items():
        value = factory(5)
        assert value is not None, name


def test_python_dash_m_entry_point(mod):
    proc = subprocess.run(
        [sys.executable, "-m", "pytest_bigo", f"{mod}:linear", "--inputs", "list", "-q", *FAST],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("OK")


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out
