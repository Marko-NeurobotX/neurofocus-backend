"""Golden fixtures exported by the frontend (tests/export-golden-fixtures.test.ts) must re-score identically."""

import json
from pathlib import Path

import pytest

from apps.exercises.scoring import verify
from apps.exercises.scoring.common import js_round, median
from apps.exercises.scoring.stroop import check_params, check_trials, score

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "stroop_golden.json").read_text())["results"]


@pytest.mark.parametrize("r", GOLDEN, ids=[f"{r['configKey']}#{r['seed']}" for r in GOLDEN])
def test_stroop_matches_frontend_exactly(r):
    out = score(r["trials"])
    assert out["metrics"] == r["metrics"]
    assert out["primaryMetric"] == r["primaryMetric"]
    assert out["medianRtMs"] == r["medianRtMs"]
    assert check_trials(r["trials"], r["difficulty"]["params"]) == []
    assert check_params(r["difficulty"]["level"], r["difficulty"]["params"], r["difficulty"]["options"]) == []
    assert verify("stroop", 1, r).status == "verified"


def test_fixtures_cover_the_edge_cases():
    trials = [t for r in GOLDEN for t in r["trials"]]
    assert any(t.get("anticipation") for t in trials)
    assert any(t["response"] is None for t in trials)
    assert any(t["outcome"] == "incorrect" for t in trials)
    assert {r["difficulty"]["level"] for r in GOLDEN} == {"beginner", "intermediate", "advanced", "adaptive"}
    assert any("maxColors" in r["metrics"] for r in GOLDEN)
    assert any(r["difficulty"]["options"].get("timed") for r in GOLDEN)


@pytest.mark.parametrize("xs,expected", [([], 0), ([1, 2], 2), ([2, 3], 3), ([1, 2, 3, 4], 3), ([10.5], 11), ([3, 1, 2], 2)])
def test_median_uses_js_rounding(xs, expected):
    assert median(xs) == expected


def test_js_round_half_up():
    assert [js_round(x) for x in (0.5, 1.5, 2.5, -0.5)] == [1, 2, 3, 0]


def test_unknown_exercise_is_never_claimed_verified():
    v = verify("n-back", 1, {"trials": [], "metrics": {}})
    assert v.status == "unverified" and v.server_metrics is None
