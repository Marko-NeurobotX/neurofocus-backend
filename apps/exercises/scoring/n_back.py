"""
Server port of src/lib/exercises/n-back.ts, task version 1 (Kirchner 1958;
adaptive rule after Jaeggi et al. 2008).

Each block is 20 + n trials: n unscored warm-up trials ("filler") followed by
20 scored ones holding exactly 6 targets. A target repeats the item from n
back; a non-target never matches n back nor repeats the previous item. On the
adaptive level n changes per block, so block lengths follow the rule too.
"""

from .common import accuracy, check_detection_response, count, js_round, mean, median, valid_rts

TARGETS = 6
POOL = {"position": 9, "symbol": 8}
LEVEL_PARAMS = {
    "beginner": {"n": 1, "blocks": 2, "soaMs": 3000, "adaptive": False},
    "intermediate": {"n": 2, "blocks": 2, "soaMs": 2500, "adaptive": False},
    "advanced": {"n": 3, "blocks": 2, "soaMs": 2500, "adaptive": False},
    "adaptive": {"n": 1, "blocks": 4, "soaMs": 2500, "adaptive": True},
}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    want = {**LEVEL_PARAMS[level], "variant": variant or "position"}
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in want.items() if params.get(k) != v]
    if options:
        p.append("difficulty.options: N-back has no options")
    return p


def next_n(block_trials: list[dict], n: int) -> int:
    """After a block: ≤ 2 errors on scored trials → n + 1; ≥ 6 → n − 1 (minimum 1)."""
    errors = sum(1 for r in block_trials if r["condition"] != "filler" and not r["correct"])
    if errors <= 2:
        return n + 1
    if errors >= 6:
        return max(1, n - 1)
    return n


def _check_block(block: list[dict], start: int, b: int, n: int, params: dict) -> list[str]:
    p: list[str] = []
    pool = POOL.get(params["variant"], 0)
    items: list[int] = []
    targets = 0
    for k, t in enumerate(block):
        i = start + k
        at = f"trials[{i}]"
        data = t.get("stimulusData") or {}
        item = data.get("item")
        if t["block"] != b:
            p.append(f"{at}.block: expected {b}")
        if t.get("level") != n or data.get("n") != n:
            p.append(f"{at}.level: this block runs at n = {n}")
        if data.get("variant") != params["variant"]:
            p.append(f"{at}.stimulusData.variant: expected {params['variant']!r}")
        if not isinstance(item, int) or isinstance(item, bool) or not 0 <= item < pool:
            p.append(f"{at}.stimulusData.item: must be 0–{pool - 1}")
            items.append(-1)
            continue
        is_filler = k < n
        is_target = t["condition"] == "target"
        want_cond = "filler" if is_filler else ("target" if is_target else "nontarget")
        if t["condition"] != want_cond:
            p.append(f"{at}.condition: the first {n} trials of a block are 'filler'")
        if bool(data.get("target")) != is_target:
            p.append(f"{at}.stimulusData.target: must agree with the condition")
        if t["scored"] == is_filler:
            p.append(f"{at}.scored: {'warm-up trials are not scored' if is_filler else 'must be scored'}")
        if t["expected"] != ("match" if is_target else None):
            p.append(f"{at}.expected: 'match' on targets, null otherwise")
        if is_target:
            targets += 1
            if items[k - n] != item:
                p.append(f"{at}.stimulusData.item: a target repeats the item from {n} back")
        else:
            if k >= n and items[k - n] == item:
                p.append(f"{at}.stimulusData.item: a non-target must not match {n} back")
            if k >= 1 and items[k - 1] == item:
                p.append(f"{at}.stimulusData.item: a non-target never repeats the previous item")
        items.append(item)
        p += check_detection_response(t, at, ["match"], params["soaMs"])
    if targets != TARGETS:
        p.append(f"trials[{start}:{start + len(block)}]: a block holds exactly {TARGETS} targets, found {targets}")
    return p


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    for i, t in enumerate(trials):
        if t["index"] != i:
            p.append(f"trials[{i}].index: expected {i}")
    n, start = params["n"], 0
    for b in range(params["blocks"]):
        block = trials[start : start + 20 + n]
        if len(block) != 20 + n:
            return p + [f"trials: block {b} at n = {n} needs {20 + n} trials, the session ends after {len(trials)}"]
        p += _check_block(block, start, b, n, params)
        start += 20 + n
        if params["adaptive"]:
            n = next_n(block, n)
    if start != len(trials):
        p.append(f"trials: expected {start} trials for these blocks, got {len(trials)}")
    return p


def score(records: list[dict]) -> dict:
    scored = [r for r in records if r["condition"] != "filler"]
    hits = count(scored, lambda r: r["outcome"] == "hit")
    misses = count(scored, lambda r: r["outcome"] == "miss")
    fas = count(scored, lambda r: r["outcome"] == "false-alarm")
    crs = count(scored, lambda r: r["outcome"] == "correct-rejection")
    ns = [r.get("level") or 1 for r in records]
    block_ns: dict[int, int] = {}
    for r in records:  # like a JS Map: first-seen order, last value per block
        block_ns[r["block"]] = r.get("level") or 1
    hit_rts = valid_rts(scored, lambda r: r["outcome"] == "hit")
    return {
        "primaryMetric": "meanN" if len(set(ns)) > 1 else "accuracy",
        "accuracy": accuracy(scored),
        "medianRtMs": median(hit_rts),
        "metrics": {
            "accuracy": accuracy(scored),
            "hits": hits,
            "misses": misses,
            "falseAlarms": fas,
            "correctRejections": crs,
            "hitRate": hits / (hits + misses) if hits + misses else 0,
            "falseAlarmRate": fas / (fas + crs) if fas + crs else 0,
            "medianHitRt": median(hit_rts),
            "maxN": max(ns),
            "meanN": js_round(mean(list(block_ns.values())) * 100) / 100,
        },
    }
