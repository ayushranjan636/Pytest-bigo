"""pytest integration.

* ``bigo`` fixture and ``@pytest.mark.bigo`` / ``@complexity`` marker
* baseline file for regression detection (``--bigo-save``)
* terminal report, JSON report, GitHub Actions job summary
* project-wide defaults from pytest config (``bigo_*`` ini options)
* pytest-xdist support (workers send results to the controller)
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pytest

from . import __version__, classes
from .classes import ComplexityClass
from .engine import (
    SETTING_NAMES,
    ComplexityError,
    InputFactory,
    Limit,
    Result,
    Settings,
    evaluate,
    exceeds,
    measure,
)

DEFAULT_BASELINE = ".bigo.json"
BASELINE_VERSION = 1
MARKER = "bigo"
_INI_TYPES: dict[str, Callable[[str], Any]] = {
    "min_n": int,
    "max_n": int,
    "points": int,
    "repeats": int,
    "target_time": float,
    "budget": float,
    "margin": float,
}


@dataclass
class Record:
    """One complexity check, in a JSON-friendly form (so xdist can ship it)."""

    key: str
    nodeid: str
    measured: str  # display label, e.g. "O(n log n)" or "O(1.62^n)"
    complexity: str  # class key, e.g. "n log n"
    confidence: str
    limit: str | None
    baseline: str | None
    status: str  # ok | ok (same family) | new | improved | FAIL | REGRESSION
    warnings: list[str] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return self.status in ("FAIL", "REGRESSION")


@dataclass
class _State:
    baseline_path: Path
    baseline: dict[str, Any]
    save: bool
    strict: bool
    skip: bool
    retries: int
    defaults: dict[str, Any]
    report_path: Path | None
    github_summary: bool
    records: list[Record] = field(default_factory=list)


_STATE_KEY = pytest.StashKey[_State]()


# --------------------------------------------------------------------------- #
# configuration
# --------------------------------------------------------------------------- #
def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("bigo", "algorithmic complexity checks (pytest-bigo)")
    group.addoption(
        "--bigo-skip", action="store_true", help="skip all complexity checks (also: BIGO_SKIP=1)"
    )
    group.addoption(
        "--bigo-save", action="store_true", help="record measured complexities to the baseline file"
    )
    group.addoption(
        "--bigo-baseline",
        default=None,
        metavar="PATH",
        help=f"baseline file (default: {DEFAULT_BASELINE} in the rootdir)",
    )
    group.addoption(
        "--bigo-strict",
        action="store_true",
        default=None,
        help="compare exact classes (O(n) vs O(n log n)) instead of families",
    )
    group.addoption(
        "--bigo-retries",
        type=int,
        default=None,
        metavar="N",
        help="re-measure a failing check up to N times before failing (default 1)",
    )
    group.addoption(
        "--bigo-report",
        default=None,
        metavar="PATH",
        help="write a JSON report of every complexity check",
    )

    parser.addini("bigo_baseline", "baseline file path", default=DEFAULT_BASELINE)
    parser.addini(
        "bigo_strict", "compare exact classes instead of families", type="bool", default=False
    )
    parser.addini("bigo_retries", "re-measure failing checks this many times", default="1")
    parser.addini(
        "bigo_github_summary",
        "write a table to the GitHub Actions job summary when available",
        type="bool",
        default=True,
    )
    for name in SETTING_NAMES:
        parser.addini(f"bigo_{name}", f"default for the `{name}` measurement option")


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _read_defaults(config: pytest.Config) -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    for name in SETTING_NAMES:
        raw = config.getini(f"bigo_{name}")
        if raw in ("", None, []):
            continue
        try:
            defaults[name] = _INI_TYPES[name](str(raw).strip())
        except ValueError:
            raise pytest.UsageError(
                f"pytest-bigo: bigo_{name} = {raw!r} is not a valid number"
            ) from None
    try:
        Settings.from_kwargs(**defaults)
    except (TypeError, ValueError) as exc:
        raise pytest.UsageError(f"pytest-bigo: invalid config: {exc}") from exc
    return defaults


def _load_baseline(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise pytest.UsageError(f"pytest-bigo: cannot read baseline {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise pytest.UsageError(f"pytest-bigo: baseline {path} must contain a JSON object")
    version = data.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version > BASELINE_VERSION:
        raise pytest.UsageError(
            f"pytest-bigo: baseline {path} has format version {version!r}, but this "
            f"pytest-bigo ({__version__}) understands up to {BASELINE_VERSION}. Upgrade it."
        )
    tests = data.get("tests", {})
    if not isinstance(tests, dict):
        raise pytest.UsageError(f"pytest-bigo: baseline {path}: 'tests' must be an object")
    for key, entry in tests.items():
        try:
            classes.parse(entry["complexity"])
        except (KeyError, TypeError, ValueError):
            raise pytest.UsageError(
                f"pytest-bigo: baseline {path}: bad entry for {key!r}"
            ) from None
    return dict(tests)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"{MARKER}(max=None, strict=None, retries=None, **settings): complexity check. "
        "Added automatically to tests using the `bigo` fixture; on a test that takes "
        "`n` it times the whole test body for growing n.",
    )
    raw = config.getoption("--bigo-baseline") or config.getini("bigo_baseline")
    path = Path(raw)
    if not path.is_absolute():
        path = Path(config.rootpath) / path

    strict_opt = config.getoption("--bigo-strict")
    retries_opt = config.getoption("--bigo-retries")
    try:
        retries = int(retries_opt if retries_opt is not None else config.getini("bigo_retries"))
    except ValueError:
        raise pytest.UsageError("pytest-bigo: bigo_retries must be an integer") from None
    if retries < 0:
        raise pytest.UsageError("pytest-bigo: retries must be >= 0")

    report = config.getoption("--bigo-report")
    config.stash[_STATE_KEY] = _State(
        baseline_path=path,
        baseline=_load_baseline(path),
        save=config.getoption("--bigo-save"),
        strict=bool(strict_opt) if strict_opt is not None else config.getini("bigo_strict"),
        skip=config.getoption("--bigo-skip") or _env_flag("BIGO_SKIP"),
        retries=retries,
        defaults=_read_defaults(config),
        report_path=Path(report) if report else None,
        github_summary=config.getini("bigo_github_summary"),
    )


def _state(config: pytest.Config) -> _State:
    return config.stash[_STATE_KEY]


def _is_xdist_worker(config: pytest.Config) -> bool:
    return hasattr(config, "workerinput")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tag fixture-based checks with the marker so `-m bigo` selects them all."""
    for item in items:
        if "bigo" in getattr(item, "fixturenames", ()) and not item.get_closest_marker(MARKER):
            item.add_marker(MARKER)


