"""
Server port of src/lib/exercises/stroop.ts, task version 1.

`check_trials` enforces what a genuine Stroop session must look like (a client
can't send self-contradictory trials); `score` recomputes the metrics exactly as
the frontend does, so the two can be compared.
"""

from .common import ANTICIPATION_MS, accuracy, count, median, median_rt

COLORS = ["red", "blue", "green", "yellow", "orange", "purple"]
CONDITIONS = {"congruent", "incongruent", "neutral"}
COLOR_STEPS = [3, 4, 6]
NEUTRAL_LABEL = "XXXX"
LEVEL_PARAMS = {
    "beginner": {"colors": 3, "trials": 24, "blocks": 1, "adaptive": False},
    "intermediate": {"colors": 4, "trials": 36, "blocks": 1, "adaptive": False},
    "advanced": {"colors": 6, "trials": 48, "blocks": 1, "adaptive": False},
    "adaptive": {"colors": 4, "trials": 48, "blocks": 4, "adaptive": True},
}


def expected_params(level: str, options: dict) -> dict:
    return {**LEVEL_PARAMS[level], "deadlineMs": 2000 if options.get("timed") else 0}


def check_params(level: str, params: dict, options: dict) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    exp = expected_params(level, options)
    return [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in exp.items() if params.get(k) != v]


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if len(trials) != params.get("trials"):
        p.append(f"trials: expected {params.get('trials')} trials for this level, got {len(trials)}")
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["responseMode"] != "choice":
            p.append(f"{at}.responseMode: Stroop trials are 'choice'")
        if t["condition"] not in CONDITIONS:
            p.append(f"{at}.condition: invalid {t['condition']!r}")
            continue
        data = t.get("stimulusData") or {}
        word, ink = data.get("word"), data.get("ink")
        if word == NEUTRAL_LABEL:  # results migrated from schema v2 parse "word=XXXX" literally
            word = None
        if ink not in COLORS:
            p.append(f"{at}.stimulusData.ink: must be one of {COLORS}")
            continue
        if word is not None and word not in COLORS:
            p.append(f"{at}.stimulusData.word: must be a colour or null")
        cond = "neutral" if word is None else "congruent" if word == ink else "incongruent"
        if t["condition"] != cond:
            p.append(f"{at}.condition: word={word} ink={ink} is {cond}, not {t['condition']}")
        if t["expected"] != ink:
            p.append(f"{at}.expected: must equal the ink colour")
        resp = t["response"]
        if resp is not None and resp not in COLORS:
            p.append(f"{at}.response: must be a colour or null")
        if t["correct"] != (resp == t["expected"]):
            p.append(f"{at}.correct: inconsistent with response and expected")
        want = "timeout" if resp is None else ("correct" if resp == t["expected"] else "incorrect")
        if t["outcome"] != want:
            p.append(f"{at}.outcome: expected {want!r}")
        rt = t.get("rtMs")
        if (resp is None) != (rt is None):
            p.append(f"{at}.rtMs: must be null exactly when there is no response")
        if rt is not None and params.get("deadlineMs") and rt > params["deadlineMs"] + 250:
            p.append(f"{at}.rtMs: exceeds the response deadline")
        if bool(t.get("anticipation")) != (rt is not None and rt < ANTICIPATION_MS):
            p.append(f"{at}.anticipation: must be set exactly when rtMs < {ANTICIPATION_MS}")
        if params.get("adaptive"):
            if t.get("level") not in COLOR_STEPS:
                p.append(f"{at}.level: adaptive trials carry the colour count")
        elif "level" in t and t["level"] is not None:
            p.append(f"{at}.level: only adaptive sessions carry a level")
        if not t["scored"]:
            p.append(f"{at}.scored: every Stroop trial is scored")
    return p


def score(records: list[dict]) -> dict:
    def rt(c):
        return median_rt(records, lambda r: r["condition"] == c)

    congruent, neutral, incongruent = rt("congruent"), rt("neutral"), rt("incongruent")
    levels = [r["level"] for r in records if r.get("level") is not None]
    metrics = {
        "accuracy": accuracy(records),
        "rtCongruent": congruent,
        "rtNeutral": neutral,
        "rtIncongruent": incongruent,
        "interference": incongruent - neutral if incongruent and neutral else 0,
        "facilitation": neutral - congruent if neutral and congruent else 0,
        "errorsIncongruent": count(records, lambda r: r["condition"] == "incongruent" and not r["correct"]),
        "timeouts": count(records, lambda r: r["response"] is None),
    }
    if levels:
        metrics["maxColors"] = max(levels)
        metrics["medianColors"] = median(levels)
    return {"primaryMetric": "interference", "accuracy": accuracy(records), "medianRtMs": median_rt(records), "metrics": metrics}
