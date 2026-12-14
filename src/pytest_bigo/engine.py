"""Timing engine: runs a function at growing input sizes and classifies it."""

from __future__ import annotations

import asyncio
import dataclasses
import gc
import inspect
import math
import operator
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import classes
from .classes import ComplexityClass
from .fitting import OCCAM_MARGIN, Fit, fit_all, select

InputFactory = Callable[[int], Any]
Limit = str | ComplexityClass


class Args:
    """Return this from an ``inputs`` factory to pass several arguments.

    >>> inputs = lambda n: Args(list(range(n)), target=n - 1)
    """

    __slots__ = ("args", "kwargs")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = args
        self.kwargs = kwargs

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Args(*{self.args!r}, **{self.kwargs!r})"


class BigOError(Exception):
    """Base class for pytest-bigo errors that are not complexity failures."""


class InputFactoryError(BigOError):
    """The ``inputs`` factory raised while building data for size ``n``."""


@dataclass
class Settings:
    """Measurement settings. Every field can be passed to ``measure`` and
    ``assert_complexity`` as a keyword argument, or set project-wide in the
    pytest config (``bigo_<name>``)."""

    sizes: Sequence[int] | None = None  # explicit sizes; disables auto-sizing
    min_n: int = 4  # first size probed
    max_n: int = 2**18  # largest size ever used
    points: int = 10  # sizes measured after probing
    repeats: int = 5  # timings per size; the minimum is kept (least noisy)
    target_time: float = 0.05  # probe until one call takes about this long (s)
    budget: float = 3.0  # soft cap on the probe phase (s)
    margin: float = OCCAM_MARGIN  # how much better a more complex fit must be

    def __post_init__(self) -> None:
        positive_ints = {"min_n": 1, "max_n": 2, "points": 3, "repeats": 1}
        for name, minimum in positive_ints.items():
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
                raise ValueError(f"{name} must be an integer >= {minimum}, got {value!r}")
        for name in ("target_time", "budget"):
            value = getattr(self, name)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{name} must be a positive number, got {value!r}")
        if (
            isinstance(self.margin, bool)
            or not isinstance(self.margin, (int, float))
            or not math.isfinite(self.margin)
            or not 0 <= self.margin <= 5
        ):
            raise ValueError(f"margin must be between 0 and 5, got {self.margin!r}")
        if self.max_n < self.min_n:
            raise ValueError(f"max_n ({self.max_n}) must be >= min_n ({self.min_n})")
        if self.sizes is not None:
            if isinstance(self.sizes, (str, bytes)):
                raise ValueError("sizes= must be a sequence of integers, not a string")
            try:
                values = list(self.sizes)
                if any(isinstance(n, bool) for n in values):
                    raise TypeError
                sizes = sorted({operator.index(n) for n in values})
            except TypeError:
                raise ValueError("sizes= must be a sequence of integers") from None
            if len(sizes) < 3:
                raise ValueError("sizes= needs at least 3 distinct values")
            if sizes[0] < 0:
                raise ValueError("sizes= must not contain negative values")
            self.sizes = sizes

    @classmethod
    def from_kwargs(cls, **kwargs: Any) -> Settings:
        valid = {f.name for f in dataclasses.fields(cls)}
        unknown = sorted(set(kwargs) - valid)
        if unknown:
            raise TypeError(
                f"unknown option(s) {', '.join(unknown)}; "
                f"valid options are: {', '.join(sorted(valid))}"
            )
        return cls(**kwargs)


SETTING_NAMES: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(Settings) if f.name != "sizes"
)


@dataclass
class Result:
    """Outcome of one measurement."""

    name: str
    complexity: ComplexityClass
    fit: Fit
    fits: list[Fit]
    sizes: list[int]
    times: list[float]
    warnings: list[str] = field(default_factory=list)
    attempts: int = 1
    seconds: float = 0.0  # wall time spent measuring

    @property
    def confidence(self) -> str:
        """``high`` / ``medium`` / ``low``, from fit quality and the runner-up gap."""
        others = sorted(
            (f for f in self.fits if f.cls is not self.complexity), key=lambda f: f.error
        )
        gap = (others[0].error - self.fit.error) if others else 1.0
        if len(self.sizes) < 5 or self.fit.error > 0.25:
            return "low"
        if gap > 0.05 and self.fit.error < 0.1:
            return "high"
        return "medium"

    def table(self) -> str:
        lines = [f"  {'n':>10}  {'time':>12}  {'fit ' + self.fit.label:>16}"]
        for n, t in zip(self.sizes, self.times, strict=True):
            lines.append(f"  {n:>10,}  {_fmt(t):>12}  {_fmt(self.fit.predict(n)):>16}")
        return "\n".join(lines)

    def ranking(self, top: int = 3) -> str:
        best = sorted(self.fits, key=lambda f: f.error)[:top]
        return ", ".join(f"{f.label} ({f.error:.1%} err)" for f in best)

    def summary(self) -> str:
        return (
            f"{self.name}: {self.fit.label} "
            f"[confidence: {self.confidence}; closest fits: {self.ranking()}]"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "complexity": self.complexity.key,
            "fit": self.fit.label,
            "confidence": self.confidence,
            "error": round(self.fit.error, 6),
            "ranking": [
                {"class": f.label, "error": round(f.error, 6)}
                for f in sorted(self.fits, key=lambda f: f.error)
                if math.isfinite(f.error)
            ],
            "sizes": self.sizes,
            "times": self.times,
            "warnings": self.warnings,
            "attempts": self.attempts,
            "seconds": round(self.seconds, 3),
        }


