"""Accuracy benchmark for pytest-bigo's complexity classifier.

Runs reference functions with known complexity several times each, scores
the results, and exits nonzero if accuracy drops below the thresholds, so it
can gate CI.

    python examples/accuracy_check.py                    # 3 runs, default thresholds
    python examples/accuracy_check.py --runs 10 --seed 42
    python examples/accuracy_check.py --only quad,cubic --json results.json

Scoring:
  * family accuracy: the result is in the right family
    ({1, log n} < {n, n log n} < n^2 < n^3 < c^n). This is what the plugin's
    default (non-strict) checks use, so it is the number that matters.
  * exact accuracy: the exact class matched. Shown for information only, since
    O(1) and O(log n) can't reliably be told apart by timing.
  * false alarms: the result is in a *higher* family than the truth. In CI
    this would be a flaky failure, so the default threshold is zero.
"""

from __future__ import annotations

import argparse
import bisect
import json
import os
import platform
import random
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from pytest_bigo import __version__, classes, measure


# --------------------------------------------------------------------------- #
# reference functions
# --------------------------------------------------------------------------- #
def const(xs):
    return xs[0] if xs else None


def log_search(xs):
    return bisect.bisect_left(xs, len(xs) // 3)


def linear_sum(xs):
    total = 0
    for x in xs:
        total += x
    return total


def builtin_sum(xs):
    return sum(xs)


def nlogn_sort(xs):
    xs.sort()


def merge_sort(xs):
    if len(xs) <= 1:
        return xs
    m = len(xs) // 2
    a, b = merge_sort(xs[:m]), merge_sort(xs[m:])
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            out.append(a[i])
            i += 1
        else:
            out.append(b[j])
            j += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out


def quad_pairs(xs):
    n, c = len(xs), 0
    for i in range(n):
        for j in range(i + 1, n):
            if xs[i] == xs[j]:
                c += 1
    return c


def list_membership_loop(xs):  # the classic accidental O(n^2)
    seen = []
    for x in xs:
        if x not in seen:
            seen.append(x)
    return seen


def cubic(xs):
    n, s = len(xs), 0
    for _ in range(n):
        for _ in range(n):
            for _ in range(n):
                s += 1
    return s


def fib(n):
    return n if n < 2 else fib(n - 1) + fib(n - 2)


@dataclass
class Case:
    id: str
    label: str
    func: Callable
    inputs: Callable[[int], object] | None
    expected: str


def build_cases(rng: random.Random) -> list[Case]:
    # Deterministic inputs: each call derives its data from the master seed and n.
    seed = rng.randrange(2**32)
    rand_list = lambda n: random.Random(seed ^ n).sample(range(n * 2), n)
    sorted_list = lambda n: list(range(n))
    return [
        Case("const", "O(1) index", const, sorted_list, "1"),
        Case("bisect", "O(log n) bisect", log_search, sorted_list, "log n"),
        Case("loop", "O(n) loop sum", linear_sum, sorted_list, "n"),
        Case("sum", "O(n) builtin sum", builtin_sum, sorted_list, "n"),
        Case("sort", "O(n log n) list.sort", nlogn_sort, rand_list, "n log n"),
        Case("merge", "O(n log n) merge sort", merge_sort, rand_list, "n log n"),
        Case("quad", "O(n^2) pair loop", quad_pairs, rand_list, "n^2"),
        Case("member", "O(n^2) list membership", list_membership_loop, sorted_list, "n^2"),
        Case("cubic", "O(n^3) triple loop", cubic, rand_list, "n^3"),
        Case("fib", "O(c^n) naive fib", fib, None, "2^n"),
    ]


# --------------------------------------------------------------------------- #
# running and scoring
# --------------------------------------------------------------------------- #
@dataclass
class CaseResult:
    id: str
    label: str
    expected: str
    got: list[str] = field(default_factory=list)
    fits: list[str] = field(default_factory=list)
    seconds: list[float] = field(default_factory=list)

    def _cls(self, key: str) -> classes.ComplexityClass:
        return classes.parse(key)

    @property
    def exact(self) -> int:
        return sum(g == self.expected for g in self.got)

    @property
    def family(self) -> int:
        fam = self._cls(self.expected).family
        return sum(self._cls(g).family == fam for g in self.got)

    @property
    def false_alarms(self) -> int:
        fam = self._cls(self.expected).family
        return sum(self._cls(g).family > fam for g in self.got)


def environment() -> dict:
    return {
        "pytest_bigo": __version__,
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "ci": bool(os.environ.get("CI")),
    }


def run(cases: list[Case], runs: int, verbose: bool) -> list[CaseResult]:
    results = []
    for case in cases:
        cr = CaseResult(case.id, case.label, case.expected)
        for _ in range(runs):
            t0 = time.perf_counter()
            r = measure(case.func, case.inputs, name=case.label)
            cr.seconds.append(time.perf_counter() - t0)
            cr.got.append(r.complexity.key)
            cr.fits.append(r.fit.label)
        mark = "ok " if cr.family == runs and not cr.false_alarms else "BAD"
        print(
            f"[{mark}] {case.label:26s} expected {case.expected:8s} "
            f"family {cr.family}/{runs}  exact {cr.exact}/{runs}  "
            f"median {statistics.median(cr.seconds):.2f}s"
            + (f"  got {cr.fits}" if verbose or mark == "BAD" else ""),
            flush=True,
        )
        results.append(cr)
    return results


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--runs", type=int, default=3, help="runs per function (default 3)")
    p.add_argument("--seed", type=int, default=0, help="seed for input data (default 0)")
    p.add_argument("--only", help="comma-separated case ids, e.g. quad,cubic")
    p.add_argument(
        "--min-family",
        type=float,
        default=0.95,
        help="fail if family accuracy is below this (default 0.95)",
    )
    p.add_argument(
        "--max-false-alarms",
        type=int,
        default=0,
        help="fail if more results than this land in a too-high family (default 0)",
    )
    p.add_argument(
        "--max-case-seconds",
        type=float,
        default=5.0,
        help="fail if any case's median run time exceeds this (default 5)",
    )
    p.add_argument("--json", metavar="PATH", help="also write full results as JSON")
    p.add_argument("-v", "--verbose", action="store_true", help="show every fit")
    args = p.parse_args(argv)

    cases = build_cases(random.Random(args.seed))
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        unknown = wanted - {c.id for c in cases}
        if unknown:
            p.error(
                f"unknown case ids: {', '.join(sorted(unknown))}; "
                f"choose from {', '.join(c.id for c in cases)}"
            )
        cases = [c for c in cases if c.id in wanted]

    env = environment()
    print("environment: " + ", ".join(f"{k}={v}" for k, v in env.items()))
    print(f"runs={args.runs} seed={args.seed}\n")

    results = run(cases, args.runs, args.verbose)

    total = sum(len(r.got) for r in results)
    family = sum(r.family for r in results) / total
    exact = sum(r.exact for r in results) / total
    alarms = sum(r.false_alarms for r in results)
    slowest = max(results, key=lambda r: statistics.median(r.seconds))
    slowest_s = statistics.median(slowest.seconds)

    print(f"\nfamily accuracy  {family:7.1%}   (threshold >= {args.min_family:.0%})")
    print(f"exact accuracy   {exact:7.1%}   (informational)")
    print(f"false alarms     {alarms:7d}   (threshold <= {args.max_false_alarms})")
    print(
        f"slowest case     {slowest_s:6.2f}s   {slowest.label} "
        f"(threshold <= {args.max_case_seconds:.1f}s)"
    )

    failures = []
    if family < args.min_family:
        failures.append(f"family accuracy {family:.1%} < {args.min_family:.0%}")
    if alarms > args.max_false_alarms:
        failures.append(f"{alarms} false alarm(s) > {args.max_false_alarms}")
    if slowest_s > args.max_case_seconds:
        failures.append(f"{slowest.label} took {slowest_s:.2f}s > {args.max_case_seconds}s")

    if args.json:
        payload = {
            "environment": env,
            "settings": vars(args),
            "summary": {
                "family_accuracy": family,
                "exact_accuracy": exact,
                "false_alarms": alarms,
                "slowest_case_seconds": slowest_s,
                "passed": not failures,
            },
            "cases": [
                dict(asdict(r), exact=r.exact, family=r.family, false_alarms=r.false_alarms)
                for r in results
            ],
        }
        with open(args.json, "w") as fh:
            json.dump(payload, fh, indent=2)
        print(f"\nresults written to {args.json}")

    if failures:
        print("\nFAILED: " + "; ".join(failures))
        return 1
    print("\nPASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