# --------------------------------------------------------------------------- #
# the check shared by fixture and marker
# --------------------------------------------------------------------------- #
def _run_check(
    config: pytest.Config,
    *,
    nodeid: str,
    key_for: Callable[[str], str],
    func: Callable[..., Any],
    inputs: InputFactory | None,
    max_: Limit | None,
    strict: bool | None,
    retries: int | None,
    name: str | None,
    settings: dict[str, Any],
) -> Result:
    __tracebackhide__ = True
    st = _state(config)
    strict = st.strict if strict is None else bool(strict)
    retries = st.retries if retries is None else retries
    limit = classes.parse(max_) if max_ is not None else None
    options = {**st.defaults, **settings}

    # The key depends on the function name, which we only know for sure after
    # measuring; for the baseline lookup we use the declared name up front.
    label = name or getattr(func, "__qualname__", None) or repr(func)
    key = key_for(label)
    previous: ComplexityClass | None = None
    if key in st.baseline and not st.save:
        previous = classes.parse(st.baseline[key]["complexity"])

    verdict = evaluate(
        func,
        inputs,
        limit=limit,
        previous=previous,
        strict=strict,
        retries=retries,
        name=label,
        **options,
    )
    result = verdict.result

    if verdict.violation == "limit":
        status = "FAIL"
    elif verdict.violation == "baseline":
        status = "REGRESSION"
    elif previous is not None and exceeds(previous, result.complexity, strict):
        status = "improved"
    elif limit is not None and result.complexity.rank > limit.rank:
        status = "ok (same family)"
    elif limit is None and previous is None:
        status = "new"
    else:
        status = "ok"

    st.records.append(
        Record(
            key=key,
            nodeid=nodeid,
            measured=result.fit.label,
            complexity=result.complexity.key,
            confidence=result.confidence,
            limit=limit.name if limit else None,
            baseline=previous.name if previous else None,
            status=status,
            warnings=list(result.warnings),
            result=result.to_dict(),
        )
    )
    if verdict.violation is not None:
        raise ComplexityError(verdict.message, result)
    return result


