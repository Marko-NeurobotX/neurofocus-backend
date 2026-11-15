"""
Server port of src/lib/exercises/sustained-attention.ts, task version 1:
SART (Robertson et al. 1997) — respond to every digit except 3.

Digits come in shuffled cycles of 1–9, so each 9-trial cycle holds exactly one
no-go trial. Fixed levels only; there is no adaptive level.
"""

import math

from .common import accuracy, check_detection_response, count, js_round, mean, median, sd, valid_rts

NOGO_DIGIT = 3
DIGITS = list(range(1, 10))
FONT_SCALES = [0.6, 0.8, 1, 1.2, 1.4]
LEVEL_PARAMS = {
    "beginner": {"trials": 54, "digitMs": 400, "maskMs": 900},
    "intermediate": {"trials": 108, "digitMs": 300, "maskMs": 900},
    "advanced": {"trials": 225, "digitMs": 250, "maskMs": 900},
}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: Sustained Attention has no {level!r} level"]
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]
    if options:
        p.append("difficulty.options: Sustained Attention has no options")
    return p


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    n = params.get("trials")
    if len(trials) != n:
        return [f"trials: expected {n} trials for this level, got {len(trials)}"]
    window = params["digitMs"] + params["maskMs"]
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        data = t.get("stimulusData") or {}
        digit = data.get("digit")
        if digit not in DIGITS or isinstance(digit, bool):
            p.append(f"{at}.stimulusData.digit: must be 1–9")
            continue
        nogo = digit == NOGO_DIGIT
        if t["condition"] != ("nogo" if nogo else "go"):
            p.append(f"{at}.condition: digit {digit} is a {'no-go' if nogo else 'go'} trial")
        if t["expected"] != (None if nogo else "go"):
            p.append(f"{at}.expected: 'go' for every digit except {NOGO_DIGIT}, null for {NOGO_DIGIT}")
        if data.get("scale") not in FONT_SCALES:
            p.append(f"{at}.stimulusData.scale: must be one of {FONT_SCALES}")
        if t["block"] != 0 or t.get("level") is not None:
            p.append(f"{at}: SART trials have block 0 and no level")
        if not t["scored"]:
            p.append(f"{at}.scored: every SART trial is scored")
        p += check_detection_response(t, at, ["go"], window)
    if p:
        return p
    # Every full 9-trial cycle is a permutation of 1–9 (and a final partial cycle has no repeats).
    for c in range(math.ceil(n / 9)):
        cycle = [t["stimulusData"]["digit"] for t in trials[c * 9 : (c + 1) * 9]]
        if len(set(cycle)) != len(cycle) or (len(cycle) == 9 and sorted(cycle) != DIGITS):
            p.append(f"trials[{c * 9}:{c * 9 + len(cycle)}]: each cycle of 9 must contain every digit 1–9 once")
    return p


def score(records: list[dict]) -> dict:
    go = [r for r in records if r["condition"] == "go"]
    nogo = [r for r in records if r["condition"] == "nogo"]
    go_rts = valid_rts(go)
    quarter = math.ceil(len(records) / 4)
    q = [median(valid_rts(records[i * quarter : (i + 1) * quarter])) for i in range(4)]
    commissions = count(nogo, lambda r: r["response"] is not None)

    def pre_rt(failed: bool) -> int:
        """Speed of the four go responses before each no-go trial, split by outcome (Robertson 1997)."""
        values: list[int] = []
        for i, r in enumerate(records):
            if r["condition"] != "nogo" or (r["response"] is not None) != failed:
                continue
            values.extend(valid_rts(records[max(0, i - 4) : i]))
        return median(values)

    metrics = {
        "accuracy": accuracy(records),
        "commissions": commissions,
        "commissionRate": commissions / len(nogo) if nogo else 0,
        "omissions": count(go, lambda r: r["response"] is None),
        "medianGoRt": median(go_rts),
        "rtCv": js_round(sd(go_rts) / mean(go_rts) * 100) / 100 if len(go_rts) > 2 else 0,
        "rtQ1": q[0],
        "rtQ2": q[1],
        "rtQ3": q[2],
        "rtQ4": q[3],
        "vigilanceChange": q[3] - q[0] if q[0] and q[3] else 0,
    }
    if commissions >= 2 and len(nogo) - commissions >= 2:
        metrics["preErrorRt"] = pre_rt(True)
        metrics["preCorrectRt"] = pre_rt(False)
    return {"primaryMetric": "commissionRate", "accuracy": accuracy(records), "medianRtMs": median(go_rts), "metrics": metrics}