def _fmt(seconds: float) -> str:
    if seconds >= 1:
        return f"{seconds:.3f} s"
    if seconds >= 1e-3:
        return f"{seconds * 1e3:.3f} ms"
    if seconds >= 1e-6:
        return f"{seconds * 1e6:.2f} us"
    return f"{seconds * 1e9:.0f} ns"


# --------------------------------------------------------------------------- #
# calling user code
# --------------------------------------------------------------------------- #
class _Caller:
    """Calls the function under test; runs coroutines on a private event loop."""

    def __init__(self, func: Callable[..., Any]) -> None:
        if not callable(func):
            raise TypeError(f"expected a callable, got {type(func).__name__}")
        self.func = func
        self.is_async = inspect.iscoroutinefunction(func)
        self.loop: asyncio.AbstractEventLoop | None = None

    def __enter__(self) -> _Caller:
        if self.is_async:
            self.loop = asyncio.new_event_loop()
        return self

    def __exit__(self, *exc: Any) -> None:
        if self.loop is not None:
            self.loop.close()
            self.loop = None

    def __call__(self, value: Any) -> None:
        if isinstance(value, Args):
            out = self.func(*value.args, **value.kwargs)
        else:
            out = self.func(value)
        if self.loop is not None:
            self.loop.run_until_complete(out)


def _make_input(inputs: InputFactory | None, n: int) -> Any:
    if inputs is None:
        return n
    try:
        return inputs(n)
    except Exception as exc:
        raise InputFactoryError(f"inputs({n}) raised {type(exc).__name__}: {exc}") from exc


