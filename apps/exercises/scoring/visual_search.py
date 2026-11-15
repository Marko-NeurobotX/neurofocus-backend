"""
Server port of src/lib/exercises/visual-search.ts, task version 1: feature vs
conjunction search (Treisman & Gelade 1980). Target: a tone-A circle.

Every trial carries `level` = its set size. The primary metric depends on the
session: conjunction trials with several set sizes → slopeConjunction; several
set sizes without conjunction → slopeFeature; otherwise rtPresent.
"""

import re
from collections import Counter

from .common import accuracy, check_choice_response, count, median_rt, slope, step_rule, valid_rts

RESPONSES = ["present", "absent"]
CONDITIONS = ["feature", "conjunction"]
ADAPTIVE_SIZES = [4, 8, 12, 16, 20, 24]
BLOCK = 8
WINDOW_MS = 6000
LEVEL_PARAMS = {
    "beginner": {"conditions": "feature", "setSizes": "4,8", "trials": 24, "adaptive": False},
    "intermediate": {"conditions": "both", "setSizes": "4,8,16", "trials": 48, "adaptive": False},
    "advanced": {"conditions": "conjunction", "setSizes": "8,16,24", "trials": 48, "adaptive": False},
    "adaptive": {"conditions": "conjunction", "setSizes": "8", "trials": 48, "adaptive": True},
}


def check_params(level: str, params: dict, options: dict, variant: str | None = None) -> list[str]:
    if level not in LEVEL_PARAMS:
        return [f"difficulty.level: unknown level {level!r}"]
    p = [f"difficulty.params.{k}: expected {v!r}, got {params.get(k)!r}" for k, v in LEVEL_PARAMS[level].items() if params.get(k) != v]
    # The only option is how tones are drawn ("uzorci umjesto boja"); it changes no parameter.
    for k, v in options.items():
        if k != "tones":
            p.append(f"difficulty.options.{k}: not an option of Visual Search")
        elif v not in ("color", "pattern"):
            p.append("difficulty.options.tones: must be 'color' or 'pattern'")
    return p


def design(conditions: list[str], sizes: list[int], n: int) -> Counter:
    """The (condition, set size, present) cells makeTrials() deals before shuffling."""
    cells = Counter()
    for i in range(n):
        condition = conditions[i % len(conditions)]
        size = sizes[(i // len(conditions)) % len(sizes)]
        present = (i // (len(conditions) * len(sizes))) % 2 == 0
        cells[(condition, size, present)] += 1
    return cells


def adaptive_size(history: list[dict], start: int) -> int:
    """Set size for the next 8-trial block: ≥ 90 % correct → +4 items; < 75 % → −4 (4–24)."""
    idx = ADAPTIVE_SIZES.index(start)
    for b in range(len(history) // BLOCK):
        idx = min(len(ADAPTIVE_SIZES) - 1, max(0, idx + step_rule(accuracy(history[b * BLOCK : (b + 1) * BLOCK]), 0.9, 0.75)))
    return ADAPTIVE_SIZES[idx]


def set_size(r: dict) -> int | None:
    """Structured value, or the `n=` part of the label for results migrated from schema v2."""
    v = (r.get("stimulusData") or {}).get("setSize")
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    m = re.search(r"n=(\d+)", r["stimulus"])
    return int(m.group(1)) if m else None


def is_present(r: dict) -> bool | None:
    v = (r.get("stimulusData") or {}).get("present")
    if isinstance(v, bool):
        return v
    if r["stimulus"].endswith(";present"):
        return True
    if r["stimulus"].endswith(";absent"):
        return False
    return None


def check_trials(trials: list[dict], params: dict) -> list[str]:
    p: list[str] = []
    n = params.get("trials")
    if len(trials) != n:
        return [f"trials: expected {n} trials for this level, got {len(trials)}"]
    adaptive = params.get("adaptive")
    seen: list[tuple[str, int, bool]] = []
    for i, t in enumerate(trials):
        at = f"trials[{i}]"
        if t["index"] != i:
            p.append(f"{at}.index: expected {i}")
        if t["condition"] not in CONDITIONS:
            p.append(f"{at}.condition: must be 'feature' or 'conjunction'")
            continue
        data = t.get("stimulusData") or {}
        if "condition" in data and data["condition"] != t["condition"]:
            p.append(f"{at}.stimulusData.condition: must equal the trial condition")
        size, present = set_size(t), is_present(t)
        if size is None or present is None:
            p.append(f"{at}.stimulusData: setSize and present are required")
            continue
        if t["expected"] != ("present" if present else "absent"):
            p.append(f"{at}.expected: must be {'present' if present else 'absent'!r}")
        if t.get("level") != size:
            p.append(f"{at}.level: must equal the set size {size}")
        if adaptive:
            want_block = i // BLOCK
            if t["block"] != want_block:
                p.append(f"{at}.block: expected {want_block}")
            want = adaptive_size(trials[: want_block * BLOCK], 8)
            if size != want:
                p.append(f"{at}.stimulusData.setSize: the adaptive rule gives {want} items, not {size}")
            if t["condition"] != "conjunction":
                p.append(f"{at}.condition: adaptive search is conjunction only")
        elif t["block"] != 0:
            p.append(f"{at}.block: expected 0")
        seen.append((t["condition"], size, present))
        p += check_choice_response(t, at, RESPONSES, WINDOW_MS)
    if p:
        return p
    if adaptive:
        for b in range(n // BLOCK):
            block = seen[b * BLOCK : (b + 1) * BLOCK]
            if Counter(block) != design(["conjunction"], [block[0][1]], BLOCK):
                p.append(f"trials[{b * BLOCK}:{(b + 1) * BLOCK}]: each block holds 4 target-present and 4 target-absent displays")
    else:
        conditions = CONDITIONS if params["conditions"] == "both" else [params["conditions"]]
        sizes = [int(s) for s in params["setSizes"].split(",")]
        if Counter(seen) != design(conditions, sizes, n):
            p.append("trials: the mix of condition × set size × target present/absent does not match this level's design")
    return p


def score(records: list[dict]) -> dict:
    def slope_for(c: str) -> float:
        xs: list[int] = []
        ys: list[int] = []
        for r in records:
            if r["condition"] != c or r["expected"] != "present":
                continue
            rts = valid_rts([r])
            if not rts:
                continue
            xs.append(set_size(r) or 0)
            ys.append(rts[0])
        return slope(xs, ys) if len(set(xs)) >= 2 else 0

    has_conj = any(r["condition"] == "conjunction" for r in records)
    has_multiple_sizes = len({r.get("level") for r in records}) > 1
    has_present = any(r["expected"] == "present" for r in records)
    metrics = {
        "accuracy": accuracy(records),
        "rtPresent": median_rt(records, lambda r: r["expected"] == "present"),
        "rtAbsent": median_rt(records, lambda r: r["expected"] == "absent"),
        "missRate": 1 - accuracy(records, lambda r: r["expected"] == "present") if has_present else 0,
        "slopeFeature": slope_for("feature"),
        "slopeConjunction": slope_for("conjunction"),
        "timeouts": count(records, lambda r: r["response"] is None),
        "maxSetSize": max([0] + [r.get("level") or 0 for r in records]),
    }
    primary = "slopeConjunction" if has_conj and has_multiple_sizes else "slopeFeature" if has_multiple_sizes else "rtPresent"
    return {"primaryMetric": primary, "accuracy": metrics["accuracy"], "medianRtMs": median_rt(records), "metrics": metrics}
