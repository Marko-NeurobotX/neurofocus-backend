"""
Golden fixtures exported by the frontend (tests/export-golden-fixtures.test.ts)
must re-score identically. Every <exercise>_golden.json in tests/fixtures is
checked against the registered scorer for that exercise.
"""

import json
from pathlib import Path

import pytest

from apps.exercises.scoring import SCORERS, verify
from apps.exercises.scoring.common import anticipation_consistent, js_round, js_sum, median, sd, slope
from apps.exercises.scoring.flanker import adaptive_step
from apps.exercises.scoring.go_no_go import adaptive_go_probability
from apps.exercises.scoring.n_back import next_n
from apps.exercises.scoring.task_switching import CSI_STEPS, adaptive_csi_step

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = {f.name.removesuffix("_golden.json"): json.loads(f.read_text())["results"] for f in sorted(FIXTURES.glob("*_golden.json"))}
CASES = [(ex, r) for ex, rs in GOLDEN.items() for r in rs]


def test_every_ported_scorer_has_fixtures_and_vice_versa():
    assert {ex for ex, _ in SCORERS} == set(GOLDEN)


@pytest.mark.parametrize("exercise,r", CASES, ids=[f"{r['configKey']}#{r['seed']}#{i}" for i, (_, r) in enumerate(CASES)])
def test_matches_frontend_exactly(exercise, r):
    scorer = SCORERS[(exercise, r["taskVersion"])]
    out = scorer.score(r["trials"], r["difficulty"]["params"])
    assert out["metrics"] == r["metrics"]
    assert out["primaryMetric"] == r["primaryMetric"]
    assert out["medianRtMs"] == r.get("medianRtMs")
    d = r["difficulty"]
    assert scorer.check_params(d["level"], d["params"], d["options"], r.get("variant")) == []
    assert scorer.check_trials(r["trials"], d["params"]) == []
    assert verify(exercise, r["taskVersion"], r).status == "verified"


# Span tasks record whole sequences: no single-key anticipations and never an empty answer.
# Untimed tasks (no response window) always record a response.
NO_ANTICIPATION = {"memory-grid", "sequence-recall"}
NO_OMISSION = {"memory-grid", "sequence-recall", "symbol-matching", "rule-shift"}


@pytest.mark.parametrize("exercise", sorted(GOLDEN))
def test_fixtures_cover_the_edge_cases(exercise):
    rs = GOLDEN[exercise]
    trials = [t for r in rs for t in r["trials"]]
    assert any(t.get("anticipation") for t in trials) != (exercise in NO_ANTICIPATION)
    assert any(t["response"] is None for t in trials) != (exercise in NO_OMISSION)
    assert any(t["outcome"] in ("incorrect", "miss", "false-alarm") for t in trials)  # errors of either response mode
    assert {r["difficulty"]["level"] for r in rs} == set(SCORERS[(exercise, 1)].levels)


def test_stroop_fixtures_include_timed_and_adaptive():
    rs = GOLDEN["stroop"]
    assert any("maxColors" in r["metrics"] for r in rs)
    assert any(r["difficulty"]["options"].get("timed") for r in rs)


def test_flanker_fixtures_move_the_adaptive_step_both_ways():
    moves = set()
    for r in GOLDEN["flanker"]:
        if r["difficulty"]["level"] != "adaptive":
            continue
        steps = [r["trials"][i]["level"] for i in range(0, len(r["trials"]), 15)]
        moves |= {(b > a) - (b < a) for a, b in zip(steps, steps[1:])}
    assert moves == {-1, 0, 1}


def test_flanker_adaptive_rule():
    block = lambda n_correct: [{"correct": i < n_correct} for i in range(15)]  # noqa: E731
    assert adaptive_step([]) == 0
    assert adaptive_step(block(14)) == 1  # 93 % → closer
    assert adaptive_step(block(14) + block(12)) == 1  # 80 % → stay
    assert adaptive_step(block(14) + block(10)) == 0  # 67 % → wider
    assert adaptive_step(block(5)) == 0  # never below the widest spacing
    assert adaptive_step(block(15) * 6) == 4  # never past the closest


def test_go_no_go_fixtures_cover_detection_outcomes_and_adaptation():
    rs = GOLDEN["go-no-go"]
    outcomes = {t["outcome"] for r in rs for t in r["trials"]}
    assert outcomes == {"hit", "miss", "false-alarm", "correct-rejection"}
    assert {r["variant"] for r in rs} == {"shapes", "letters"}
    moves = set()
    for r in rs:
        if r["difficulty"]["level"] == "adaptive":
            ps = [r["trials"][i]["level"] for i in range(0, 80, 20)]
            moves |= {(b > a) - (b < a) for a, b in zip(ps, ps[1:])}
    assert moves == {-1, 0, 1}


def test_go_no_go_adaptive_rule():
    def block(false_alarms, nogo=6):
        return [{"condition": "nogo", "response": "go" if i < false_alarms else None} for i in range(nogo)] + [
            {"condition": "go", "response": "go"} for _ in range(20 - nogo)
        ]

    assert adaptive_go_probability([], 0.7) == 0.7
    assert adaptive_go_probability(block(0), 0.7) == 0.75  # ≤ 10 % commissions → more go trials
    assert adaptive_go_probability(block(1), 0.7) == 0.7  # 17 % → stay
    assert adaptive_go_probability(block(2), 0.7) == 0.65  # 33 % → fewer
    assert adaptive_go_probability(block(0) * 6, 0.7) == 0.9  # capped
    assert adaptive_go_probability(block(6) * 6, 0.7) == 0.6  # floored


