import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.analytics import services
from apps.analytics.models import DistractionEvent, FocusSession
from apps.exercises.models import ProgramRun

pytestmark = pytest.mark.django_db


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_summary(auth, user, stroop_payload):
    for i in (0, 1, 8):
        auth.post("/api/v1/exercise-results/", stroop_payload(i), format="json")
    now = timezone.now()
    FocusSession.objects.create(id=uuid.uuid4(), user=user, planned_minutes=25, started_at=now - timedelta(minutes=30),
                                ended_at=now - timedelta(minutes=5), focused_seconds=1500, status="completed")
    r = auth.get("/api/v1/analytics/summary/", {"tz": "Europe/Podgorica"})
    assert r.status_code == 200
    d = r.data
    assert d["exerciseResults"] == 3 and d["focusSessions"] == 1 and d["focusedMinutes"] == 25.0
    assert d["validation"] == {"verified": 3, "mismatch": 0, "unverified": 0}
    assert d["exercises"][0]["exerciseId"] == "stroop" and d["exercises"][0]["count"] == 3
    assert d["currentStreakDays"] >= 1 and d["activeDaysLast7"] >= 1
    assert not any(k in d for k in ("brainScore", "improvement", "percentile"))


def test_summary_is_per_user(auth, auth_other, stroop_payload):
    auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
    assert auth_other.get("/api/v1/analytics/summary/").data["exerciseResults"] == 0


def test_exercise_groups_never_mix_configurations(auth, golden, stroop_payload):
    for i in range(len(golden)):
        auth.post("/api/v1/exercise-results/", stroop_payload(i), format="json")
    d = auth.get("/api/v1/analytics/exercises/stroop/").data
    assert len(d["groups"]) == 8  # 4 levels × timed/untimed
    for g in d["groups"]:
        assert g["count"] == 3 and g["taskVersion"] == 1
        values = [r["metrics"]["interference"] for r in golden if r["configKey"] == g["configKey"]]
        assert g["best"] == min(values) and g["direction"] == "lower"
        assert g["primaryMetric"] == "interference"
    assert auth.get("/api/v1/analytics/exercises/unknown/").status_code == 404


def test_trend_within_one_config(auth, golden, stroop_payload):
    for i in range(len(golden)):
        auth.post("/api/v1/exercise-results/", stroop_payload(i), format="json")
    key = "stroop|default|beginner|-"
    d = auth.get("/api/v1/analytics/trend/", {"config_key": key, "task_version": 1}).data
    assert len(d["points"]) == 3
    times = [p["completedAt"] for p in d["points"]]
    assert times == sorted(times)
    assert {p["value"] for p in d["points"]} == {r["metrics"]["interference"] for r in golden if r["configKey"] == key}
    assert auth.get("/api/v1/analytics/trend/", {"config_key": key}).status_code == 400
    assert auth.get("/api/v1/analytics/trend/", {"config_key": key, "task_version": 2}).data["points"] == []


def test_focus_buckets_use_local_day(auth, user):
    tz = services.zone("Europe/Podgorica", user)
    local_today = timezone.now().astimezone(tz).replace(hour=0, minute=30, second=0, microsecond=0)
    start = local_today  # 00:30 local = previous day in UTC during CET
    FocusSession.objects.create(id=uuid.uuid4(), user=user, planned_minutes=10, started_at=start, ended_at=start + timedelta(minutes=10),
                                focused_seconds=600, status="completed")
    d = auth.get("/api/v1/analytics/focus/", {"tz": "Europe/Podgorica"}).data
    assert d["bucket"] == "day" and len(d["buckets"]) == 7
    assert d["buckets"][-1]["start"] == local_today.date().isoformat()
    assert d["buckets"][-1]["focusedMinutes"] == 10.0
    utc = auth.get("/api/v1/analytics/focus/", {"tz": "UTC"}).data
    assert utc["buckets"][-1]["focusedMinutes"] in (0, 10.0)
    weeks = auth.get("/api/v1/analytics/focus/", {"range": "week"}).data
    assert weeks["bucket"] == "week" and len(weeks["buckets"]) == 12 and weeks["buckets"][-1]["sessions"] == 1
    assert auth.get("/api/v1/analytics/focus/", {"range": "year"}).status_code == 400


def test_distraction_patterns(auth, user):
    now = timezone.now()
    for i, (trigger, outcome) in enumerate([("phone-urge", "resisted"), ("phone-urge", "gave-in"), ("notification", "")]):
        DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at=now - timedelta(hours=i), trigger=trigger,
                                        kind="urge" if outcome else "interruption", outcome=outcome, intensity=3 if outcome else None)
    d = auth.get("/api/v1/analytics/distractions/", {"tz": "UTC"}).data
    assert d["total"] == 3
    assert d["byTrigger"][0] == {"trigger": "phone-urge", "origin": "internal", "count": 2}
    assert {"trigger": "notification", "origin": "external", "count": 1} in d["byTrigger"]
    assert d["urges"] == {"total": 2, "resisted": 1, "gaveIn": 1, "medianIntensity": 3}
    assert sum(h["count"] for h in d["byHour"]) == 3 and len(d["byHour"]) == 24
    assert "note" not in str(d)


def test_program_progress(auth, user):
    now = timezone.now()
    ProgramRun.objects.create(user=user, program_id="balanced", started_at=now - timedelta(days=1), steps=[{}, {}], completed=["a", "b"],
                              completed_at=now - timedelta(days=1))
    ProgramRun.objects.create(user=user, program_id="balanced", started_at=now, steps=[{}, {}, {}], completed=["a", None, None])
    d = auth.get("/api/v1/analytics/programs/").data
    assert d["programs"][0]["programId"] == "balanced"
    assert d["programs"][0]["started"] == 2 and d["programs"][0]["completed"] == 1 and d["programs"][0]["active"] == 1
    assert d["active"]["stepsDone"] == 1 and d["active"]["steps"] == 3


def test_analytics_require_auth(client, db):
    for path in ("summary/", "exercises/stroop/", "focus/", "distractions/", "programs/"):
        assert client.get(f"/api/v1/analytics/{path}").status_code == 403
