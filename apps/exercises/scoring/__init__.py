"""
Registry of server-side scorers, keyed by (exercise, taskVersion).

An exercise/version absent from SCORERS is stored with status "unverified":
its metrics are the client's and the server makes no claim about them.
Add an entry only together with golden fixtures exported from the frontend.
"""

import inspect
from dataclasses import dataclass, field
from typing import Callable

from . import (
    flanker,
    go_no_go,
    n_back,
    pattern_recognition,
    recall,
    rule_shift,
    stroop,
    sustained_attention,
    symbol_matching,
    task_switching,
    visual_search,
)
from .common import trial_accuracy


@dataclass(frozen=True)
class Scorer:
    check_params: Callable[[str, dict, dict, str | None], list[str]]  # level, params, options, variant
    check_trials: Callable[[list[dict], dict], list[str]]
    score: Callable[[list[dict], dict], dict]  # trials, difficulty.params
    levels: tuple[str, ...] = ()


def _with_params(score: Callable) -> Callable[[list[dict], dict], dict]:
    """Scorers whose TypeScript score() ignores params take only the trials."""
    return score if len(inspect.signature(score).parameters) == 2 else lambda trials, params: score(trials)


def _from(module) -> Scorer:
    """Every scorer module exposes check_params, check_trials, score and LEVEL_PARAMS."""
    return Scorer(module.check_params, module.check_trials, _with_params(module.score), tuple(module.LEVEL_PARAMS))


SCORERS: dict[tuple[str, int], Scorer] = {
    ("stroop", 1): _from(stroop),
    ("flanker", 1): _from(flanker),
    ("go-no-go", 1): _from(go_no_go),
    ("n-back", 1): _from(n_back),
    ("sustained-attention", 1): _from(sustained_attention),
    ("task-switching", 1): _from(task_switching),
    ("visual-search", 1): _from(visual_search),
    ("memory-grid", 1): Scorer(recall.check_memory_grid_params, recall.check_trials, recall.score, recall.LEVELS),
    ("sequence-recall", 1): Scorer(recall.check_sequence_recall_params, recall.check_trials, recall.score, recall.LEVELS),
    ("symbol-matching", 1): _from(symbol_matching),
    ("rule-shift", 1): _from(rule_shift),
    ("pattern-recognition", 1): _from(pattern_recognition),
}

FLOAT_TOLERANCE = 1e-9


@dataclass
class Verification:
    status: str  # verified | mismatch | unverified
    server_metrics: dict | None = None
    notes: list[str] = field(default_factory=list)


def _same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= FLOAT_TOLERANCE
    return a == b


def verify(exercise: str, version: int, payload: dict) -> Verification:
    scorer = SCORERS.get((exercise, version))
    if scorer is None:
        return Verification("unverified", None, [f"Server nema port bodovanja za {exercise} v{version}."])
    out = scorer.score(payload["trials"], payload["difficulty"]["params"])
    notes: list[str] = []
    client = payload["metrics"]
    for key, value in out["metrics"].items():
        if key not in client:
            notes.append(f"metrics.{key}: missing on client (server {value})")
        elif not _same(client[key], value):
            notes.append(f"metrics.{key}: client {client[key]} ≠ server {value}")
    for key in client.keys() - out["metrics"].keys():
        notes.append(f"metrics.{key}: not produced by the server scorer")
    if payload["primaryMetric"] != out["primaryMetric"]:
        notes.append(f"primaryMetric: client {payload['primaryMetric']} ≠ server {out['primaryMetric']}")
    if payload.get("medianRtMs") is not None and payload["medianRtMs"] != out["medianRtMs"]:
        notes.append(f"medianRtMs: client {payload['medianRtMs']} ≠ server {out['medianRtMs']}")
    if not _same(payload["accuracy"], trial_accuracy(payload["trials"])):
        notes.append("accuracy: does not equal correct ÷ scored trials")
    server = {**out["metrics"], "_primaryMetric": out["primaryMetric"], "_medianRtMs": out["medianRtMs"]}
    return Verification("mismatch" if notes else "verified", server, notes)
