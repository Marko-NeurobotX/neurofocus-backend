"""
Server port of src/lib/exercises/symbol-matching.ts, task version 1:
same/different comparison of two glyph strings in a fixed 60-second window
(processing speed; Salthouse 1996).

A "different" pair differs in exactly one way: one glyph's shape, one glyph's
tone, or two unequal glyphs swapped (order). The adaptive level changes the
string length (1–4) after every 10 trials. There is no response window, so
every recorded trial has a response; a trial still on screen when the time
runs out is not recorded. Results migrated from schema 2 have the strings
only in the label ("circle.0+star.2 | circle.0+star.1") and the kind of
difference only in the condition; both are read from there.
"""

from .common import accuracy, check_choice_response, count, js_round, median_rt, step_rule

SHAPES = ["circle", "square", "triangle", "diamond", "star", "hexagon", "cross", "ring"]
TONES = 4
MAX_TRIALS = 200
BLOCK = 10
ITI_MS = 150
READY_MS = 900
RESPONSES = ["same", "different"]
DIFFS = ("shape", "tone", "order")
LEVEL_PARAMS = {
    "beginner": {"length": 1, "diffs": "shape", "adaptive": False, "seconds": 60},
    "intermediate": {"length": 2, "diffs": "shape,tone", "adaptive": False, "seconds": 60},
    "advanced": {"length": 3, "diffs": "shape,tone,order", "adaptive": False, "seconds": 60},
    "adaptive": {"length": 1, "diffs": "shape,tone,order", "adaptive": True, "seconds": 60},
}
OPTIONS = {"shapeOnly": (True, False), "tones": ("color", "pattern")}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = []
    for k, v in options.items():
        if k not in OPTIONS:
            p.append(f"difficulty.options.{k}: not an option of Symbol Matching")
        elif v not in OPTIONS[k] or (k == "shapeOnly" and not isinstance(v, bool)):
            p.append(f"difficulty.options.{k}: must be one of {list(OPTIONS[k])}")
    if variant is not None:
        p.append("variant: Symbol Matching has no variants")
    want = {**LEVEL_PARAMS[level], "shapeOnly": bool(options.get("shapeOnly"))}
    return p + [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in want.items() if params.get(k) != v]


def diffs_for(diffs: str, shape_only: bool, length: int) -> list[str]:
    """symbol-matching.ts diffsFor(): the kinds of difference possible at this length."""
    out = [d for d in diffs.split(",") if not (shape_only and d == "tone") and not (d == "order" and length < 2)]
    return out or ["shape"]


