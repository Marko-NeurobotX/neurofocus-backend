"""
Server port of src/lib/exercises/recall.ts, task version 1: span tasks.
Memory Grid (Corsi-style; forward, reverse or pattern) and Sequence Recall.

Fixed levels follow Kessels et al. (2000): two trials per length, continue
while at least one of the pair is correct. The adaptive level is a 1-up /
1-down staircase of 14 trials whose threshold is the mean length of the last 8.

A trial records the presented items, the expected answer (reversed for the
reverse variant, any order for the pattern variant) and the user's taps in
order. The UI submits exactly `length` taps, and never the same cell twice
in the pattern variant. Results migrated from schema 2 store only the items.
"""

from .common import js_round, mean, trial_accuracy

SPEED = {"slow": 1.25, "standard": 1, "fast": 0.75}
STAIRCASE_TRIALS = 14
MEMORY_GRID_VARIANTS = ("forward", "reverse", "pattern")
TONES = ("color", "pattern")


def _grid(grid: int, start: int, item_ms: int, gap_ms: int, procedure: str, variant: str, speed: float) -> dict:
    return {
        "order": "reverse" if variant == "reverse" else "any" if variant == "pattern" else "forward",
        "presentation": "simultaneous" if variant == "pattern" else "sequential",
        "allowRepeats": False,
        "staircaseTrials": STAIRCASE_TRIALS,
        "pool": grid * grid,
        "gridSize": grid,
        "startLength": start,
        "maxLength": min(grid * grid - 1, 10),
        "itemMs": js_round(item_ms * speed),
        "gapMs": js_round(gap_ms * speed),
        "procedure": procedure,
    }


def memory_grid_params(level: str, variant: str | None, options: dict) -> dict:
    v = variant or "forward"
    speed = SPEED.get(options.get("speed") or "standard", 1)
    if level == "beginner":
        return _grid(3, 2, 1000, 250, "kessels", v, speed)
    if level == "advanced":
        return _grid(5, 4, 600, 200, "kessels", v, speed)
    if level == "adaptive":
        return _grid(4, 3, 800, 200, "staircase", v, speed)
    return _grid(4, 3, 800, 200, "kessels", v, speed)


def _sequence(pool: int, start: int, item_ms: int, gap_ms: int, procedure: str) -> dict:
    return {
        "pool": pool,
        "gridSize": 0,
        "startLength": start,
        "maxLength": 10,
        "itemMs": item_ms,
        "gapMs": gap_ms,
        "order": "forward",
        "presentation": "sequential",
        "procedure": procedure,
        "staircaseTrials": STAIRCASE_TRIALS,
        "allowRepeats": True,
    }


def sequence_recall_params(level: str, variant: str | None = None, options: dict | None = None) -> dict:
    if level == "beginner":
        return _sequence(4, 3, 900, 250, "kessels")
    if level == "advanced":
        return _sequence(9, 5, 600, 200, "kessels")
    if level == "adaptive":
        return _sequence(6, 4, 750, 250, "staircase")
    return _sequence(6, 4, 750, 250, "kessels")


LEVELS = ("beginner", "intermediate", "advanced", "adaptive")


def _check_options(options: dict, allowed: dict[str, tuple]) -> list[str]:
    p = []
    for k, v in options.items():
        if k not in allowed:
            p.append(f"difficulty.options.{k}: not an option of this exercise")
        elif v not in allowed[k]:
            p.append(f"difficulty.options.{k}: must be one of {list(allowed[k])}")
    return p


def check_memory_grid_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVELS:
        return [f"difficulty.level: unknown level {level!r}"]
    if variant is not None and variant not in MEMORY_GRID_VARIANTS:
        return [f"variant: must be one of {list(MEMORY_GRID_VARIANTS)}"]
    p = _check_options(options, {"speed": tuple(SPEED)})
    if p:
        return p
    want = memory_grid_params(level, variant, options)
    return [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in want.items() if params.get(k) != v]


def check_sequence_recall_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVELS:
        return [f"difficulty.level: unknown level {level!r}"]
    if variant is not None:
        return ["variant: Sequence Recall has no variants"]
    p = _check_options(options, {"tones": TONES})
    if p:
        return p
    want = sequence_recall_params(level)
    return [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in want.items() if params.get(k) != v]


def next_length(history: list[dict], p: dict) -> int | None:
    """Length of the next trial, or None when the session is over (recall.ts nextLength)."""
    if p["procedure"] == "staircase":
        if len(history) >= p["staircaseTrials"]:
            return None
        if not history:
            return p["startLength"]
        last = history[-1]
        level = last.get("level")
        length = (p["startLength"] if level is None else level) + (1 if last["correct"] else -1)
        return min(p["maxLength"], max(2, length))
    length = p["startLength"] + len(history) // 2
    if len(history) >= 2 and len(history) % 2 == 0:
        if not any(r["correct"] for r in history[-2:]):
            return None
    return None if length > p["maxLength"] else length


def expected_response(items: list[int], order: str) -> list[int]:
    return list(reversed(items)) if order == "reverse" else list(items)


