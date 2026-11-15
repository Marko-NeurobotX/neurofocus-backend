"""
Server port of src/lib/exercises/task-switching.ts, task version 1: parity /
magnitude switching with predictable AABB runs (Rogers & Monsell 1995) or random
cued switches with a set cue–stimulus interval (Meiran 1996).

`condition` (first / repeat / switch) follows from the previous trial's task,
across block boundaries too. On the adaptive level `level` is the cue–stimulus
interval in ms (not a step index).
"""

from .common import accuracy, check_choice_response, js_round, median_rt, step_rule

RESPONSES = ["left", "right"]
TASKS = ["parity", "magnitude"]
DIGITS = [1, 2, 3, 4, 6, 7, 8, 9]
CSI_STEPS = [800, 600, 400, 200, 100]
BLOCK = 16
WINDOW_MS = 3000
LEVEL_PARAMS = {
    "beginner": {"sequence": "runs", "csiMs": 800, "trials": 32, "adaptive": False},
    "intermediate": {"sequence": "random", "csiMs": 400, "trials": 48, "adaptive": False},
    "advanced": {"sequence": "random", "csiMs": 100, "trials": 64, "adaptive": False},
    "adaptive": {"sequence": "random", "csiMs": 800, "trials": 64, "adaptive": True},
}


def correct_key(task: str, digit: int) -> str:
    if task == "parity":
        return "left" if digit % 2 == 1 else "right"
    return "left" if digit < 5 else "right"


def is_congruent(r: dict) -> bool:
    """Structured flag when present; results migrated from schema v2 only have it in the label."""
    c = (r.get("stimulusData") or {}).get("congruent")
    return c if isinstance(c, bool) else ";congruent" in r["stimulus"]


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]
    if options:
        p.append("difficulty.options: Task Switching has no options")
    return p


def adaptive_csi_step(history: list[dict]) -> int:
    """Cue–stimulus interval step for the next block: ≥ 90 % correct → shorter; < 75 % → longer."""
    step = 0
    for b in range(len(history) // BLOCK):
        step = min(len(CSI_STEPS) - 1, max(0, step + step_rule(accuracy(history[b * BLOCK : (b + 1) * BLOCK]), 0.9, 0.75)))
    return step


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if len(trials) != params.get("trials"):
        return [f"trials: expected {params.get('trials')} trials for this level, got {len(trials)}"]
    adaptive = params.get("adaptive")
    prev_task = None
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        data = t.get("stimulusData") or {}
        task, digit = data.get("task"), data.get("digit")
        if task not in TASKS:
            p.append(f"{at}.stimulusData.task: must be 'parity' or 'magnitude'")
            prev_task = None
            continue
        if digit not in DIGITS or isinstance(digit, bool):
            p.append(f"{at}.stimulusData.digit: must be one of {DIGITS}")
            prev_task = task
            continue
        want_cond = "first" if i == 0 else ("repeat" if task == prev_task else "switch")
        if prev_task is not None or i == 0:
            if t["condition"] != want_cond:
                p.append(f"{at}.condition: after {prev_task or 'nothing'} → {task} is {want_cond!r}, not {t['condition']!r}")
        prev_task = task
        if params.get("sequence") == "runs":
            want_task = "parity" if (i // 2) % 2 == 0 else "magnitude"
            if task != want_task:
                p.append(f"{at}.stimulusData.task: the AABB run order puts {want_task!r} here")
        if t["expected"] != correct_key(task, digit):
            p.append(f"{at}.expected: {task} of {digit} is {correct_key(task, digit)!r}")
        congruent = correct_key("parity", digit) == correct_key("magnitude", digit)
        if is_congruent(t) != congruent:
            p.append(f"{at}.stimulusData.congruent: {digit} is {'congruent' if congruent else 'incongruent'}")
        if adaptive:
            want_block = i // BLOCK
            if t["block"] != want_block:
                p.append(f"{at}.block: expected {want_block}")
            want_csi = CSI_STEPS[adaptive_csi_step(trials[: want_block * BLOCK])]
            if t.get("level") != want_csi:
                p.append(f"{at}.level: the adaptive rule gives a {want_csi} ms cue interval, not {t.get('level')}")
            if data.get("csiMs") != want_csi:
                p.append(f"{at}.stimulusData.csiMs: expected {want_csi}")
        else:
            if t["block"] != 0:
                p.append(f"{at}.block: expected 0")
            if t.get("level") is not None:
                p.append(f"{at}.level: only adaptive sessions carry a level")
            if data.get("csiMs") != params.get("csiMs"):
                p.append(f"{at}.stimulusData.csiMs: expected {params.get('csiMs')}")
        p += check_choice_response(t, at, RESPONSES, WINDOW_MS)
    return p


def score(records: list[dict]) -> dict:
    # Block-first trials and trials right after an error are excluded from RT costs (Monsell 2003).
    clean = [r for i, r in enumerate(records) if r["condition"] != "first" and (i == 0 or records[i - 1]["correct"])]
    rt_repeat = median_rt(clean, lambda r: r["condition"] == "repeat")
    rt_switch = median_rt(clean, lambda r: r["condition"] == "switch")
    acc_repeat = accuracy(records, lambda r: r["condition"] == "repeat")
    acc_switch = accuracy(records, lambda r: r["condition"] == "switch")
    return {
        "primaryMetric": "switchCost",
        "accuracy": accuracy(records),
        "medianRtMs": median_rt(records),
        "metrics": {
            "accuracy": accuracy(records),
            "rtRepeat": rt_repeat,
            "rtSwitch": rt_switch,
            "switchCost": rt_switch - rt_repeat if rt_repeat and rt_switch else 0,
            "errorSwitchCost": js_round((acc_repeat - acc_switch) * 1000) / 10,
            "congruencyEffect": median_rt(clean, lambda r: not is_congruent(r)) - median_rt(clean, is_congruent),
        },
    }
