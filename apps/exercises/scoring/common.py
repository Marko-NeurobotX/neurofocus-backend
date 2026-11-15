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


def anticipation_consistent(t: Trial) -> bool:
    """
    recordTrial() flags an anticipation from the *raw* RT (< 150 ms) and stores the RT
    rounded. A raw 149.6 ms is stored as 150 with the flag set, so at exactly 150 either is valid.
    """
    rt = t.get("rtMs")
    flagged = bool(t.get("anticipation"))
    if rt is None:
        return not flagged
    if rt == ANTICIPATION_MS:
        return True
    return flagged == (rt < ANTICIPATION_MS)


def step_rule(acc: float, up: float, down: float) -> int:
    """Block-wise step rule shared by every adaptive level (metrics.ts stepRule)."""
    if acc >= up:
        return 1
    if acc < down:
        return -1
    return 0


def check_choice_response(t: Trial, at: str, responses: list[str], deadline_ms: int | None) -> list[str]:
    """
    Internal consistency of one 'choice' trial as engine.ts recordTrial() produces it:
    response vocabulary, correct, outcome, rtMs/response pairing, deadline and anticipation flag.
    """
    p: list[str] = []
    resp = t["response"]
    if resp is not None and resp not in responses:
        p.append(f"{at}.response: must be one of {responses} or null")
    if t["correct"] != (resp == t["expected"]):
        p.append(f"{at}.correct: inconsistent with response and expected")
    want = "timeout" if resp is None else ("correct" if resp == t["expected"] else "incorrect")
    if t["outcome"] != want:
        p.append(f"{at}.outcome: expected {want!r}")
    rt = t.get("rtMs")
    if (resp is None) != (rt is None):
        p.append(f"{at}.rtMs: must be null exactly when there is no response")
    if rt is not None and deadline_ms and rt > deadline_ms + 250:
        p.append(f"{at}.rtMs: exceeds the response deadline")
    if not anticipation_consistent(t):
        p.append(f"{at}.anticipation: must be set exactly when the response came faster than {ANTICIPATION_MS} ms")
    if t["responseMode"] != "choice":
        p.append(f"{at}.responseMode: must be 'choice'")
    if not t["scored"]:
        p.append(f"{at}.scored: every trial of this task is scored")
    return p


def js_sum(xs) -> float:
    """Left-to-right float addition like Array.reduce. (Python's sum() compensates since 3.12 and can differ in the last bit.)"""
    total = 0
    for x in xs:
        total = total + x
    return total


def mean(xs: list[float]) -> float:
    return js_sum(xs) / len(xs) if xs else 0


def sd(xs: list[float]) -> float:
    """Sample standard deviation, exactly as metrics.ts sd()."""
    if len(xs) < 2:
        return 0
    m = mean(xs)
    return math.sqrt(js_sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def detection_outcome(expected, response) -> str:
    """engine.ts outcomeFor() for responseMode 'detection'."""
    if expected is None:
        return "false-alarm" if response is not None else "correct-rejection"
    if response is None:
        return "miss"
    return "hit" if response == expected else "incorrect"


def check_detection_response(t: Trial, at: str, responses: list[str], deadline_ms: int | None) -> list[str]:
    """Internal consistency of one 'detection' (respond / withhold) trial as recordTrial() produces it."""
    p: list[str] = []
    resp = t["response"]
    if resp is not None and resp not in responses:
        p.append(f"{at}.response: must be one of {responses} or null")
    want_correct = (resp is None) if t["expected"] is None else (resp == t["expected"])
    if t["correct"] != want_correct:
        p.append(f"{at}.correct: inconsistent with response and expected")
    want = detection_outcome(t["expected"], resp)
    if t["outcome"] != want:
        p.append(f"{at}.outcome: expected {want!r}")
    rt = t.get("rtMs")
    if (resp is None) != (rt is None):
        p.append(f"{at}.rtMs: must be null exactly when there is no response")
    if rt is not None and deadline_ms and rt > deadline_ms + 250:
        p.append(f"{at}.rtMs: exceeds the response window")
    if not anticipation_consistent(t):
        p.append(f"{at}.anticipation: must be set exactly when the response came faster than {ANTICIPATION_MS} ms")
    if t["responseMode"] != "detection":
        p.append(f"{at}.responseMode: must be 'detection'")
    return p


def slope(xs: list[float], ys: list[float]) -> float:
    """Ordinary least-squares slope of y on x, rounded to 0.1 (metrics.ts slope)."""
    if len(xs) < 2:
        return 0
    mx, my = mean(xs), mean(ys)
    num = 0
    den = 0
    for x, y in zip(xs, ys):
        num = num + (x - mx) * (y - my)
        den = den + (x - mx) ** 2
    return 0 if den == 0 else js_round(num / den * 10) / 10
