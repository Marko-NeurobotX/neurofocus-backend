"""
Exact ports of src/lib/exercises/metrics.ts. Rounding follows JavaScript's
Math.round (half rounds up toward +∞), not Python's banker's rounding.
"""

import math
from collections.abc import Callable, Iterable

ANTICIPATION_MS = 150

Trial = dict  # a TrialRecord in its JSON (camelCase) form


def js_round(x: float) -> int:
    return math.floor(x + 0.5)


def median(xs: Iterable[float]) -> int:
    s = sorted(xs)
    if not s:
        return 0
    mid = len(s) // 2
    return js_round(s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2)


def valid_rts(records: list[Trial], keep: Callable[[Trial], bool] = lambda r: True) -> list[int]:
    return [
        r["rtMs"]
        for r in records
        if r["correct"] and r.get("rtMs") is not None and not r.get("anticipation") and r.get("response") is not None and keep(r)
    ]


def median_rt(records: list[Trial], keep: Callable[[Trial], bool] = lambda r: True) -> int:
    return median(valid_rts(records, keep))


def accuracy(records: list[Trial], keep: Callable[[Trial], bool] = lambda r: True) -> float:
    subset = [r for r in records if keep(r)]
    return sum(1 for r in subset if r["correct"]) / len(subset) if subset else 0


def count(records: list[Trial], keep: Callable[[Trial], bool]) -> int:
    return sum(1 for r in records if keep(r))


def trial_accuracy(records: list[Trial]) -> float:
    """Correct ÷ scored trials — the definition of ExerciseResult.accuracy (engine.ts trialAccuracy)."""
    scored = [r for r in records if r.get("scored") is not False]
    return sum(1 for r in scored if r["correct"]) / len(scored) if scored else 0