class BigO:
    """The ``bigo`` fixture.

    >>> def test_sort(bigo):
    ...     bigo.assert_complexity(my_sort, inputs=random_list, max="n log n")
    """

    def __init__(self, request: pytest.FixtureRequest) -> None:
        self._config = request.config
        self._nodeid = request.node.nodeid
        self._count: dict[str, int] = {}

    def _key(self, name: str) -> str:
        idx = self._count.get(name, 0)
        self._count[name] = idx + 1
        suffix = name if idx == 0 else f"{name}#{idx}"
        return f"{self._nodeid}::{suffix}"

    def measure(
        self, func: Callable[..., Any], inputs: InputFactory | None = None, **kw: Any
    ) -> Result:
        """Measure and return the :class:`Result` without asserting anything."""
        return measure(func, inputs, **{**_state(self._config).defaults, **kw})

    def assert_complexity(
        self,
        func: Callable[..., Any],
        inputs: InputFactory | None = None,
        *,
        max: Limit | None = None,
        strict: bool | None = None,
        retries: int | None = None,
        name: str | None = None,
        **settings: Any,
    ) -> Result:
        """Fail if ``func`` grows faster than ``max`` or than its saved baseline.

        With ``max=None`` only the baseline (``pytest --bigo-save``) is checked.
        """
        __tracebackhide__ = True
        if _state(self._config).skip:
            pytest.skip("complexity checks disabled (--bigo-skip / BIGO_SKIP)")
        return _run_check(
            self._config,
            nodeid=self._nodeid,
            key_for=self._key,
            func=func,
            inputs=inputs,
            max_=max,
            strict=strict,
            retries=retries,
            name=name,
            settings=settings,
        )


@pytest.fixture
def bigo(request: pytest.FixtureRequest) -> BigO:
    """Assert how a function's running time grows with input size."""
    return BigO(request)


# --------------------------------------------------------------------------- #
# marker form: @pytest.mark.bigo(max="n log n") on a test that takes `n`
# --------------------------------------------------------------------------- #
def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    marker = metafunc.definition.get_closest_marker(MARKER)
    if marker is None or "bigo" in metafunc.fixturenames:
        return
    if "n" not in metafunc.fixturenames:
        raise pytest.UsageError(
            f"{metafunc.definition.nodeid}: @pytest.mark.bigo / @complexity tests must "
            "take an `n` argument (the input size), or use the `bigo` fixture instead"
        )
    metafunc.parametrize("n", [0], ids=["bigo"])


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
    marker = pyfuncitem.get_closest_marker(MARKER)
    # Fixture-based tests carry the marker only as a tag; they time themselves.
    if marker is None or "bigo" in pyfuncitem.fixturenames:
        return None
    __tracebackhide__ = True
    if _state(pyfuncitem.config).skip:
        pytest.skip("complexity checks disabled (--bigo-skip / BIGO_SKIP)")

    opts = dict(marker.kwargs)
    if marker.args:
        opts.setdefault("max", marker.args[0])
    max_ = opts.pop("max", None)
    strict = opts.pop("strict", None)
    retries = opts.pop("retries", None)

    test_fn = pyfuncitem.obj
    argnames = pyfuncitem._fixtureinfo.argnames
    base_args = {k: pyfuncitem.funcargs[k] for k in argnames if k != "n"}

    def run(n: int) -> Any:
        return test_fn(n=n, **base_args)

    run.__qualname__ = pyfuncitem.originalname
    _run_check(
        pyfuncitem.config,
        nodeid=pyfuncitem.nodeid,
        key_for=lambda _label: pyfuncitem.nodeid,
        func=run,
        inputs=None,
        max_=max_,
        strict=strict,
        retries=retries,
        name=pyfuncitem.originalname,
        settings=opts,
    )
    return True


