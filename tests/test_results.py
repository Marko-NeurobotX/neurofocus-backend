import copy
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.exercises.models import ExerciseResult, ExerciseTaskVersion, ExerciseTrial
from apps.exercises.scoring import SCORERS

pytestmark = pytest.mark.django_db
URL = "/api/v1/exercise-results/"


def post(c, payload):
    return c.post(URL, payload, format="json")


def test_create_stroop_is_verified(auth, user, stroop_payload):
    p = stroop_payload()
    r = post(auth, p)
    assert r.status_code == 201, r.data
    assert r.data["id"] == p["id"]
    assert r.data["validation"] == {"status": "verified", "notes": []}
    assert r.data["configKey"] == p["configKey"]
    assert r.data["startedAt"] == p["startedAt"]  # ms + 'Z' round-trip
    res = ExerciseResult.objects.get(pk=p["id"])
    assert res.user == user and res.trial_count == 24 and res.trials.count() == 24
    assert res.configuration.config_key == p["configKey"]
    assert res.server_metrics["interference"] == p["metrics"]["interference"]


def test_detail_returns_trials_in_frontend_shape(auth, stroop_payload):
    p = stroop_payload()
    post(auth, p)
    r = auth.get(f"{URL}{p['id']}/")
    assert r.status_code == 200
    assert r.data["trials"] == p["trials"]  # byte-for-byte TrialRecord round-trip
    assert r.data["metrics"] == p["metrics"]


def test_duplicate_same_payload_is_idempotent(auth, stroop_payload):
    p = stroop_payload()
    assert post(auth, p).status_code == 201
    r = post(auth, p)
    assert r.status_code == 200
    assert ExerciseResult.objects.filter(pk=p["id"]).count() == 1
    assert ExerciseTrial.objects.filter(result_id=p["id"]).count() == 24


def test_same_id_different_payload_conflicts(auth, stroop_payload):
    p = stroop_payload()
    post(auth, p)
    q = copy.deepcopy(p)
    q["interruptions"] = 3
    r = post(auth, q)
    assert r.status_code == 409
    assert r.data["error"]["code"] == "conflict"


def test_other_users_id_conflicts_without_leaking(auth, auth_other, stroop_payload):
    p = stroop_payload()
    post(auth, p)
    r = post(auth_other, p)
    assert r.status_code == 409
    assert "trials" not in r.data


def test_requires_authentication(client, stroop_payload):
    r = post(client, stroop_payload())
    assert r.status_code == 403
    assert r.data["error"]["code"] == "unauthorized"


def test_demo_source_rejected(auth, stroop_payload):
    r = post(auth, stroop_payload(source="demo"))
    assert r.status_code == 400 and "source" in r.data["error"]["fields"]


@pytest.mark.parametrize(
    "mutate,field",
    [
        (lambda p: p.update(schemaVersion=2), "schemaVersion"),
        (lambda p: p.update(id="not-a-uuid"), "id"),
        (lambda p: p.update(startedAt="2026-11-01 09:00:00"), "startedAt"),
        (lambda p: p.update(completedAt="2020-01-01T00:00:00.000Z"), "completedAt"),
        (lambda p: p.update(configKey="stroop|default|beginner"), "configKey"),
        (lambda p: p.update(configKey="flanker|default|beginner|-"), "configKey"),
        (lambda p: p.update(exerciseId="nope"), "exerciseId"),
        (lambda p: p.update(taskVersion=9), "taskVersion"),
        (lambda p: p.update(accuracy=1.4), "accuracy"),
        (lambda p: p.update(accuracy=0.5), "accuracy"),
        (lambda p: p["metrics"].pop("interference"), "primaryMetric"),
        (lambda p: p["trials"][0].update(outcome="hit"), "trials"),
        (lambda p: p["trials"][0].update(responseMode="swipe"), "trials"),
        (lambda p: p["trials"][0].update(rtMs="fast"), "trials"),
        (lambda p: p["trials"][1].update(index=0), "trials"),
        (lambda p: p["difficulty"].update(level="expert"), "difficulty"),
        (lambda p: p["difficulty"]["params"].update(colors=6), "trials"),
    ],
)
def test_contract_violations_are_400(auth, stroop_payload, mutate, field):
    p = stroop_payload()
    mutate(p)
    r = post(auth, p)
    assert r.status_code == 400, r.data
    assert r.data["error"]["code"] == "validation"
    assert field in r.data["error"]["fields"], r.data
    assert ExerciseResult.objects.count() == 0


def _flip_first_correct(p):
    t = next(t for t in p["trials"] if t["correct"])
    t["correct"] = False  # response still equals expected → contradiction


@pytest.mark.parametrize(
    "mutate",
    [
        _flip_first_correct,
        lambda p: p["trials"][0].update(expected="purple"),
        lambda p: p["trials"][0]["stimulusData"].update(ink="black"),
        lambda p: p["trials"][0].update(condition="congruent" if p["trials"][0]["condition"] != "congruent" else "neutral"),
        lambda p: p["trials"][0].update(response="magenta"),
        lambda p: p["trials"].pop(),
        lambda p: p["trials"][0].update(level=4),
    ],
)
def test_stroop_trial_contradictions_are_rejected(auth, stroop_payload, mutate):
    p = stroop_payload()
    mutate(p)
    # Keep top-level accuracy consistent so only the Stroop checks can fail.
    scored = [t for t in p["trials"] if t["scored"]]
    p["accuracy"] = sum(t["correct"] for t in scored) / len(scored)
    r = post(auth, p)
    assert r.status_code == 400, r.data
    assert "trials" in r.data["error"]["fields"]


