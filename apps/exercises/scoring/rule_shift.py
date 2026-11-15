"""
Server port of src/lib/exercises/rule-shift.ts, task version 1: card sorting
with an unannounced rule change after a run of correct sorts (after Berg 1948;
own stimuli and scoring, not the commercial WCST).

Each card's colour, shape and count point to three different reference cards
(0–3), so every sort is unambiguous. After `criterion` correct sorts in a row
the rule moves on (colour → shape → count, cycling over `dims` rules). The
session ends after `maxTrials` cards or `maxCategories` completed rules.
Because the rule is a pure function of the earlier answers, the server replays
it and checks every trial's rule, previous rule and expected answer.

Known property of v1 (kept for comparability, see docs): failureToMaintainSet
counts errors after 5 or more correct sorts in a row, so at the advanced level
(criterion 5, where the run resets at 5) it is always 0.
"""

from .common import accuracy, check_choice_response, count

ORDER = ["color", "shape", "count"]
RESPONSES = ["0", "1", "2", "3"]
LEVEL_PARAMS = {
    "beginner": {"dims": 2, "criterion": 6, "announce": True, "maxTrials": 36, "maxCategories": 5},
    "intermediate": {"dims": 3, "criterion": 8, "announce": False, "maxTrials": 48, "maxCategories": 5},
    "advanced": {"dims": 3, "criterion": 5, "announce": False, "maxTrials": 60, "maxCategories": 8},
}
TONES = ("color", "pattern")


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = []
    for k, v in options.items():
        if k != "tones":
            p.append(f"difficulty.options.{k}: not an option of Rule Shift")
        elif v not in TONES:
            p.append(f"difficulty.options.tones: must be one of {list(TONES)}")
    if variant is not None:
        p.append("variant: Rule Shift has no variants")
    return p + [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]


def rule_state(history: list[dict], params: dict) -> dict:
    """rule-shift.ts ruleState(): current rule, previous rule and completed categories."""
    rules = ORDER[: params["dims"]]
    rule_idx = run = categories = 0
    for r in history:
        run = run + 1 if r["correct"] else 0
        if run >= params["criterion"]:
            categories += 1
            rule_idx += 1
            run = 0
    return {
        "rule": rules[rule_idx % len(rules)],
        "prev": rules[(rule_idx - 1) % len(rules)] if rule_idx > 0 else None,
        "categories": categories,
    }


def fields(r: dict) -> dict[str, str]:
    """Trial fields as strings: from stimulusData (schema 3), else from the label (schema 2)."""
    data = r.get("stimulusData")
    if data:
        return {k: "-" if v is None else str(v) for k, v in data.items()}
    return dict(kv.split("=", 1) for kv in r["stimulus"].split(";") if "=" in kv)


def _over(history: list[dict], params: dict) -> bool:
    return len(history) >= params["maxTrials"] or rule_state(history, params)["categories"] >= params["maxCategories"]


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if not trials:
        return ["trials: at least one trial is required"]
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if _over(trials[:i], params):
            return p + [f"{at}: the session had already ended (after {params['maxTrials']} cards or {params['maxCategories']} rules)"]
        state = rule_state(trials[:i], params)
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["block"] != state["categories"]:
            p.append(f"{at}.block: expected {state['categories']} (completed rules so far)")
        if t.get("level") is not None:
            p.append(f"{at}.level: Rule Shift trials have no level")
        f = fields(t)
        card = [f.get(k) for k in ORDER]
        if any(v not in RESPONSES for v in card) or len(set(card)) != 3:
            p.append(f"{at}.stimulusData: colour, shape and count must point to three different reference cards (0–3)")
            continue
        prev = state["prev"] or "-"
        if f.get("rule") != state["rule"] or f.get("prev") != prev:
            p.append(f"{at}.stimulusData.rule: the earlier answers give rule {state['rule']!r} (previous {prev!r})")
            continue
        if t["condition"] != ("after-shift" if state["prev"] else "first-rule"):
            p.append(f"{at}.condition: must be {'after-shift' if state['prev'] else 'first-rule'!r}")
        if t["expected"] != f[state["rule"]]:
            p.append(f"{at}.expected: sorting by {state['rule']} gives {f[state['rule']]!r}")
        label = f"color={card[0]};shape={card[1]};count={card[2]};rule={state['rule']};prev={prev}"
        if t["stimulus"] != label:
            p.append(f"{at}.stimulus: must describe the card and the rule")
        if t["response"] is None:
            p.append(f"{at}.response: there is no response window, so every recorded trial has a response")
        p += check_choice_response(t, at, RESPONSES, None)
    if not p and not _over(trials, params):
        p.append(f"trials: the session continues after trial {len(trials) - 1}; it ends after {params['maxTrials']} cards or {params['maxCategories']} rules")
    return p


def score(records: list[dict], params: dict) -> dict:
    """rule-shift.ts score()."""
    run = perseverative = failure_to_maintain = first_category_at = categories = 0
    for i, r in enumerate(records):
        f = fields(r)
        if not r["correct"]:
            if f.get("prev", "-") != "-" and r["response"] == f.get(f["prev"]):
                perseverative += 1
            if run >= 5:
                failure_to_maintain += 1
            run = 0
            continue
        run += 1
        if run >= params["criterion"]:
            categories += 1
            if not first_category_at:
                first_category_at = i + 1
            run = 0
    errors = count(records, lambda r: not r["correct"])
    metrics = {
        "accuracy": accuracy(records),
        "categories": categories,
        "perseverativeErrors": perseverative,
        "otherErrors": errors - perseverative,
        "trialsToFirstCategory": first_category_at,
        "failureToMaintainSet": failure_to_maintain,
        "trials": len(records),
    }
    return {"primaryMetric": "categories", "accuracy": metrics["accuracy"], "medianRtMs": None, "metrics": metrics}
