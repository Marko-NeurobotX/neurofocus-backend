"""
Server port of src/lib/exercises/go-no-go.ts, task version 1 (go probability
controlled as in Wessel 2018). Detection mode: the only response is "go";
withholding is the correct answer on no-go trials.

Every trial carries `level` = go probability × 100, on every level, not only adaptive.
"""

from .common import accuracy, check_detection_response, count, js_round, median, sd, valid_rts

RESPONSES = ["go"]
VARIANTS = ["shapes", "letters"]
BLOCK = 20
WINDOW_MS = 800
LEVEL_PARAMS = {
    "beginner": {"goProbability": 0.6, "trials": 40, "adaptive": False},
    "intermediate": {"goProbability": 0.75, "trials": 60, "adaptive": False},
    "advanced": {"goProbability": 0.85, "trials": 80, "adaptive": False},
    "adaptive": {"goProbability": 0.7, "trials": 80, "adaptive": True},
}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    want = {**LEVEL_PARAMS[level], "variant": variant or "shapes"}
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in want.items() if params.get(k) != v]
    if options:
        p.append("difficulty.options: Go/No-Go has no options")
    return p


def adaptive_go_probability(history: list[dict], start: float) -> float:
    """Next block's go probability: ≤ 10 % commissions → +5 %; ≥ 30 % → −5 %; kept within 60–90 %."""
    p = start
    for b in range(len(history) // BLOCK):
        nogo = [r for r in history[b * BLOCK : (b + 1) * BLOCK] if r["condition"] == "nogo"]
        rate = sum(1 for r in nogo if r["response"] is not None) / len(nogo) if nogo else 0
        if rate <= 0.1:
            p += 0.05
        elif rate >= 0.3:
            p -= 0.05
        p = js_round(min(0.9, max(0.6, p)) * 100) / 100
    return p


def _check_block(trials: list[dict], offset: int, go_p: float, first_block: bool) -> list[str]:
    p: list[str] = []
    nogo = sum(1 for t in trials if t["condition"] == "nogo")
    want = js_round(len(trials) * (1 - go_p))
    if nogo != want:
        p.append(f"trials[{offset}:{offset + len(trials)}]: {nogo} no-go trials, expected {want} at go probability {go_p}")
    if first_block and trials and trials[0]["condition"] != "go":
        p.append(f"trials[{offset}].condition: a session never opens with a no-go trial")
    return p


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    n = params.get("trials")
    if len(trials) != n:
        return [f"trials: expected {n} trials for this level, got {len(trials)}"]
    adaptive = params.get("adaptive")
    block_p: dict[int, float] = {}
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["condition"] not in ("go", "nogo"):
            p.append(f"{at}.condition: must be 'go' or 'nogo'")
            continue
        block = i // BLOCK if adaptive else 0
        if t["block"] != block:
            p.append(f"{at}.block: expected {block}")
        if block not in block_p:
            block_p[block] = adaptive_go_probability(trials[: block * BLOCK], params["goProbability"]) if adaptive else params["goProbability"]
        go_p = block_p[block]
        data = t.get("stimulusData") or {}
        if data.get("kind") != t["condition"]:
            p.append(f"{at}.stimulusData.kind: must equal the condition")
        if data.get("variant") != params.get("variant"):
            p.append(f"{at}.stimulusData.variant: expected {params.get('variant')!r}")
        if data.get("goProbability") != go_p:
            p.append(f"{at}.stimulusData.goProbability: the {'adaptive rule gives' if adaptive else 'level uses'} {go_p}")
        if t.get("level") != js_round(go_p * 100):
            p.append(f"{at}.level: expected {js_round(go_p * 100)}")
        if t["expected"] != ("go" if t["condition"] == "go" else None):
            p.append(f"{at}.expected: 'go' on go trials, null on no-go trials")
        if not t["scored"]:
            p.append(f"{at}.scored: every Go/No-Go trial is scored")
        p += check_detection_response(t, at, RESPONSES, WINDOW_MS)
    if p:
        return p
    if adaptive:
        for b, go_p in block_p.items():
            p += _check_block(trials[b * BLOCK : (b + 1) * BLOCK], b * BLOCK, go_p, b == 0)
    else:
        p += _check_block(trials, 0, params["goProbability"], True)
    return p


def score(records: list[dict]) -> dict:
    go = [r for r in records if r["condition"] == "go"]
    nogo = [r for r in records if r["condition"] == "nogo"]
    rts = valid_rts(go)
    commissions = count(nogo, lambda r: r["response"] is not None)
    omissions = count(go, lambda r: r["response"] is None)
    return {
        "primaryMetric": "commissionRate",
        "accuracy": accuracy(records),
        "medianRtMs": median(rts),
        "metrics": {
            "accuracy": accuracy(records),
            "commissions": commissions,
            "commissionRate": commissions / len(nogo) if nogo else 0,
            "omissions": omissions,
            "omissionRate": omissions / len(go) if go else 0,
            "medianGoRt": median(rts),
            "sdGoRt": js_round(sd(rts)),
            "goProbability": js_round(len(go) / max(1, len(records)) * 100) / 100,
        },
    }
