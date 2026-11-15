"""
Server port of src/lib/exercises/pattern-recognition.ts, task version 1:
exploratory 3 × 3 matrix puzzles in the rule family described by Carpenter,
Just & Shell (1990). Not Raven's matrices and not an intelligence measure.

Each item varies 1–3 attributes (shape, count, tone) by a column, row or
distribution rule; the answer is one of 4 or 6 options. Items have a 60 s
window, so a timeout is possible. On the adaptive level the number of rules
follows the previous answers: two correct in a row → +1, an error → −1 (1–3).
The matrix cells themselves are not stored, so the server checks the item
structure and scoring, not the drawing. Results migrated from schema 2 keep
item and rules in the label and the answer only as `expected`.
"""

from .common import accuracy, check_choice_response, median, valid_rts

ATTRS = ("shape", "count", "tone")
RULES = ("column", "row", "distribution")
WINDOW_MS = 60_000
LEVEL_PARAMS = {
    "beginner": {"rules": 1, "options": 4, "items": 8, "adaptive": False},
    "intermediate": {"rules": 2, "options": 6, "items": 10, "adaptive": False},
    "advanced": {"rules": 3, "options": 6, "items": 12, "adaptive": False},
    "adaptive": {"rules": 1, "options": 6, "items": 12, "adaptive": True},
}
TONES = ("color", "pattern")


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = []
    for k, v in options.items():
        if k != "tones":
            p.append(f"difficulty.options.{k}: not an option of Pattern Recognition")
        elif v not in TONES:
            p.append(f"difficulty.options.tones: must be one of {list(TONES)}")
    if variant is not None:
        p.append("variant: Pattern Recognition has no variants")
    return p + [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]


def adaptive_rules(history: list[dict]) -> int:
    """Rules for the next item: two correct in a row → +1; an error → −1 (1–3)."""
    k = 1
    streak = 0
    for r in history:
        if r["correct"]:
            streak += 1
            if streak >= 2:
                k = min(3, k + 1)
                streak = 0
        else:
            k = max(1, k - 1)
            streak = 0
    return k


def item_data(t: dict) -> dict:
    """stimulusData, completed for results migrated from schema 2: their label gives
    item and rules ("shape:row,count:column"), and the expected answer gives answerIndex."""
    data = dict(t.get("stimulusData") or {})
    if isinstance(data.get("rules"), str):
        data["rules"] = [dict(zip(("attr", "rule"), r.split(":", 1))) for r in data["rules"].split(",") if r]
    if "answerIndex" not in data and isinstance(t.get("expected"), str) and t["expected"].isdigit():
        data["answerIndex"] = int(t["expected"])
    return data


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    n, n_options = params["items"], params["options"]
    if len(trials) != n:
        return [f"trials: expected {n} items for this level, got {len(trials)}"]
    responses = [str(k) for k in range(n_options)]
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        k = adaptive_rules(trials[:i]) if params["adaptive"] else params["rules"]
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["block"] != 0:
            p.append(f"{at}.block: expected 0")
        if t.get("level") != k or t["condition"] != f"rules-{k}":
            p.append(f"{at}.level: this item has {k} rule(s)" + (" by the adaptive rule" if params["adaptive"] else ""))
        data = item_data(t)
        rules = data.get("rules")
        if (
            not isinstance(rules, list)
            or len(rules) != k
            or not all(isinstance(r, dict) and r.get("attr") in ATTRS and r.get("rule") in RULES for r in rules)
            or len({r["attr"] for r in rules}) != k
        ):
            p.append(f"{at}.stimulusData.rules: expected {k} rule(s) on different attributes (shape, count, tone; column, row, distribution)")
            continue
        answer = data.get("answerIndex")
        if data.get("item") != i or data.get("options", n_options) != n_options:
            p.append(f"{at}.stimulusData: item must be {i} and options {n_options}")
        if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < n_options:
            p.append(f"{at}.stimulusData.answerIndex: must be 0–{n_options - 1}")
            continue
        if t["expected"] != str(answer):
            p.append(f"{at}.expected: must be the answer index {answer}")
        label = f"item={i};rules=" + ",".join(f"{r['attr']}:{r['rule']}" for r in rules)
        if t["stimulus"] != label:
            p.append(f"{at}.stimulus: must name the item and its rules")
        p += check_choice_response(t, at, responses, WINDOW_MS)
    return p


def score(records: list[dict]) -> dict:
    def by_rules(k: int) -> float:
        return accuracy(records, lambda r: r.get("level") == k)

    solve = median(valid_rts(records))
    metrics = {
        "accuracy": accuracy(records),
        "itemsCorrect": sum(1 for r in records if r["correct"]),
        "medianSolveMs": solve,
        "timeouts": sum(1 for r in records if r["response"] is None),
    }
    for k in (1, 2, 3):
        if any(r.get("level") == k for r in records):
            metrics[f"acc{k}"] = by_rules(k)
    return {"primaryMetric": "accuracy", "accuracy": metrics["accuracy"], "medianRtMs": solve, "metrics": metrics}
