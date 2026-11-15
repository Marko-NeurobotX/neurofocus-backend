"""
Memory Grid and Sequence Recall (span tasks) through the API: every level,
variant and option set is verified; contradictions are rejected with 400;
tampered metrics are stored as a mismatch.
"""

import copy
import json
import uuid
from pathlib import Path

import pytest

from apps.exercises.models import ExerciseResult
from apps.exercises.scoring.recall import memory_grid_params, next_length, score

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"
FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN = {ex: json.loads((FIXTURES / f"{ex}_golden.json").read_text())["results"] for ex in ("memory-grid", "sequence-recall")}


def payload(exercise="memory-grid", level="intermediate", variant="forward", pick=lambda r: True):
    r = next(
        r for r in GOLDEN[exercise]
        if r["difficulty"]["level"] == level and r.get("variant") == (variant if exercise == "memory-grid" else None) and pick(r)
    )
    p = copy.deepcopy(r)
    p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
    return p


def fix_accuracy(p):
    p["accuracy"] = sum(t["correct"] for t in p["trials"]) / len(p["trials"])


def test_every_configuration_is_verified(auth):
    n = 0
    for exercise, rs in GOLDEN.items():
        for r in {r["configKey"]: r for r in rs}.values():
            p = copy.deepcopy(r)
            p["id"], p["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
            res = auth.post(URL, p, format="json")
            assert res.status_code == 201, (r["configKey"], res.data)
            assert res.data["validation"]["status"] == "verified", (r["configKey"], res.data["validation"])
            n += 1
    assert n == 28  # memory grid: 3 variants × 4 levels + 2 more speeds × 4 levels; sequence recall: 4 levels × 2 tone settings
    assert ExerciseResult.objects.filter(validation_status="verified").count() == n


def test_trials_are_stored_with_the_recalled_sequence(auth):
    p = payload("memory-grid", "intermediate", "reverse")
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    stored = ExerciseResult.objects.get(pk=p["id"]).trials.order_by("index")
    assert stored.count() == len(p["trials"])
    first = stored.first()
    assert first.response_mode == "recall" and first.expected == "-".join(map(str, reversed(first.stimulus_data["items"])))


def _swap_first_pair_lengths(p):
    p["trials"][0]["level"] = p["trials"][0]["level"] + 1
    p["trials"][0]["condition"] = f"length-{p['trials'][0]['level']}"


def _repeat_item(p):
    t = p["trials"][0]
    items = t["stimulusData"]["items"]
    items[1] = items[0]
    t["stimulus"] = "-".join(map(str, items))


def _claim_reverse_as_forward(p):
    t = p["trials"][0]
    t["expected"] = t["stimulus"]


def _flip_correct(p):
    t = p["trials"][0]
    t["correct"] = not t["correct"]
    t["outcome"] = "correct" if t["correct"] else "incorrect"


def _short_response(p):
    t = p["trials"][0]
    t["response"] = "-".join(t["response"].split("-")[:-1])


@pytest.mark.parametrize(
    "exercise,level,variant,mutate,needle",
    [
        ("memory-grid", "intermediate", "forward", _swap_first_pair_lengths, "gives length"),
        ("memory-grid", "intermediate", "forward", _repeat_item, "items"),
        ("memory-grid", "intermediate", "reverse", _claim_reverse_as_forward, "reverse order"),
        ("memory-grid", "intermediate", "forward", _flip_correct, "correct"),
        ("memory-grid", "intermediate", "forward", _short_response, "taps"),
        ("memory-grid", "intermediate", "forward", lambda p: p["trials"].pop(), "incomplete"),
        ("memory-grid", "intermediate", "forward", lambda p: p["difficulty"]["params"].update(itemMs=400), "itemMs"),
        ("memory-grid", "intermediate", "forward", lambda p: p["difficulty"]["options"].update(speed="turbo"), "speed"),
        ("memory-grid", "intermediate", "pattern", lambda p: p["trials"][0]["stimulusData"].update(order="forward"), "order"),
        ("memory-grid", "adaptive", "forward", lambda p: p["trials"][1].update(level=9, condition="length-9"), "gives length"),
        ("sequence-recall", "intermediate", None, lambda p: p["trials"][0].update(rtMs=None), "recall time"),
        ("sequence-recall", "intermediate", None, lambda p: p["trials"][0]["stimulusData"]["items"].__setitem__(0, 6), "0–5"),
        ("sequence-recall", "beginner", None, lambda p: p["difficulty"]["options"].update(timed=True), "options"),
    ],
)
def test_contradictions_are_rejected(auth, exercise, level, variant, mutate, needle):
    p = payload(exercise, level, variant)
    mutate(p)
    fix_accuracy(p)
    r = auth.post(URL, p, format="json")
    assert r.status_code == 400, r.data
    assert needle in json.dumps(r.data["error"]["fields"], ensure_ascii=False)
    assert ExerciseResult.objects.count() == 0


def test_tampered_span_is_a_mismatch(auth):
    p = payload("memory-grid", "intermediate", "forward")
    p["metrics"]["span"] += 1
    r = auth.post(URL, p, format="json")
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("span" in n for n in r.data["validation"]["notes"])


def test_tampered_threshold_is_a_mismatch(auth):
    p = payload("sequence-recall", "adaptive")
    p["metrics"]["threshold"] = 9.9
    r = auth.post(URL, p, format="json")
    assert r.data["validation"]["status"] == "mismatch"


# --- the procedures themselves -------------------------------------------------

KESSELS = {"procedure": "kessels", "startLength": 3, "maxLength": 5, "staircaseTrials": 14}
STAIRCASE = {"procedure": "staircase", "startLength": 3, "maxLength": 5, "staircaseTrials": 4}


def trial(level, correct):
    return {"level": level, "correct": correct}


def test_kessels_two_trials_per_length_and_stops_after_a_failed_pair():
    assert next_length([], KESSELS) == 3
    assert next_length([trial(3, False)], KESSELS) == 3
    assert next_length([trial(3, False), trial(3, True)], KESSELS) == 4  # one of the pair correct → continue
    assert next_length([trial(3, True), trial(3, True), trial(4, False), trial(4, False)], KESSELS) is None
    full = [trial(L, True) for L in (3, 3, 4, 4, 5, 5)]
    assert next_length(full, KESSELS) is None  # past the maximum length


def test_staircase_one_up_one_down_clamped_and_fixed_length():
    assert next_length([], STAIRCASE) == 3
    assert next_length([trial(3, True)], STAIRCASE) == 4
    assert next_length([trial(5, True)], STAIRCASE) == 5  # never above the maximum
    assert next_length([trial(2, False)], STAIRCASE) == 2  # never below 2
    assert next_length([trial(3, True)] * 4, STAIRCASE) is None


def test_score_order_and_item_errors_threshold_and_positions():
    p = {"order": "forward", "procedure": "staircase"}
    recs = [
        {"expected": "1-2-3", "response": "1-2-3", "correct": True, "level": 3},
        {"expected": "4-5-6-7", "response": "4-6-5-7", "correct": False, "level": 4},  # two order errors
        {"expected": "1-2-3", "response": "1-2-8", "correct": False, "level": 3},  # one item error
    ]
    out = score(recs, p)
    m = out["metrics"]
    assert (m["span"], m["correctTrials"], m["totalScore"]) == (3, 1, 3)
    assert (m["orderErrors"], m["itemErrors"]) == (2, 1)
    assert m["itemAccuracy"] == 7 / 10
    assert m["threshold"] == 3.3  # mean(3, 4, 3) = 3.33 → 3.3
    assert m["pos1"] == 1 and m["pos2"] == 2 / 3 and "pos4" not in m  # positions seen fewer than twice are left out
    assert out["primaryMetric"] == "threshold" and out["medianRtMs"] is None


def test_pattern_variant_scores_any_order_without_order_errors():
    out = score([{"expected": "1-5-7", "response": "7-1-5", "correct": True, "level": 3}], {"order": "any", "procedure": "kessels"})
    assert out["metrics"]["itemAccuracy"] == 1 and "orderErrors" not in out["metrics"]
    assert out["primaryMetric"] == "span"


@pytest.mark.parametrize("speed,item_ms,gap_ms", [("slow", 1000, 250), ("standard", 800, 200), ("fast", 600, 150)])
def test_memory_grid_speed_scales_timing_with_js_rounding(speed, item_ms, gap_ms):
    p = memory_grid_params("intermediate", "forward", {"speed": speed})
    assert (p["itemMs"], p["gapMs"]) == (item_ms, gap_ms)
    assert memory_grid_params("beginner", None, {"speed": "fast"})["gapMs"] == 188  # 187.5 rounds half up, as in JavaScript