# --------------------------------------------------------------------------- #
# pytest-xdist: ship worker records to the controller
# --------------------------------------------------------------------------- #
@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: Any, error: Any) -> None:
    payload = getattr(node, "workeroutput", {}).get("bigo_records")
    if payload:
        st = _state(node.config)
        st.records.extend(Record(**r) for r in json.loads(payload))


# --------------------------------------------------------------------------- #
# reporting and baseline persistence
# --------------------------------------------------------------------------- #
_STATUS_MARKUP = {
    "FAIL": {"red": True},
    "REGRESSION": {"red": True, "bold": True},
    "improved": {"green": True},
}


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    st = _state(config)
    if not st.records or _is_xdist_worker(config):
        return
    tr = terminalreporter
    tr.section("bigo complexity report")
    width = min(max(len(r.key) for r in st.records), 70)
    tr.write_line(
        f"{'check':<{width}}  {'measured':<13} {'limit':<11} {'baseline':<11} "
        f"{'confidence':<10} status"
    )
    for r in sorted(st.records, key=lambda r: r.key):
        key = r.key if len(r.key) <= width else "..." + r.key[-(width - 3) :]
        tr.write_line(
            f"{key:<{width}}  {r.measured:<13} {r.limit or '-':<11} "
            f"{r.baseline or '-':<11} {r.confidence:<10} {r.status}",
            **_STATUS_MARKUP.get(r.status, {}),
        )
        if config.getoption("verbose") > 0:
            for w in r.warnings:
                tr.write_line(f"    warning: {w}", yellow=True)
    failed = sum(r.failed for r in st.records)
    tr.write_line(f"\n{_count(len(st.records))}, {failed} failed")
    if st.save:
        tr.write_line(f"baseline saved to {st.baseline_path}", green=True)
    elif any(r.status == "improved" for r in st.records):
        tr.write_line("some checks improved; run with --bigo-save to lock that in")
    if st.report_path:
        tr.write_line(f"JSON report written to {st.report_path}")


def _count(n: int) -> str:
    return f"{n} check" if n == 1 else f"{n} checks"


def _github_summary(records: list[Record]) -> str:
    icon = {"FAIL": "❌", "REGRESSION": "❌", "improved": "🚀", "new": "🆕"}
    lines = [
        "### pytest-bigo complexity report",
        "",
        "| check | measured | limit | baseline | confidence | status |",
        "|---|---|---|---|---|---|",
    ]
    for r in sorted(records, key=lambda r: (not r.failed, r.key)):
        lines.append(
            f"| `{r.key}` | {r.measured} | {r.limit or '-'} | {r.baseline or '-'} | "
            f"{r.confidence} | {icon.get(r.status, '✅')} {r.status} |"
        )
    failed = sum(r.failed for r in records)
    lines += ["", f"**{_count(len(records))}, {failed} failed**", ""]
    return "\n".join(lines)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    config = session.config
    st = _state(config)
    if _is_xdist_worker(config):
        config.workeroutput["bigo_records"] = json.dumps(  # type: ignore[attr-defined]
            [asdict(r) for r in st.records]
        )
        return
    if not st.records:
        return

    if st.report_path:
        st.report_path.parent.mkdir(parents=True, exist_ok=True)
        st.report_path.write_text(
            json.dumps(
                {
                    "pytest_bigo": __version__,
                    "strict": st.strict,
                    "checks": [asdict(r) for r in sorted(st.records, key=lambda r: r.key)],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if st.github_summary and summary_file:
        try:
            with open(summary_file, "a", encoding="utf-8") as fh:
                fh.write(_github_summary(st.records))
        except OSError:  # pragma: no cover - never fail a run over the summary
            pass

    if st.save:
        data = dict(st.baseline)
        for r in st.records:
            data[r.key] = {
                "complexity": r.complexity,
                "fit": r.measured,
                "confidence": r.confidence,
            }
        payload = {"version": BASELINE_VERSION, "tests": dict(sorted(data.items()))}
        st.baseline_path.parent.mkdir(parents=True, exist_ok=True)
        st.baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
