import uuid

import pytest

from apps.analytics.models import DistractionEvent, FocusSession

pytestmark = pytest.mark.django_db


def session(**kw):
    s = {"id": str(uuid.uuid4()), "source": "user", "goal": "Poglavlje 3", "plannedMinutes": 25, "startedAt": "2026-11-10T08:00:00.000Z",
         "endedAt": "2026-11-10T08:25:00.000Z", "focusedSeconds": 1500, "status": "completed", "rating": "good"}
    return {**s, **kw}


def interruption(sid, trigger="notification", **kw):
    return {"id": str(uuid.uuid4()), "source": "user", "at": "2026-11-10T08:10:00.000Z", "trigger": trigger, "kind": "interruption",
            "sessionId": sid, "offsetSeconds": 600, **kw}


def test_session_with_interruptions_is_atomic_and_idempotent(auth, user):
    s = session()
    body = {"session": s, "interruptions": [interruption(s["id"]), interruption(s["id"], "thought")]}
    r = auth.post("/api/v1/focus-sessions/", body, format="json")
    assert r.status_code == 201, r.data
    assert r.data["focusedSeconds"] == 1500 and r.data["source"] == "user"
    assert DistractionEvent.objects.filter(session_id=s["id"], user=user).count() == 2
    assert auth.post("/api/v1/focus-sessions/", body, format="json").status_code == 200
    assert FocusSession.objects.count() == 1 and DistractionEvent.objects.count() == 2


def test_bad_interruption_rolls_back_session(auth):
    s = session()
    bad = interruption(s["id"], trigger="aliens")
    r = auth.post("/api/v1/focus-sessions/", {"session": s, "interruptions": [bad]}, format="json")
    assert r.status_code == 400
    assert FocusSession.objects.count() == 0


def test_interruption_with_foreign_session_rejected(auth):
    s = session()
    r = auth.post("/api/v1/focus-sessions/", {"session": s, "interruptions": [interruption(str(uuid.uuid4()))]}, format="json")
    assert r.status_code == 400


def test_session_validation(auth):
    assert auth.post("/api/v1/focus-sessions/", {"session": session(endedAt="2026-11-10T07:00:00.000Z")}, format="json").status_code == 400
    assert auth.post("/api/v1/focus-sessions/", {"session": session(focusedSeconds=9000)}, format="json").status_code == 400
    assert auth.post("/api/v1/focus-sessions/", {"session": session(source="demo")}, format="json").status_code == 400


def test_session_id_owned_by_other_user_conflicts(auth, auth_other):
    s = session()
    auth.post("/api/v1/focus-sessions/", {"session": s}, format="json")
    assert auth_other.post("/api/v1/focus-sessions/", {"session": s}, format="json").status_code == 409


def test_distractions_batch_list_delete_scoped(auth, auth_other):
    urges = [
        {"id": str(uuid.uuid4()), "source": "user", "at": "2026-11-10T20:00:00.000Z", "trigger": "phone-urge", "kind": "urge",
         "outcome": "resisted", "intensity": 4, "note": "poslije večere"},
        {"id": str(uuid.uuid4()), "source": "user", "at": "2026-11-10T21:00:00.000Z", "trigger": "boredom", "kind": "urge", "outcome": "gave-in"},
    ]
    r = auth.post("/api/v1/distractions/", urges, format="json")
    assert r.status_code == 201 and len(r.data) == 2
    assert auth.post("/api/v1/distractions/", urges, format="json").data == []  # retry skips stored ids
    assert auth.get("/api/v1/distractions/").data["count"] == 2
    assert auth_other.get("/api/v1/distractions/").data["count"] == 0
    assert auth_other.delete(f"/api/v1/distractions/{urges[0]['id']}/").status_code == 404
    assert auth.delete(f"/api/v1/distractions/{urges[0]['id']}/").status_code == 204
    assert auth.get("/api/v1/distractions/").data["count"] == 1


def test_distraction_validation(auth):
    base = {"id": str(uuid.uuid4()), "source": "user", "at": "2026-11-10T20:00:00.000Z", "trigger": "phone-urge", "kind": "urge"}
    assert auth.post("/api/v1/distractions/", base, format="json").status_code == 400  # not a list
    assert auth.post("/api/v1/distractions/", [{**base, "intensity": 9}], format="json").status_code == 400
    assert auth.post("/api/v1/distractions/", [{**base, "kind": "interruption", "outcome": "resisted"}], format="json").status_code == 400


def test_program_run_upsert(auth, auth_other):
    rid = str(uuid.uuid4())
    run = {"programId": "daily-focus", "startedAt": "2026-11-10T07:00:00.000Z",
           "steps": [{"kind": "exercise", "exerciseId": "flanker", "level": "intermediate"}, {"kind": "focus", "minutes": 25}],
           "completed": [None, None]}
    r = auth.put(f"/api/v1/program-runs/{rid}/", run, format="json")
    assert r.status_code == 201, r.data
    run["completed"] = [str(uuid.uuid4()), None]
    assert auth.put(f"/api/v1/program-runs/{rid}/", run, format="json").status_code == 200
    assert auth.get("/api/v1/program-runs/").data["results"][0]["completed"][0] == run["completed"][0]
    assert auth_other.put(f"/api/v1/program-runs/{rid}/", run, format="json").status_code == 409
    assert auth_other.get(f"/api/v1/program-runs/{rid}/").status_code == 404
    assert auth.put(f"/api/v1/program-runs/{rid}/", {**run, "completed": [None]}, format="json").status_code == 400