def adaptive_length(history: list[dict], start: int) -> int:
    """Every 10 trials: ≥ 90 % correct → +1 glyph; < 80 % → −1 (1–4)."""
    length = start
    for b in range(len(history) // BLOCK):
        length = min(4, max(1, length + step_rule(accuracy(history[b * BLOCK : (b + 1) * BLOCK]), 0.9, 0.8)))
    return length


def _glyphs(v, length: int) -> list[tuple[str, int]] | None:
    if not isinstance(v, list) or len(v) != length:
        return None
    out = []
    for g in v:
        if not isinstance(g, dict) or g.get("shape") not in SHAPES:
            return None
        tone = g.get("tone")
        if not isinstance(tone, int) or isinstance(tone, bool) or not 0 <= tone < TONES:
            return None
        out.append((g["shape"], tone))
    return out


def _diff_problem(left: list, right: list, diff: str) -> str | None:
    """None if `right` is `left` changed exactly as `diff` says."""
    changed = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
    if diff == "none":
        return None if not changed else "a 'same' pair must be identical"
    if diff == "order":
        if len(changed) == 2:
            i, j = changed
            if left[i] == right[j] and left[j] == right[i]:
                return None
        return "an order difference swaps two unequal glyphs and changes nothing else"
    if len(changed) != 1:
        return f"a {diff} difference changes exactly one glyph"
    (a_shape, a_tone), (b_shape, b_tone) = left[changed[0]], right[changed[0]]
    if diff == "shape" and a_shape != b_shape and a_tone == b_tone:
        return None
    if diff == "tone" and a_tone != b_tone and a_shape == b_shape:
        return None
    return f"a {diff} difference changes only the {diff}"


def stimulus_parts(t: dict) -> tuple:
    """(left, right, diff, length) from stimulusData, or for results migrated from schema 2 from the label and condition."""
    data = t.get("stimulusData") or {}
    if "left" in data:
        return data.get("left"), data.get("right"), data.get("diff"), data.get("length")
    sides = t["stimulus"].split(" | ")
    if len(sides) != 2:
        return None, None, None, None

    def glyphs(side: str) -> list[dict] | None:
        out = []
        for g in side.split("+"):
            shape, _, tone = g.partition(".")
            if not tone.isdigit():
                return None
            out.append({"shape": shape, "tone": int(tone)})
        return out

    left, right = glyphs(sides[0]), glyphs(sides[1])
    diff = "none" if t["condition"] == "same" else t["condition"].removeprefix("diff-")
    return left, right, diff, len(left) if left else None


def _label(glyphs: list) -> str:
    return "+".join(f"{shape}.{tone}" for shape, tone in glyphs)


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if not 1 <= len(trials) <= MAX_TRIALS:
        return [f"trials: expected 1–{MAX_TRIALS} trials, got {len(trials)}"]
    seconds_ms = params["seconds"] * 1000
    elapsed = READY_MS
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        length = adaptive_length(trials[:i], params["length"]) if params["adaptive"] else params["length"]
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["block"] != i // BLOCK:
            p.append(f"{at}.block: expected {i // BLOCK}")
        if t.get("level") != length:
            p.append(f"{at}.level: the string length here is {length}")
        raw_left, raw_right, diff, data_length = stimulus_parts(t)
        left, right = _glyphs(raw_left, length), _glyphs(raw_right, length)
        if left is None or right is None or data_length != length:
            p.append(f"{at}.stimulusData: left and right must be {length} glyphs (shape, tone 0–{TONES - 1})")
            continue
        if diff not in ("none", *DIFFS):
            p.append(f"{at}.stimulusData.diff: must be none, shape, tone or order")
            continue
        if diff != "none":
            allowed = [d for d in diffs_for(params["diffs"], params["shapeOnly"], length) if d != "order" or len(set(left)) > 1]
            if diff not in allowed:
                p.append(f"{at}.stimulusData.diff: {diff!r} is not used at this level (allowed: {allowed})")
        problem = _diff_problem(left, right, diff)
        if problem:
            p.append(f"{at}.stimulusData: {problem}")
        if t["condition"] != ("same" if diff == "none" else f"diff-{diff}"):
            p.append(f"{at}.condition: must match stimulusData.diff")
        if t["expected"] != ("same" if diff == "none" else "different"):
            p.append(f"{at}.expected: must be {'same' if diff == 'none' else 'different'!r}")
        if t["stimulus"] != f"{_label(left)} | {_label(right)}":
            p.append(f"{at}.stimulus: must describe both strings")
        if t["response"] is None:
            p.append(f"{at}.response: there is no response window, so every recorded trial has a response")
        p += check_choice_response(t, at, RESPONSES, None)
        # Active time is at least the 900 ms start, every response time and every 150 ms interval.
        # A trial whose response would end after the limit is never recorded. (+ i + 1: stored RTs are rounded.)
        elapsed += t.get("rtMs") or 0
        if elapsed > seconds_ms + i + 1:
            return p + [f"{at}: answered after the {params['seconds']} s limit, judging by the response times"]
        elapsed += ITI_MS
    return p


def score(records: list[dict], params: dict) -> dict:
    correct = count(records, lambda r: r["correct"])
    metrics = {
        "accuracy": accuracy(records),
        "correct": correct,
        "correctPerMinute": js_round(correct / params["seconds"] * 60 * 10) / 10,
        "errors": len(records) - correct,
        "errorsShape": count(records, lambda r: r["condition"] == "diff-shape" and not r["correct"]),
        "errorsTone": count(records, lambda r: r["condition"] == "diff-tone" and not r["correct"]),
        "errorsOrder": count(records, lambda r: r["condition"] == "diff-order" and not r["correct"]),
        "falseDifferent": count(records, lambda r: r["condition"] == "same" and not r["correct"]),
        "medianRt": median_rt(records),
        "maxLength": max([0] + [r.get("level") or 0 for r in records]),
    }
    return {"primaryMetric": "correctPerMinute", "accuracy": metrics["accuracy"], "medianRtMs": median_rt(records), "metrics": metrics}
