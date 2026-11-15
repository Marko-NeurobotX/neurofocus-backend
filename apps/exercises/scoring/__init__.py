"""
Registry of server-side scorers, keyed by (exercise, taskVersion).

An exercise/version absent from SCORERS is stored with status "unverified":
its metrics are the client's and the server makes no claim about them.
Add an entry only together with golden fixtures exported from the frontend.
"""

from dataclasses import dataclass, field
from typing import Callable

from . import flanker, go_no_go, stroop, task_switching
from .common import trial_accuracy


@dataclass(frozen=True)
class Scorer:
    check_params: Callable[[str, dict, dict, str | None], list[str]]  # level, params, options, variant
    check_trials: Callable[[list[dict], dict], list[str]]
    score: Callable[[list[dict]], dict]


SCORERS: dict[tuple[str, int], Scorer] = {
    ("stroop", 1): Scorer(stroop.check_params, stroop.check_trials, stroop.score),
    ("flanker", 1): Scorer(flanker.check_params, flanker.check_trials, flanker.score),
    ("go-no-go", 1): Scorer(go_no_go.check_params, go_no_go.check_trials, go_no_go.score),
    ("task-switching", 1): Scorer(task_switching.check_params, task_switching.check_trials, task_switching.score),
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
    out = scorer.score(payload["trials"])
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