def _ints(s) -> list[int] | None:
    """'3-0-7' → [3, 0, 7]; None if it is not a dash-separated list of non-negative integers."""
    if not isinstance(s, str) or not s:
        return None
    parts = s.split("-")
    return [int(x) for x in parts] if all(x.isdigit() for x in parts) else None


def _is_correct(expected: list[int], response: list[int], order: str) -> bool:
    if len(response) != len(expected):
        return False
    if order == "any":
        return all(x in response for x in expected)
    return all(response[i] == x for i, x in enumerate(expected))


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    if not trials:
        return ["trials: at least one trial is required"]
    pool, order = params["pool"], params["order"]
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        want_len = next_length(trials[:i], params)
        if want_len is None:
            return p + [f"{at}: the session ended before this trial ({params['procedure']} procedure)"]
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["block"] != 0:
            p.append(f"{at}.block: expected 0")
        if t["responseMode"] != "recall":
            p.append(f"{at}.responseMode: must be 'recall'")
        if not t["scored"]:
            p.append(f"{at}.scored: every recall trial is scored")
        if t.get("level") != want_len or t["condition"] != f"length-{want_len}":
            p.append(f"{at}.level: the {params['procedure']} procedure gives length {want_len}")
        data = t.get("stimulusData") or {}
        items = data.get("items")
        if not isinstance(items, list) or len(items) != want_len or not all(isinstance(x, int) and not isinstance(x, bool) for x in items):
            p.append(f"{at}.stimulusData.items: expected {want_len} integers")
            continue
        # Results migrated from schema 2 carry only the items (parsed from the label).
        described = {"order": order, "presentation": params["presentation"], "length": want_len}
        if any(k in data and data[k] != v for k, v in described.items()):
            p.append(f"{at}.stimulusData: order, presentation and length must match the level")
        if any(not 0 <= x < pool for x in items):
            p.append(f"{at}.stimulusData.items: must be 0–{pool - 1}")
        if any(a == b for a, b in zip(items, items[1:])):
            p.append(f"{at}.stimulusData.items: the same item never appears twice in a row")
        if (not params["allowRepeats"] or want_len <= pool) and len(set(items)) != len(items):
            p.append(f"{at}.stimulusData.items: items must be distinct at this length")
        if t["stimulus"] != "-".join(map(str, items)):
            p.append(f"{at}.stimulus: must list the presented items")
        expected = expected_response(items, order)
        if t["expected"] != "-".join(map(str, expected)):
            p.append(f"{at}.expected: must be the items in {order} order")
        response = _ints(t["response"])
        if response is None or len(response) != want_len or any(not 0 <= x < pool for x in response):
            p.append(f"{at}.response: expected {want_len} taps of items 0–{pool - 1}")
            continue
        if order == "any" and len(set(response)) != len(response):
            p.append(f"{at}.response: a cell can be chosen only once in the pattern variant")
        correct = _is_correct(expected, response, order)
        if t["correct"] != correct or t["outcome"] != ("correct" if correct else "incorrect"):
            p.append(f"{at}.correct: inconsistent with response and expected")
        rt = t.get("rtMs")
        if not isinstance(rt, int) or isinstance(rt, bool) or rt < 0:
            p.append(f"{at}.rtMs: the recall time is required")
        if t.get("anticipation"):
            p.append(f"{at}.anticipation: recall trials are never anticipations")
    if not p and next_length(trials, params) is not None:
        p.append(f"trials: the {params['procedure']} procedure continues after trial {len(trials) - 1}; the session is incomplete")
    return p


def _parse(s) -> list[int]:
    return [int(x) for x in s.split("-")] if s else []


def score(records: list[dict], params: dict) -> dict:
    """recall.ts scoreRecall()."""
    order, staircase = params["order"], params["procedure"] == "staircase"
    correct_trials = [r for r in records if r["correct"]]
    span = max(r.get("level") or 0 for r in correct_trials) if correct_trials else 0
    items_right = items_total = order_errors = item_errors = 0
    pos_right: dict[int, int] = {}
    pos_total: dict[int, int] = {}
    for r in records:
        exp, res = _parse(r["expected"]), _parse(r["response"])
        for i, x in enumerate(exp):
            items_total += 1
            pos_total[i] = pos_total.get(i, 0) + 1
            ok = x in res if order == "any" else (i < len(res) and res[i] == x)
            if ok:
                items_right += 1
                pos_right[i] = pos_right.get(i, 0) + 1
            elif order != "any":
                if x in res:
                    order_errors += 1
                else:
                    item_errors += 1
    metrics = {
        "span": span,
        "totalScore": span * len(correct_trials),
        "correctTrials": len(correct_trials),
        "trials": len(records),
        "itemAccuracy": items_right / items_total if items_total else 0,
    }
    if order != "any":
        metrics |= {"orderErrors": order_errors, "itemErrors": item_errors}
    if staircase:
        metrics["threshold"] = js_round(mean([r.get("level") or 0 for r in records[-8:]]) * 10) / 10
    for i in sorted(pos_total):
        if pos_total[i] >= 2:
            metrics[f"pos{i + 1}"] = pos_right.get(i, 0) / pos_total[i]
    return {
        "primaryMetric": "threshold" if staircase else "span",
        "accuracy": trial_accuracy(records),
        "medianRtMs": None,
        "metrics": metrics,
    }
