"""Command-line interface: measure a function without writing a test.

    bigo mypackage.utils:dedupe --inputs shuffled
    bigo mypackage.utils:dedupe --inputs shuffled --max "n log n"
    bigo mypackage.utils:dedupe --inputs mypackage.bench:make_rows --json out.json

Exit codes: 0 = ok, 1 = complexity above --max, 2 = usage error,
3 = the target or the input factory could not be imported or raised.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import random
import sys
from collections.abc import Callable
from typing import Any

from . import __version__, classes
from .engine import SETTING_NAMES, BigOError, Settings, evaluate

EXIT_OK, EXIT_EXCEEDS, EXIT_USAGE, EXIT_ERROR = 0, 1, 2, 3

BUILTIN_INPUTS: dict[str, Callable[[int], Any]] = {
    "n": lambda n: n,
    "list": lambda n: list(range(n)),
    "reversed": lambda n: list(range(n, 0, -1)),
    "shuffled": lambda n: random.Random(n).sample(range(n), n),
    "random-ints": lambda n: [random.Random(n + i).randrange(n * 10 + 1) for i in range(n)],
    "string": lambda n: "a" * n,
    "random-string": lambda n: "".join(random.Random(n).choices("abcdefghij", k=n)),
    "dict": lambda n: {i: i for i in range(n)},
    "set": lambda n: set(range(n)),
}


def _load(target: str) -> Any:
    """Import ``package.module:attr.path``."""
    if ":" not in target:
        raise BigOError(f"expected module:function, got {target!r} (e.g. mypkg.utils:dedupe)")
    module_name, _, attr_path = target.partition(":")
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    try:
        obj: Any = importlib.import_module(module_name)
    except Exception as exc:
        raise BigOError(f"cannot import {module_name!r}: {type(exc).__name__}: {exc}") from exc
    for part in attr_path.split("."):
        try:
            obj = getattr(obj, part)
        except AttributeError as exc:
            raise BigOError(f"{module_name!r} has no attribute {attr_path!r}") from exc
    if not callable(obj):
        raise BigOError(f"{target} is not callable")
    return obj


def _parse_sizes(text: str) -> list[int]:
    try:
        return [int(x.replace("_", "")) for x in text.split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--sizes must be comma-separated integers, got {text!r}"
        ) from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bigo",
        description="Measure how a Python function's running time grows with input size.",
        epilog="built-in --inputs: " + ", ".join(BUILTIN_INPUTS),
    )
    p.add_argument("target", help="function to measure, as module:function")
    p.add_argument(
        "--inputs",
        default="n",
        metavar="NAME|module:function",
        help="input factory taking n (default: n itself)",
    )
    p.add_argument("--max", metavar="CLASS", help='fail (exit 1) above this, e.g. "n log n"')
    p.add_argument("--strict", action="store_true", help="compare exact classes, not families")
    p.add_argument("--retries", type=int, default=1, help="re-measure before failing (default 1)")
    p.add_argument("--sizes", type=_parse_sizes, help="explicit sizes, e.g. 1000,10000,100000")
    p.add_argument("--json", metavar="PATH", help="write the full result as JSON ('-' = stdout)")
    p.add_argument("-q", "--quiet", action="store_true", help="print only the verdict line")
    for name in SETTING_NAMES:
        default = getattr(Settings, name)
        p.add_argument(
            f"--{name.replace('_', '-')}",
            type=type(default),
            default=None,
            metavar=type(default).__name__.upper(),
            help=f"measurement option (default {default})",
        )
    p.add_argument("--version", action="version", version=f"pytest-bigo {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.retries < 0:
        parser.error("--retries must be >= 0")

    limit = None
    if args.max:
        try:
            limit = classes.parse(args.max)
        except ValueError as exc:
            parser.error(str(exc))

    settings: dict[str, Any] = {
        name: getattr(args, name) for name in SETTING_NAMES if getattr(args, name) is not None
    }
    if args.sizes is not None:
        settings["sizes"] = args.sizes
    try:
        Settings.from_kwargs(**settings)
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))

    try:
        func = _load(args.target)
        inputs = BUILTIN_INPUTS.get(args.inputs) or _load(args.inputs)
        verdict = evaluate(
            func,
            inputs,
            limit=limit,
            strict=args.strict,
            retries=args.retries,
            name=args.target,
            **settings,
        )
    except BigOError as exc:
        print(f"bigo: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        print(f"bigo: error: {args.target} raised {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR

    result = verdict.result
    if args.json:
        payload = {
            "pytest_bigo": __version__,
            "limit": limit.name if limit else None,
            "passed": verdict.violation is None,
            "result": result.to_dict(),
        }
        text = json.dumps(payload, indent=2)
        if args.json == "-":
            print(text)
        else:
            with open(args.json, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")

    if verdict.violation is not None:
        if not args.quiet:
            print(verdict.message, file=sys.stderr)
        else:
            print(f"FAIL {result.name}: {result.fit.label} > {limit.name if limit else '?'}")
        return EXIT_EXCEEDS

    if args.json != "-":
        if args.quiet:
            print(f"OK {result.name}: {result.fit.label}")
        else:
            print(result.summary())
            print(result.table())
            for w in result.warnings:
                print(f"  warning: {w}")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
