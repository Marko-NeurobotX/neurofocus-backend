"""Dashboard/state endpoints, admin statistics and consent-restricted research exports."""

import uuid
from datetime import timedelta

import pytest

from apps.accounts import consent
from django.test import Client
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.analytics.dashboard import admin_stats, chart_options
from apps.analytics.models import DistractionEvent, FocusSession
from apps.exercises.models import ExerciseResult, ProgramRun
from apps.exercises.research import participant

pytestmark = pytest.mark.django_db


def focus(user, minutes_ago=30, seconds=1500, status="completed"):
    start = timezone.now() - timedelta(minutes=minutes_ago)
    return FocusSession.objects.create(id=uuid.uuid4(), user=user, planned_minutes=25, started_at=start, ended_at=start + timedelta(seconds=seconds),
                                       focused_seconds=seconds, status=status)


class TestState:
    def test_state_has_no_trials_and_export_has_them(self, auth, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
        state = auth.get("/api/v1/me/state/").json()
        assert state["trialsIncluded"] is False
        r = state["data"]["exerciseResults"][0]
        assert "trials" not in r and r["trialCount"] == 24 and r["validation"]["status"] == "verified"
        full = auth.get("/api/v1/me/export/").json()
        assert len(full["data"]["exerciseResults"][0]["trials"]) == 24

    def test_state_is_much_smaller(self, auth, golden, stroop_payload):
        for i in range(6):
            auth.post("/api/v1/exercise-results/", stroop_payload(i), format="json")
        assert len(auth.get("/api/v1/me/state/").content) * 5 < len(auth.get("/api/v1/me/export/").content)

    def test_state_isolated(self, auth, auth_other, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
        assert auth_other.get("/api/v1/me/state/").json()["data"]["exerciseResults"] == []

    def test_state_requires_auth(self, client):
        assert client.get("/api/v1/me/state/").status_code == 403


class TestUserAnalytics:
    def test_empty_history(self, auth):
        o = auth.get("/api/v1/analytics/overview/").json()
        assert o["summary"]["exerciseResults"] == 0 and o["recentResults"] == [] and o["week"]["exercises"] == 0
        a = auth.get("/api/v1/analytics/activity/").json()
        assert len(a["buckets"]) == 7 and a["totals"] == {"exercises": 0, "focusSessions": 0, "focusedMinutes": 0, "activeBuckets": 0}
        t = auth.get("/api/v1/analytics/trend/", {"config_key": "stroop|default|beginner|-", "task_version": 1}).json()
        assert t["count"] == 0 and t["comparable"] is False and t["minimumForTrend"] == 2

    def test_overview_and_activity(self, auth, user, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
        auth.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
        # Started now, not 30 minutes ago: just after midnight on a Monday that would be last week's bucket.
        focus(user, minutes_ago=0)
        DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at=timezone.now(), trigger="noise", kind="urge", outcome="resisted")
        o = auth.get("/api/v1/analytics/overview/", {"tz": "Europe/Podgorica"}).json()
        assert o["summary"]["exerciseResults"] == 2
        assert [r["exerciseId"] for r in o["recentResults"]] == ["stroop", "stroop"]
        assert {"validation", "configKey", "taskVersion", "value"} <= set(o["recentResults"][0])
        assert "trials" not in o["recentResults"][0]
        assert o["balance"]["urges"] == {"total": 1, "resisted": 1, "gaveIn": 0, "medianIntensity": None}
        assert o["week"]["focusSessions"] == 1 and o["week"]["focusedMinutes"] == 25.0
        a = auth.get("/api/v1/analytics/activity/", {"range": "week"}).json()
        assert a["bucket"] == "week" and len(a["buckets"]) == 12 and a["buckets"][-1]["focusSessions"] == 1
        assert auth.get("/api/v1/analytics/activity/", {"range": "year"}).status_code == 400

    def test_trend_compares_only_one_configuration(self, auth, stroop_payload, golden):
        key = golden[0]["configKey"]
        same = [i for i, g in enumerate(golden) if g["configKey"] == key]
        auth.post("/api/v1/exercise-results/", stroop_payload(same[0]), format="json")
        one = auth.get("/api/v1/analytics/trend/", {"config_key": key, "task_version": 1}).json()
        assert one["count"] == 1 and one["comparable"] is False
        auth.post("/api/v1/exercise-results/", stroop_payload(same[1]), format="json")
        other = next(i for i, g in enumerate(golden) if g["configKey"] != key)
        auth.post("/api/v1/exercise-results/", stroop_payload(other), format="json")
        two = auth.get("/api/v1/analytics/trend/", {"config_key": key, "task_version": 1}).json()
        assert two["count"] == 2 and two["comparable"] is True and two["exerciseId"] == "stroop"
        assert all("accuracy" in p and "medianRtMs" in p for p in two["points"])
        groups = auth.get("/api/v1/analytics/exercises/stroop/").json()["groups"]
        assert {g["configKey"]: g["comparable"] for g in groups} == {key: True, golden[other]["configKey"]: False}

    def test_new_endpoints_isolated(self, auth, auth_other, user, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
        focus(user)
        assert auth_other.get("/api/v1/analytics/overview/").json()["summary"]["exerciseResults"] == 0
        assert auth_other.get("/api/v1/analytics/activity/").json()["totals"]["focusSessions"] == 0

    def test_history_pagination_and_filters(self, auth, golden, stroop_payload):
        for i in range(len(golden)):
            auth.post("/api/v1/exercise-results/", stroop_payload(i), format="json")
        p1 = auth.get("/api/v1/exercise-results/", {"exercise": "stroop", "page_size": 10}).json()
        p3 = auth.get("/api/v1/exercise-results/", {"exercise": "stroop", "page_size": 10, "page": 3}).json()
        assert p1["count"] == 24 and len(p1["results"]) == 10 and len(p3["results"]) == 4 and p3["next"] is None
        assert "trials" not in p1["results"][0]
        assert auth.get("/api/v1/exercise-results/", {"level": "advanced"}).json()["count"] == 6


class TestAdminStats:
    def test_counts_and_rates(self, make_user, user, other, stroop_payload, auth):
        recent = lambda m: (timezone.now() - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731
        auth.post("/api/v1/exercise-results/", stroop_payload(0, startedAt=recent(40), completedAt=recent(30)), format="json")
        auth.post("/api/v1/exercise-results/", stroop_payload(1, startedAt=recent(20), completedAt=recent(10)), format="json")
        focus(user, seconds=1200, status="completed")
        focus(other, seconds=600, status="ended-early")
        old = focus(other, minutes_ago=60 * 24 * 20)  # outside a 7-day window
        DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at=timezone.now(), trigger="noise", kind="interruption")
        now = timezone.now()
        ProgramRun.objects.create(user=user, program_id="balanced", started_at=now, steps=[{}], completed=["x"], completed_at=now)
        ProgramRun.objects.create(user=other, program_id="balanced", started_at=now, steps=[{}], completed=[None], abandoned_at=now)
        ProgramRun.objects.create(user=other, program_id="daily-focus", started_at=now, steps=[{}], completed=[None])
        make_user(is_staff=True)  # staff are not counted as users

        s = admin_stats(7)
        assert s["users"] == {"total": 2, "new": 2, "active": 2, "consenting": 0}
        assert s["results"]["inRange"] == 2 and s["results"]["mostUsed"] == "stroop"
        assert s["results"]["status"]["verified"] == 2
        assert s["focus"] == {"sessions": 2, "hours": 0.5, "avgMinutes": 15.0, "completedRate": 50.0, "interruptionsPerSession": 0.5}
        assert s["programs"] == {"started": 3, "completed": 1, "abandoned": 1, "completedRate": 33.3}
        assert len(s["series"]["labels"]) == 7 and sum(s["series"]["results"]) == 2 and sum(s["series"]["focus"]) == 2
        assert sum(admin_stats(30)["series"]["focus"]) == 3  # the 20-day-old session counts in 30 days
        assert old.pk

    def test_chart_options_fix_the_hairline_bars(self):
        import json

        o = json.loads(chart_options())
        assert o["plugins"]["legend"]["display"] is True
        assert o["datasets"]["bar"]["maxBarThickness"] >= 20
        assert o["scales"]["y"]["beginAtZero"] is True and o["scales"]["y"]["ticks"]["precision"] == 0
        assert "grouped" not in o  # Chart.js default: bars side by side, not stacked over each other
        assert json.loads(chart_options(horizontal=True))["indexAxis"] == "y"

    @pytest.mark.parametrize("days", [7, 14, 30])
    def test_dashboard_ranges_render(self, make_user, days, auth, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
        c = Client()
        c.force_login(make_user(is_staff=True, is_superuser=True))
        html = c.get(f"/admin/?range={days}").content.decode()
        assert f'data-range="{days}" aria-current="page"' in html
        assert "Programi vježbanja" in html and "Fokus sesije" in html and "maxBarThickness" in html.replace("&quot;", '"')

    def test_bad_range_falls_back(self, make_user):
        c = Client()
        c.force_login(make_user(is_staff=True, is_superuser=True))
        assert 'data-range="14" aria-current="page"' in c.get("/admin/?range=999").content.decode()


class TestResearchExports:
    def _staff(self, make_user, group="Istraživač"):
        u = make_user(is_staff=True)
        u.groups.add(Group.objects.get(name=group))
        c = Client()
        c.force_login(u)
        return c

    def test_focus_and_distraction_exports_are_consent_restricted_and_pseudonymous(self, make_user, user, other):
        consent.grant(user, consent.current_document().version)
        mine, theirs = focus(user), focus(other)
        mine.goal = "privatni cilj"
        mine.save()
        e1 = DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at=timezone.now(), trigger="stress", kind="urge", note="tajna bilješka")
        e2 = DistractionEvent.objects.create(id=uuid.uuid4(), user=other, at=timezone.now(), trigger="stress", kind="urge")
        c = self._staff(make_user)
        r = c.post("/admin/analytics/focussession/", {"action": "export_research_csv", "_selected_action": [str(mine.pk), str(theirs.pk)]})
        body = b"".join(r.streaming_content).decode()
        assert r["X-Excluded-Without-Consent"] == "1" and len(body.strip().splitlines()) == 2
        assert participant(user.pk) in body and "privatni cilj" not in body and user.email not in body
        r = c.post("/admin/analytics/distractionevent/", {"action": "export_research_csv", "_selected_action": [str(e1.pk), str(e2.pk)]})
        body = b"".join(r.streaming_content).decode()
        assert r["X-Excluded-Without-Consent"] == "1" and "tajna bilješka" not in body and len(body.strip().splitlines()) == 2

    def test_support_role_cannot_export(self, make_user, user):
        s = focus(user)
        r = self._staff(make_user, "Podrška").post("/admin/analytics/focussession/", {"action": "export_research_csv", "_selected_action": [str(s.pk)]})
        assert not r.get("Content-Type", "").startswith("text/csv")

    def test_participant_codes_are_stable_and_distinct(self, user, other):
        assert participant(user.pk) == participant(user.pk) != participant(other.pk)
        assert str(user.pk) not in participant(user.pk)

    def test_user_filter_on_results(self, make_user, user, auth, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
        c = Client()
        c.force_login(make_user(is_staff=True, is_superuser=True))
        r = c.get(f"/admin/exercises/exerciseresult/?user__id__exact={user.pk}")
        assert r.status_code == 200 and ExerciseResult.objects.filter(user=user).count() == 1


class TestConsistency:
    def test_endpoints_agree_on_the_same_quantities(self, auth, user, stroop_payload):
        recent = lambda m: (timezone.now() - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731
        for i, m in enumerate([30, 90, 60 * 30]):  # two this week, one 30 hours ago
            auth.post("/api/v1/exercise-results/", stroop_payload(i, startedAt=recent(m + 5), completedAt=recent(m)), format="json")
        focus(user, minutes_ago=40, seconds=1500)
        focus(user, minutes_ago=200, seconds=600)
        for i in range(3):
            DistractionEvent.objects.create(id=uuid.uuid4(), user=user, at=timezone.now() - timedelta(hours=i), trigger="stress", kind="urge", outcome="resisted")

        overview = auth.get("/api/v1/analytics/overview/", {"tz": "UTC"}).json()
        activity = auth.get("/api/v1/analytics/activity/", {"range": "7d", "tz": "UTC"}).json()
        listed = auth.get("/api/v1/exercise-results/").json()["count"]
        distractions = auth.get("/api/v1/analytics/distractions/", {"days": 7, "tz": "UTC"}).json()
        state = auth.get("/api/v1/me/state/").json()["data"]

        assert overview["summary"]["exerciseResults"] == listed == len(state["exerciseResults"]) == 3
        assert overview["week"] == activity["totals"]
        assert activity["totals"]["exercises"] == sum(b["exercises"] for b in activity["buckets"]) == 3
        assert overview["summary"]["focusedMinutes"] == round(sum(s["focusedSeconds"] for s in state["sessions"]) / 60, 1) == 35.0
        assert activity["totals"]["focusedMinutes"] == 35.0
        assert overview["balance"]["total"] == distractions["total"] == sum(t["count"] for t in distractions["byTrigger"]) == 3
        assert sum(h["count"] for h in distractions["byHour"]) == 3
        assert overview["summary"]["validation"]["verified"] == 3
