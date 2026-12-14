"""pytest-bigo: catch algorithmic complexity regressions in your test suite."""

from typing import Any

import pytest

from .classes import ALL_CLASSES, ComplexityClass, parse
from .engine import (
    Args,
    BigOError,
    ComplexityError,
    InputFactoryError,
    Result,
    Settings,
    Verdict,
    assert_complexity,
    evaluate,
    exceeds,
    measure,
)

__version__ = "1.0.0"

# Show public names in tracebacks, e.g. "pytest_bigo.ComplexityError".
for _obj in (Args, BigOError, ComplexityError, InputFactoryError, Result, Settings, Verdict):
    _obj.__module__ = __name__
del _obj


def complexity(max: str, **kwargs: Any) -> Any:
    """Decorator form: ``@complexity(max="n log n")`` on a test taking ``n``.

    The whole test body is timed for each size, so keep setup cheap, or use the
    ``bigo`` fixture to time only the function under test.
    """
    return pytest.mark.bigo(max=max, **kwargs)


__all__ = [
    "ALL_CLASSES",
    "Args",
    "BigOError",
    "ComplexityClass",
    "ComplexityError",
    "InputFactoryError",
    "Result",
    "Settings",
    "Verdict",
    "__version__",
    "assert_complexity",
    "complexity",
    "evaluate",
    "exceeds",
    "measure",
    "parse",
]