def _time_size(call: _Caller, inputs: InputFactory | None, n: int, repeats: int) -> float:
    """Best-of-``repeats`` time for one call at size ``n``.

    Input generation is never timed. Very fast calls are batched so timer
    resolution does not dominate, and the garbage collector is paused while
    the clock runs.
    """
    probe = _make_input(inputs, n)
    t0 = time.perf_counter()
    call(probe)
    single = max(time.perf_counter() - t0, 1e-9)
    del probe

    batch = 1
    if single < 1e-3:
        batch = min(10_000, max(1, int(2e-3 / single)))
    # Fresh inputs per call when memory allows; otherwise reuse a few (only
    # happens for large n with very fast, i.e. sub-linear, calls).
    distinct = batch if inputs is None else max(1, min(batch, 500_000 // max(n, 1)))
    if single > 0.01:  # long calls are less noisy; save wall time
        repeats = min(repeats, 3)

    best = math.inf
    for _ in range(repeats):
        values = [_make_input(inputs, n) for _ in range(distinct)]
        order = [values[i % distinct] for i in range(batch)]
        gc_was_enabled = gc.isenabled()
        gc.collect()
        gc.disable()
        try:
            t0 = time.perf_counter()
            for v in order:
                call(v)
            elapsed = time.perf_counter() - t0
        finally:
            if gc_was_enabled:
                gc.enable()
        best = min(best, elapsed / batch)
        del values, order
    return max(best, 1e-9)


# --------------------------------------------------------------------------- #
# choosing sizes
# --------------------------------------------------------------------------- #
def _next_size(n: int, t: float, slope: float, limit: float, max_n: int) -> int:
    """Largest step (up to doubling) whose predicted call time stays <= limit."""
    candidate = min(n * 2, max_n)
    while candidate > n:
        if t * (candidate / n) ** slope <= limit:
            return candidate
        candidate = n + (candidate - n) // 2
    return n


def _geometric(lo: int, hi: int, count: int) -> list[int]:
    if hi <= lo:
        return [lo]
    ratio = (hi / lo) ** (1 / max(count - 1, 1))
    return sorted({max(1, round(lo * ratio**i)) for i in range(count)} | {hi})


def _auto_sizes(
    call: _Caller, inputs: InputFactory | None, s: Settings
) -> tuple[list[int], list[float], list[str]]:
    """Pick sizes automatically in two phases.

    1. **Probe**: grow n (one timing each) until a call takes ``target_time``.
       Each step extrapolates the local log-log slope, doubled when growth looks
       super-polynomial, so exponential code cannot hang the run.
    2. **Measure**: time ``points`` sizes spread geometrically over the useful
       range, ``repeats`` timings each.
    """
    warnings: list[str] = []
    start = time.perf_counter()
    probe_n: list[int] = []
    probe_t: list[float] = []
    n = s.min_n
    while True:
        t = _time_size(call, inputs, n, 1)
        probe_n.append(n)
        probe_t.append(t)
        if t >= s.target_time or n >= s.max_n:
            break
        if time.perf_counter() - start > s.budget / 2:
            warnings.append("probe phase hit the time budget; sizes may be small")
            break
        slope = 2.0
        if len(probe_n) >= 2:
            slope = math.log(probe_t[-1] / probe_t[-2]) / math.log(probe_n[-1] / probe_n[-2])
            slope = max(slope, 1.0)
            if slope > 3.5:  # faster than any common polynomial: be careful
                slope *= 2
        nxt = _next_size(n, t, slope, s.target_time * 2, s.max_n)
        if nxt <= n:
            break
        n = nxt

    n_hi, t_hi = probe_n[-1], probe_t[-1]
    # Skip sizes where fixed overhead swamps the signal, but keep a range of
    # up to 1024x so O(n) and O(n log n) can be told apart.
    n_lo = max(1, n_hi // 1024)
    for pn, pt in zip(probe_n, probe_t, strict=True):
        if pt <= t_hi / 1000:
            n_lo = max(n_lo, pn)
    n_lo = min(n_lo, max(1, n_hi // 4)) if n_hi >= 8 else 1

    ns = _geometric(n_lo, n_hi, s.points)
    ts = [_time_size(call, inputs, k, s.repeats) for k in ns]

    if len(ns) < 4:
        warnings.append(
            f"only {len(ns)} distinct sizes available; pass explicit sizes= "
            "with a wider range for a reliable result"
        )
    return ns, ts, warnings


# --------------------------------------------------------------------------- #
# fitting
# --------------------------------------------------------------------------- #
def _growth_ratio(ts: Sequence[float]) -> float:
    """Median of the last few timings over the median of the first few.

    The two samples must never overlap. With three sizes, taking three from
    each end compares the entire data set with itself and reports a ratio of
    exactly 1.0, which can make a quadratic function look constant.
    """
    k = max(1, len(ts) // 2) if len(ts) < 6 else 3
    head = statistics.median(ts[:k])
    tail = statistics.median(ts[-k:])
    return tail / head


def _robust_fit(
    call: _Caller,
    inputs: InputFactory | None,
    ns: list[int],
    ts: list[float],
    s: Settings,
) -> tuple[list[Fit], Fit]:
    """Fit, re-time outliers, refit; never report growth that isn't there.

    Timing noise only ever makes a call look *slower* (a context switch, a GC
    pause), so re-timing an outlier and keeping the minimum removes spikes.
    """
    for _ in range(2):
        fits = fit_all(ns, ts)
        best = select(fits, s.margin)
        residuals = [abs(t - best.predict(n)) / t for n, t in zip(ns, ts, strict=True)]
        median = sorted(residuals)[len(residuals) // 2]
        suspects = [i for i, r in enumerate(residuals) if r > max(0.25, 3 * median)]
        if not suspects:
            break
        for i in suspects:
            ts[i] = min(ts[i], _time_size(call, inputs, ns[i], s.repeats))

    fits = fit_all(ns, ts)
    best = select(fits, s.margin)
    # If time barely grew across a wide range, it is O(1)/O(log n), whatever
    # a curve squeezed through the noise might say.
    if best.cls.family > 0 and _growth_ratio(ts) < 1.5 and ns[-1] >= 8 * ns[0]:
        best = select([f for f in fits if f.cls.family == 0], s.margin)
    return fits, best


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def measure(
    func: Callable[..., Any],
    inputs: InputFactory | None = None,
    *,
    name: str | None = None,
    **settings: Any,
) -> Result:
    """Measure how ``func``'s running time grows with input size.

    ``inputs(n)`` builds the argument for size ``n`` (never timed). If omitted,
    ``func`` receives ``n`` itself. Return :class:`Args` from ``inputs`` to pass
    several arguments. ``async def`` functions are supported. Keyword options
    are the fields of :class:`Settings`.
    """
    s = Settings.from_kwargs(**settings)
    label = name or getattr(func, "__qualname__", None) or repr(func)
    if inputs is not None and not callable(inputs):
        raise TypeError("inputs must be a callable taking n, e.g. lambda n: list(range(n))")
    started = time.perf_counter()
    with _Caller(func) as call:
        if s.sizes is not None:
            ns = list(s.sizes)
            ts = [_time_size(call, inputs, n, s.repeats) for n in ns]
            warnings: list[str] = []
        else:
            ns, ts, warnings = _auto_sizes(call, inputs, s)
        fits, best = _robust_fit(call, inputs, ns, ts, s)
    if ts[-1] < 1e-5:
        warnings.append(
            "largest measured call took under 10us; fixed overhead dominates, so "
            "growth may be under-estimated (use larger sizes=)"
        )
    return Result(
        name=label,
        complexity=best.cls,
        fit=best,
        fits=fits,
        sizes=ns,
        times=ts,
        warnings=warnings,
        seconds=time.perf_counter() - started,
    )


class ComplexityError(AssertionError):
    """Raised when measured complexity is worse than allowed."""

    def __init__(self, message: str, result: Result) -> None:
        super().__init__(message)
        self.result = result


def exceeds(measured: ComplexityClass, limit: ComplexityClass, strict: bool) -> bool:
    """Is ``measured`` worse than ``limit``?

    Non-strict mode (default) fails only when the measured class is in a higher
    *family*: {O(1), O(log n)} < {O(n), O(n log n)} < O(n^2) < O(n^3) < O(c^n).
    Neighbours inside a family are hard to tell apart by timing alone, so
    treating them as different would make tests flaky.
    """
    if strict:
        return measured.rank > limit.rank
    return measured.family > limit.family


@dataclass
class Verdict:
    result: Result
    violation: str | None  # None, "limit" or "baseline"
    limit: ComplexityClass | None
    previous: ComplexityClass | None

    @property
    def message(self) -> str:
        assert self.violation is not None
        ref = self.previous if self.violation == "baseline" else self.limit
        assert ref is not None
        return failure_message(
            self.result, ref, previous=ref if self.violation == "baseline" else None
        )


def evaluate(
    func: Callable[..., Any],
    inputs: InputFactory | None = None,
    *,
    limit: ComplexityClass | None = None,
    previous: ComplexityClass | None = None,
    strict: bool = False,
    retries: int = 1,
    name: str | None = None,
    **settings: Any,
) -> Verdict:
    """Measure and judge against a limit and/or a baseline class.

    A failing measurement is repeated up to ``retries`` times and the check
    fails only if every attempt fails, so one noisy run never breaks a build.
    The best (lowest) result across attempts is reported.
    """
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ValueError("retries must be a non-negative integer")

    def violation(r: Result) -> str | None:
        if limit is not None and exceeds(r.complexity, limit, strict):
            return "limit"
        if previous is not None and exceeds(r.complexity, previous, strict):
            return "baseline"
        return None

    best: Result | None = None
    attempts = 0
    for attempt in range(1, retries + 2):
        attempts = attempt
        r = measure(func, inputs, name=name, **settings)
        if best is None or r.complexity.rank < best.complexity.rank:
            best = r
        if violation(r) is None:
            best = r
            break
    assert best is not None
    best.attempts = attempts
    return Verdict(best, violation(best), limit, previous)


def assert_complexity(
    func: Callable[..., Any],
    inputs: InputFactory | None = None,
    *,
    max: Limit,
    strict: bool = False,
    retries: int = 1,
    **kwargs: Any,
) -> Result:
    """Fail with :class:`ComplexityError` if ``func`` grows faster than ``max``."""
    __tracebackhide__ = True
    verdict = evaluate(
        func, inputs, limit=classes.parse(max), strict=strict, retries=retries, **kwargs
    )
    if verdict.violation is not None:
        raise ComplexityError(verdict.message, verdict.result)
    return verdict.result


def failure_message(
    result: Result, limit: ComplexityClass, previous: ComplexityClass | None = None
) -> str:
    head = f"{result.name} is {result.complexity.name}, "
    if previous is not None:
        head += f"was {previous.name} in the baseline"
    else:
        head += f"but the limit is {limit.name}"
    parts = [
        head,
        f"  closest fits: {result.ranking()}",
        f"  confidence:   {result.confidence}",
    ]
    if result.attempts > 1:
        parts.append(f"  confirmed:    failed on all {result.attempts} attempts")
    parts += ["", result.table()]
    parts += [f"  warning: {w}" for w in result.warnings]
    return "\n".join(parts)
