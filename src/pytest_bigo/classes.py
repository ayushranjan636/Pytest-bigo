"""Complexity classes that pytest-bigo can detect.

Each class is a growth function g(n). A measurement is modelled as

    time(n) = a + b * g(n)        with a >= 0, b >= 0

where ``a`` absorbs fixed overhead (function-call cost, timer resolution)
and ``b`` is the per-unit cost.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ComplexityClass:
    name: str  # canonical display name, e.g. "O(n log n)"
    key: str  # short key, e.g. "n log n"
    rank: int  # strict ordering, higher = slower growth
    family: int  # coarse "degree" bucket used for noise-tolerant comparisons
    g: Callable[[float], float]

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.name

    def __lt__(self, other: ComplexityClass) -> bool:
        return self.rank < other.rank

    def __le__(self, other: ComplexityClass) -> bool:
        return self.rank <= other.rank


def _log(n: float) -> float:
    return math.log2(max(n, 2.0))


CONSTANT = ComplexityClass("O(1)", "1", 0, 0, lambda n: 1.0)
LOGARITHMIC = ComplexityClass("O(log n)", "log n", 1, 0, _log)
LINEAR = ComplexityClass("O(n)", "n", 2, 1, float)
LINEARITHMIC = ComplexityClass("O(n log n)", "n log n", 3, 1, lambda n: n * _log(n))
QUADRATIC = ComplexityClass("O(n^2)", "n^2", 4, 2, lambda n: float(n) ** 2)
CUBIC = ComplexityClass("O(n^3)", "n^3", 5, 3, lambda n: float(n) ** 3)
EXPONENTIAL = ComplexityClass("O(2^n)", "2^n", 6, 4, lambda n: 2.0 ** min(float(n), 1000.0))

ALL_CLASSES: list[ComplexityClass] = [
    CONSTANT,
    LOGARITHMIC,
    LINEAR,
    LINEARITHMIC,
    QUADRATIC,
    CUBIC,
    EXPONENTIAL,
]

_ALIASES: dict[str, ComplexityClass] = {}
for _c in ALL_CLASSES:
    _ALIASES[_c.key] = _c
    _ALIASES[_c.name.lower()] = _c

_EXTRA = {
    "constant": CONSTANT,
    "o1": CONSTANT,
    "log": LOGARITHMIC,
    "logn": LOGARITHMIC,
    "log(n)": LOGARITHMIC,
    "logarithmic": LOGARITHMIC,
    "linear": LINEAR,
    "nlogn": LINEARITHMIC,
    "n*log n": LINEARITHMIC,
    "n*log(n)": LINEARITHMIC,
    "n log(n)": LINEARITHMIC,
    "linearithmic": LINEARITHMIC,
    "n**2": QUADRATIC,
    "n²": QUADRATIC,
    "n2": QUADRATIC,
    "quadratic": QUADRATIC,
    "n**3": CUBIC,
    "n³": CUBIC,
    "n3": CUBIC,
    "cubic": CUBIC,
    "2**n": EXPONENTIAL,
    "exponential": EXPONENTIAL,
}
_ALIASES.update(_EXTRA)


def parse(value: str | ComplexityClass) -> ComplexityClass:
    """Turn user input like ``"n log n"``, ``"O(n^2)"`` or ``"quadratic"`` into a class."""
    if isinstance(value, ComplexityClass):
        return value
    text = str(value).strip().lower()
    if text.startswith("o(") and text.endswith(")"):
        text = text[2:-1].strip()
    text = " ".join(text.split())
    for candidate in (text, text.replace(" ", ""), "o(" + text + ")"):
        if candidate in _ALIASES:
            return _ALIASES[candidate]
    valid = ", ".join(repr(c.key) for c in ALL_CLASSES)
    raise ValueError(f"Unknown complexity {value!r}. Use one of: {valid}")