def test_migrated_v2_neutral_label_is_accepted(auth, stroop_payload):
    p = stroop_payload()
    for t in p["trials"]:
        if t["condition"] == "neutral":
            t["stimulusData"]["word"] = "XXXX"
    r = post(auth, p)
    assert r.status_code == 201, r.data
    assert r.data["validation"]["status"] == "verified"


def test_tampered_metric_is_stored_as_mismatch(auth, stroop_payload):
    p = stroop_payload()
    p["metrics"]["interference"] = -500
    r = post(auth, p)
    assert r.status_code == 201
    assert r.data["validation"]["status"] == "mismatch"
    assert any("interference" in n for n in r.data["validation"]["notes"])
    res = ExerciseResult.objects.get(pk=p["id"])
    assert res.metrics["interference"] == -500  # the client's claim is kept…
    assert res.server_metrics["interference"] != -500  # …next to the server's own value


def test_task_version_without_a_server_port_is_unverified(auth):
    # Every v1 exercise is ported; a newer task version is stored unverified until its scorer exists.
    ExerciseTaskVersion.objects.create(exercise_id="pattern-recognition", version=2)
    p = {
        "id": str(uuid.uuid4()), "schemaVersion": 3, "taskVersion": 2, "source": "user", "exerciseId": "pattern-recognition",
        "sessionId": str(uuid.uuid4()), "difficulty": {"level": "beginner", "params": {"trials": 2}, "options": {}},
        "configKey": "pattern-recognition|default|beginner|-", "seed": 1, "startedAt": "2026-11-01T09:00:00.000Z",
        "completedAt": "2026-11-01T09:01:00.000Z", "durationMs": 60000, "interruptions": 0,
        "trials": [
            {"index": 0, "block": 0, "condition": "congruent", "stimulus": "<<<<<", "responseMode": "choice", "scored": True,
             "expected": "left", "response": "left", "correct": True, "rtMs": 400, "outcome": "correct"},
            {"index": 1, "block": 0, "condition": "incongruent", "stimulus": ">><>>", "responseMode": "choice", "scored": True,
             "expected": "left", "response": "right", "correct": False, "rtMs": 500, "outcome": "incorrect"},
        ],
        "metrics": {"searchSlope": 100}, "primaryMetric": "searchSlope", "accuracy": 0.5, "medianRtMs": 400,
    }
    r = post(auth, p)
    assert r.status_code == 201, r.data
    assert r.data["validation"]["status"] == "unverified"
    assert ExerciseResult.objects.get(pk=p["id"]).server_metrics is None


def test_transaction_is_atomic(auth, stroop_payload, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(ExerciseTrial.objects, "bulk_create", boom)
    p = stroop_payload()
    auth.raise_request_exception = False
    r = post(auth, p)
    assert r.status_code == 500 and r.json()["error"]["code"] == "server_error"  # JSON, no internals
    assert ExerciseResult.objects.count() == 0
    assert ExerciseTrial.objects.count() == 0


def test_insert_uses_bulk_trials(auth, stroop_payload):
    with CaptureQueriesContext(connection) as q:
        assert post(auth, stroop_payload(4)).status_code == 201  # 48 adaptive trials
    inserts = [x for x in q.captured_queries if x["sql"].startswith('INSERT INTO "exercises_exercisetrial"')]
    assert len(inserts) == 1


class TestIsolationAndListing:
    def test_list_is_scoped_to_user(self, auth, auth_other, stroop_payload):
        a, b = stroop_payload(0), stroop_payload(1)
        post(auth, a)
        post(auth_other, b)
        ids = [r["id"] for r in auth.get(URL).data["results"]]
        assert ids == [a["id"]]
        assert auth.get(f"{URL}{b['id']}/").status_code == 404
        assert auth.get(f"{URL}{uuid.uuid4()}/").status_code == 404

    def test_filters_and_pagination(self, auth, golden, stroop_payload):
        for i in range(len(golden)):
            post(auth, stroop_payload(i))
        all_ = auth.get(URL, {"page_size": 5})
        assert all_.data["count"] == 24 and len(all_.data["results"]) == 5 and all_.data["next"]
        assert "trials" not in all_.data["results"][0]
        assert auth.get(URL, {"level": "adaptive"}).data["count"] == 6
        assert auth.get(URL, {"config_key": "stroop|default|advanced|timed=true"}).data["count"] == 3
        assert auth.get(URL, {"exercise": "flanker"}).data["count"] == 0
        assert auth.get(URL, {"task_version": 1, "validation": "verified"}).data["count"] == 24
        cut = "2026-11-02T00:00:00.000Z"
        later = sum(1 for g in golden if g["completedAt"] >= cut)
        assert 0 < later < 24
        assert auth.get(URL, {"from": cut}).data["count"] == later
        assert auth.get(URL, {"to": cut}).data["count"] == 24 - later
        assert auth.get(URL, {"from": "yesterday"}).status_code == 400
        assert auth.get(URL, {"task_version": "x"}).status_code == 400
        assert auth.get(URL, {"page": 99}).status_code == 404
        times = [r["completedAt"] for r in auth.get(URL, {"page_size": 200}).data["results"]]
        assert times == sorted(times, reverse=True)


def test_exercise_catalogue(client, db):
    r = client.get("/api/v1/exercises/")
    assert r.status_code == 200
    assert len(r.data) == 12
    by_id = {e["id"]: e for e in r.data}
    assert by_id["stroop"]["serverScoring"] is True and by_id["flanker"]["serverScoring"] is True
    assert {e["id"] for e in r.data if e["serverScoring"]} == {ex for ex, _ in SCORERS}
    assert by_id["n-back"]["variants"] == ["position", "symbol"]
