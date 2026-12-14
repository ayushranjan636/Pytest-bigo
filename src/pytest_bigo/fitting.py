"""Curve fitting and model selection.

Given (n, time) samples we fit ``time = a + b * g(n)`` for every complexity
class using *relative* (1/t^2 weighted) least squares, so small and large
sizes count equally even though their timings differ by orders of magnitude.
The class with the lowest relative error wins, with a bias toward the
simpler class when two fits are nearly as good (Occam's razor). That bias
keeps timing noise from producing false "your code got slower" alarms.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .classes import ALL_CLASSES, ComplexityClass

# A more complex class must beat a simpler one by this relative margin
# before we believe it. Tuned on real CPython timings (see tests).
OCCAM_MARGIN = 0.15


@dataclass
class Fit:
    cls: ComplexityClass
    a: float  # constant overhead (seconds)
    b: float  # per-unit coefficient
    error: float  # relative RMS error (0.05 == 5% average misfit)
    base: float | None = None  # fitted base c for exponential c^n

    def g(self, n: float) -> float:
        if self.base is not None:
            return float(self.base ** min(float(n), 5000.0))
        return self.cls.g(n)

    def predict(self, n: float) -> float:
        return self.a + self.b * self.g(n)

    @property
    def label(self) -> str:
        if self.base is not None:
            return f"O({self.base:.2f}^n)"
        return self.cls.name


# Candidate bases for exponential growth: 1.1^n ... 4^n (covers fib's 1.618^n,
# subset enumeration's 2^n, 3-way branching, ...).
_EXP_BASES = [1.1 + 0.02 * i for i in range(146)]


def fit_class(cls: ComplexityClass, ns: Sequence[float], ts: Sequence[float]) -> Fit:
    """Non-negative weighted least squares for ``t = a + b*g(n)``.

    The exponential class also searches over the base ``c`` in ``c^n``.
    """
    if cls.key == "2^n":
        best: Fit | None = None
        for c in _EXP_BASES:
            if max(ns) * math.log(c) > 690:  # c^n would overflow a float
                break
            f = _fit_g(cls, [c**n for n in ns], ts)
            f.base = c
            if best is None or f.error < best.error:
                best = f
        if best is None:  # sizes far too large for exponential growth
            return Fit(cls=cls, a=0.0, b=0.0, error=math.inf, base=2.0)
        return best
    return _fit_g(cls, [cls.g(n) for n in ns], ts)


def _fit_g(cls: ComplexityClass, gs: Sequence[float], ts: Sequence[float]) -> Fit:
    gmax = max(gs) or 1.0
    xs = [g / gmax for g in gs]  # rescale so 2^n does not overflow the maths
    ws = [1.0 / (t * t) for t in ts]

    s = sum(ws)
    sx = sum(w * x for w, x in zip(ws, xs, strict=True))
    st = sum(w * t for w, t in zip(ws, ts, strict=True))
    sxx = sum(w * x * x for w, x in zip(ws, xs, strict=True))
    sxt = sum(w * x * t for w, x, t in zip(ws, xs, ts, strict=True))

    det = s * sxx - sx * sx
    if cls.rank == 0 or det <= 1e-300:
        a, bx = st / s, 0.0
    else:
        bx = (s * sxt - sx * st) / det
        a = (st - bx * sx) / s
        if bx < 0:  # growth can't be negative: fall back to constant
            a, bx = st / s, 0.0
        elif a < 0:  # overhead can't be negative: fit through the origin
            a, bx = 0.0, sxt / sxx

    preds = [a + bx * x for x in xs]
    err = math.sqrt(sum(((t - p) / t) ** 2 for t, p in zip(ts, preds, strict=True)) / len(ts))
    return Fit(cls=cls, a=a, b=bx / gmax, error=err)


def fit_all(ns: Sequence[float], ts: Sequence[float]) -> list[Fit]:
    if len(ns) != len(ts) or len(ns) < 3:
        raise ValueError("need at least 3 (n, time) samples to fit a curve")
    if any(t <= 0 for t in ts):
        raise ValueError("timings must be positive")
    return [fit_class(c, ns, ts) for c in ALL_CLASSES]


def select(fits: Sequence[Fit], margin: float = OCCAM_MARGIN) -> Fit:
    """Pick the winning fit.

    Walk from the simplest class upward and keep the first class whose error is
    within ``margin`` (relative) of the best error found, plus a small absolute
    floor so a near-perfect fit is not beaten by an equally perfect but more
    complex one.
    """
    best = min(f.error for f in fits)
    threshold = best * (1.0 + margin) + 0.01
    for f in sorted(fits, key=lambda f: f.cls.rank):
        if f.error <= threshold:
            return f
    return min(fits, key=lambda f: f.error)  # pragma: no cover - unreachable
