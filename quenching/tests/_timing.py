"""How a test holds the speed of a rule on a loaded machine: CPU time, never the wall clock, and a
ratio between two sizes, never a fixed limit (spec 2863)."""
from __future__ import annotations

import os
import time

GROWTH = 8          # the large input is this many times the small one
CEILING = 24        # a linear rule costs ~8 times as much on it, a quadratic one ~64
FLOOR = 0.1         # seconds under which the clock's own step decides, never the rule


def children_cpu() -> float:
    """CPU seconds of the finished subprocesses, for a rule run as one. Windows counts none, so
    there it is the wall clock."""
    if os.name == "nt":
        return time.perf_counter()
    spent = os.times()
    return spent.children_user + spent.children_system


def best_cpu(call, runs: int = 3, clock=time.process_time) -> float:
    """The CPU seconds of the cheapest of `runs` calls; a slow one is noise, never signal."""
    best = float("inf")
    for _ in range(runs):
        started = clock()
        call()
        best = min(best, clock() - started)
    return best


def assert_linear(case, rule, make, small: int) -> None:
    """Fail `case` when `rule` costs much more than `GROWTH` times as much on `make(GROWTH *
    small)` as on `make(small)`. The inputs are built outside the clock."""
    short, long = (best_cpu(lambda: rule(text)) for text in (make(small), make(GROWTH * small)))
    case.assertLess(long, max(CEILING * short, FLOOR),
                    f"{long:.3f} s of CPU for {GROWTH} times the text that took {short:.3f} s")