def test_task_switching_fixtures_move_the_cue_interval_both_ways_and_round_negatives():
    rs = GOLDEN["task-switching"]
    moves = set()
    for r in rs:
        if r["difficulty"]["level"] == "adaptive":
            csi = [r["trials"][i]["level"] for i in range(0, 64, 16)]
            moves |= {(b < a) - (b > a) for a, b in zip(csi, csi[1:])}  # shorter interval = harder = +1
    assert moves == {-1, 0, 1}
    assert any(r["metrics"]["errorSwitchCost"] < 0 for r in rs)  # JS Math.round on negative values
    assert {t["condition"] for r in rs for t in r["trials"]} == {"first", "repeat", "switch"}


def test_task_switching_adaptive_rule():
    block = lambda n_correct: [{"correct": i < n_correct} for i in range(16)]  # noqa: E731
    assert CSI_STEPS[adaptive_csi_step([])] == 800
    assert CSI_STEPS[adaptive_csi_step(block(15))] == 600  # 94 % → shorter cue
    assert CSI_STEPS[adaptive_csi_step(block(15) + block(13))] == 600  # 81 % → stay
    assert CSI_STEPS[adaptive_csi_step(block(15) + block(11))] == 800  # 69 % → longer
    assert CSI_STEPS[adaptive_csi_step(block(16) * 8)] == 100  # never shorter than 100 ms


def test_sart_fixtures_cover_conditional_pre_error_metrics():
    rs = GOLDEN["sustained-attention"]
    with_pre = [r for r in rs if "preErrorRt" in r["metrics"]]
    assert 0 < len(with_pre) < len(rs)  # both branches: keys present and absent
    for r in rs:
        digits = [t["stimulusData"]["digit"] for t in r["trials"]]
        assert digits.count(3) == len(digits) // 9


def test_visual_search_fixtures_cover_every_primary_metric_and_both_directions():
    rs = GOLDEN["visual-search"]
    assert {r["primaryMetric"] for r in rs} == {"slopeFeature", "slopeConjunction", "rtPresent"}
    moves = set()
    for r in rs:
        if r["difficulty"]["level"] == "adaptive":
            sizes = [r["trials"][i]["level"] for i in range(0, 48, 8)]
            moves |= {(b > a) - (b < a) for a, b in zip(sizes, sizes[1:])}
    assert moves == {-1, 0, 1}


def test_slope_matches_metrics_ts():
    assert slope([4, 8, 16], [500, 600, 800]) == 25.0
    assert slope([8, 8], [500, 700]) == 0  # no spread in x
    assert slope([4], [500]) == 0
    assert slope([4, 8], [600, 500]) == -25.0


@pytest.mark.parametrize(
    "rt,flag,ok",
    [
        (149, True, True), (149, False, False),
        (150, True, True), (150, False, True),  # raw 149.5–149.99 rounds to 150 but was flagged
        (151, False, True), (151, True, False),
        (None, False, True), (None, True, False),
    ],
)
def test_anticipation_flag_allows_the_rounding_boundary(rt, flag, ok):
    t = {"rtMs": rt, **({"anticipation": True} if flag else {})}
    assert anticipation_consistent(t) is ok


def test_n_back_fixtures_cover_warmup_trials_and_both_directions():
    rs = GOLDEN["n-back"]
    assert all(not t["scored"] for r in rs for t in r["trials"] if t["condition"] == "filler")
    assert {r["primaryMetric"] for r in rs} == {"accuracy", "meanN"}
    moves = set()
    for r in rs:
        if r["difficulty"]["level"] == "adaptive":
            ns = list({t["block"]: t["level"] for t in r["trials"]}.values())
            moves |= {(b > a) - (b < a) for a, b in zip(ns, ns[1:])}
    assert moves == {-1, 0, 1}


def test_n_back_adaptive_rule():
    block = lambda errors, n=2: [{"condition": "filler", "correct": False}] * n + [{"condition": "target", "correct": i >= errors} for i in range(20)]  # noqa: E731
    assert next_n(block(2), 2) == 3  # warm-up errors never count
    assert next_n(block(3), 2) == 2
    assert next_n(block(6), 2) == 1
    assert next_n(block(6, n=1), 1) == 1  # never below 1


def test_sums_left_to_right_like_javascript():
    xs = [0.1] * 10 + [1e16, 1.0, -1e16]
    assert js_sum(xs) != sum(xs)  # Python 3.12+ sum() is compensated; JS reduce is not
    assert sd([400, 500, 600]) == 100.0 and sd([5]) == 0


@pytest.mark.parametrize("xs,expected", [([], 0), ([1, 2], 2), ([2, 3], 3), ([1, 2, 3, 4], 3), ([10.5], 11), ([3, 1, 2], 2)])
def test_median_uses_js_rounding(xs, expected):
    assert median(xs) == expected


def test_js_round_half_up():
    assert [js_round(x) for x in (0.5, 1.5, 2.5, -0.5)] == [1, 2, 3, 0]


def test_unknown_exercise_is_never_claimed_verified():
    v = verify("stroop", 99, {"trials": [], "metrics": {}})  # a task version without a server port
    assert v.status == "unverified" and v.server_metrics is None
