"""
Server port of src/lib/exercises/flanker.ts, task version 1 (arrow flanker,
after Eriksen & Eriksen 1974). Spacing between target and flankers is the
difficulty parameter; the adaptive level moves it block by block.

Note: Flanker `interference` is incongruent − congruent. (Stroop's uses neutral.)
"""

from .common import accuracy, check_choice_response, median_rt, step_rule

RESPONSES = ["left", "right"]
CONDITIONS = {"congruent", "incongruent", "neutral"}
SPACING_STEPS = [1, 0.7, 0.45, 0.25, 0.1]
BLOCK = 15
WINDOW_MS = 2000
LEVEL_PARAMS = {
    "beginner": {"items": 5, "spacingEm": 1, "trials": 30, "adaptive": False},
    "intermediate": {"items": 5, "spacingEm": 0.35, "trials": 45, "adaptive": False},
    "advanced": {"items": 7, "spacingEm": 0.1, "trials": 60, "adaptive": False},
    "adaptive": {"items": 5, "spacingEm": 1, "trials": 60, "adaptive": True},
}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]
    if options:
        p.append("difficulty.options: Flanker has no options")
    return p


def adaptive_step(history: list[dict]) -> int:
    """Spacing step for the next block: ≥ 90 % correct → closer; < 75 % → wider (adaptiveSpacingStep)."""
    step = 0
    for b in range(len(history) // BLOCK):
        acc = accuracy(history[b * BLOCK : (b + 1) * BLOCK])
        step = min(len(SPACING_STEPS) - 1, max(0, step + step_rule(acc, 0.9, 0.75)))
    return step


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if len(trials) != params.get("trials"):
        p.append(f"trials: expected {params.get('trials')} trials for this level, got {len(trials)}")
    adaptive = params.get("adaptive")
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["condition"] not in CONDITIONS:
            p.append(f"{at}.condition: invalid {t['condition']!r}")
            continue
        data = t.get("stimulusData") or {}
        if data.get("condition") != t["condition"]:
            p.append(f"{at}.stimulusData.condition: must equal the trial condition")
        target = data.get("target")
        if target not in RESPONSES:
            p.append(f"{at}.stimulusData.target: must be 'left' or 'right'")
        if t["expected"] != target:
            p.append(f"{at}.expected: must equal the target direction")
        if data.get("items") != params.get("items"):
            p.append(f"{at}.stimulusData.items: expected {params.get('items')}")
        if adaptive:
            want_block = i // BLOCK
            if t["block"] != want_block:
                p.append(f"{at}.block: expected {want_block}")
            level = t.get("level")
            want = adaptive_step(trials[: want_block * BLOCK])
            if level != want:
                p.append(f"{at}.level: the adaptive rule gives spacing step {want}, not {level}")
            elif data.get("spacingEm") != SPACING_STEPS[level]:
                p.append(f"{at}.stimulusData.spacingEm: step {level} is {SPACING_STEPS[level]}")
        else:
            if t.get("level") is not None:
                p.append(f"{at}.level: only adaptive sessions carry a level")
            if t["block"] != 0:
                p.append(f"{at}.block: expected 0")
            if data.get("spacingEm") != params.get("spacingEm"):
                p.append(f"{at}.stimulusData.spacingEm: expected {params.get('spacingEm')}")
        p += check_choice_response(t, at, RESPONSES, WINDOW_MS)
    return p


def score(records: list[dict]) -> dict:
    def rt(c):
        return median_rt(records, lambda r: r["condition"] == c)

    congruent, incongruent = rt("congruent"), rt("incongruent")
    metrics = {
        "accuracy": accuracy(records),
        "rtCongruent": congruent,
        "rtNeutral": rt("neutral"),
        "rtIncongruent": incongruent,
        "interference": incongruent - congruent if congruent and incongruent else 0,
        "accCongruent": accuracy(records, lambda r: r["condition"] == "congruent"),
        "accIncongruent": accuracy(records, lambda r: r["condition"] == "incongruent"),
    }
    if any(r.get("level") is not None for r in records):
        metrics["finalStep"] = max(r.get("level") or 0 for r in records) + 1
    return {"primaryMetric": "interference", "accuracy": accuracy(records), "medianRtMs": median_rt(records), "metrics": metrics}
