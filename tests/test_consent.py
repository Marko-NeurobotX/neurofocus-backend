"""Versioned research consent: decisions, history, versions, export eligibility, admin access."""

import importlib
import re
import uuid

import pytest
from django.apps import apps as django_apps
from django.contrib.auth.models import Group
from django.test import Client
from django.utils import timezone

from apps.accounts import consent
from apps.accounts.models import ConsentDocument, ConsentEvent
from apps.analytics.models import FocusSession
from apps.exercises.models import ExerciseResult
from apps.exercises.research import consenting

pytestmark = pytest.mark.django_db
URL = "/api/v1/me/consent/"


def current():
    return consent.current_document().version


def publish(version):
    ConsentDocument.objects.filter(is_current=True).update(is_current=False)
    return ConsentDocument.objects.create(version=version, title="Novi tekst", body="Promijenjen tekst.", is_current=True)


class TestApi:
    def test_starts_without_consent_and_shows_the_text(self, auth):
        d = auth.get(URL).json()
        assert d["current"]["version"] == "2026-11-v1"
        assert "dobrovoljan" in d["current"]["body"] and "Povlačenje" in d["current"]["body"]
        assert d["status"] == {"valid": False, "version": None, "grantedAt": None, "needsReconfirmation": False}
        assert d["history"] == []

    def test_grant_requires_the_version_read(self, auth):
        assert auth.post(URL, {"granted": True}, format="json").status_code == 400
        r = auth.post(URL, {"granted": True, "version": "2020-old"}, format="json")
        assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"
        r = auth.post(URL, {"granted": True, "version": current()}, format="json").json()
        assert r["status"]["valid"] is True and r["status"]["version"] == current() and r["status"]["grantedAt"]
        assert [h["action"] for h in r["history"]] == ["granted"]

    def test_withdraw_any_time_and_history_is_kept(self, auth, user):
        auth.post(URL, {"granted": True, "version": current()}, format="json")
        r = auth.post(URL, {"granted": False}, format="json").json()
        assert r["status"]["valid"] is False
        assert [h["action"] for h in r["history"]] == ["withdrawn", "granted"]
        assert [h["version"] for h in r["history"]] == [current(), current()]
        user.profile.refresh_from_db()
        assert (user.profile.research_consent, user.profile.research_consent_version, user.profile.research_consent_at) == (False, "", None)

    def test_withdrawing_without_consent_records_nothing(self, auth, user):
        auth.post(URL, {"granted": False}, format="json")
        assert ConsentEvent.objects.filter(user=user).count() == 0

    def test_a_new_version_invalidates_and_asks_again(self, auth, user):
        auth.post(URL, {"granted": True, "version": current()}, format="json")
        publish("2027-01-v2")
        d = auth.get(URL).json()
        assert d["status"]["valid"] is False and d["status"]["needsReconfirmation"] is True
        assert d["current"]["version"] == "2027-01-v2"
        assert auth.post(URL, {"granted": True, "version": "2026-11-v1"}, format="json").status_code == 409
        assert auth.post(URL, {"granted": True, "version": "2027-01-v2"}, format="json").json()["status"]["valid"] is True

    def test_profile_field_reports_valid_consent_and_writes_go_through_history(self, auth, user):
        assert auth.get("/api/v1/me/profile/").json()["researchConsent"] is False
        assert auth.patch("/api/v1/me/profile/", {"researchConsent": True}, format="json").json()["researchConsent"] is True
        assert ConsentEvent.objects.get(user=user).action == "granted"
        publish("2027-01-v2")
        assert auth.get("/api/v1/me/profile/").json()["researchConsent"] is False  # old version is not valid consent
        auth.patch("/api/v1/me/profile/", {"researchConsent": False}, format="json")
        assert list(ConsentEvent.objects.filter(user=user).values_list("action", flat=True)) == ["withdrawn", "granted"]

    def test_consent_is_per_user(self, auth, auth_other, other):
        auth.post(URL, {"granted": True, "version": current()}, format="json")
        assert auth_other.get(URL).json()["status"]["valid"] is False
        assert ConsentEvent.objects.filter(user=other).count() == 0

    def test_app_use_never_depends_on_consent(self, auth, stroop_payload):
        assert auth.post("/api/v1/exercise-results/", stroop_payload(), format="json").status_code == 201


class TestExportEligibility:
    def test_only_current_valid_consent_counts(self, user, other, auth, auth_other, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
        auth_other.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
        qs = ExerciseResult.objects.all()
        assert consenting(qs).count() == 0  # no automatic enrollment
        consent.grant(user, current())
        assert list(consenting(qs).values_list("user_id", flat=True)) == [user.pk]
        publish("2027-01-v2")
        assert consenting(qs).count() == 0  # consent to an older text is not enough
        consent.grant(user, "2027-01-v2")
        assert consenting(qs).count() == 1
        consent.withdraw(user)
        assert consenting(qs).count() == 0

    def test_no_published_text_means_no_exports(self, user):
        consent.grant(user, current())
        ConsentDocument.objects.update(is_current=False)
        assert consenting(FocusSession.objects.all()).count() == 0
        assert consent.current_document() is None


class TestLegacyMigration:
    def test_old_true_flags_are_kept_as_history_but_not_valid_consent(self, user):
        p = user.profile
        p.research_consent, p.research_consent_at = True, timezone.now()
        p.save()
        mod = importlib.import_module("apps.accounts.migrations.0003_first_consent_version")
        mod.forwards(django_apps, None)
        p.refresh_from_db()
        assert p.research_consent is False and p.research_consent_version == ""
        assert ConsentEvent.objects.get(user=user).action == "legacy_unconfirmed"
        st = consent.status(user)
        assert st["valid"] is False and st["needsReconfirmation"] is True


class TestAdmin:
    def _staff(self, make_user, *groups, superuser=False):
        u = make_user(is_staff=True, is_superuser=superuser)
        for g in groups:
            u.groups.add(Group.objects.get(name=g))
        c = Client()
        c.force_login(u)
        return c

    def test_superuser_sees_consent_history_on_the_profile(self, make_user, user):
        consent.grant(user, current())
        consent.withdraw(user)
        html = self._staff(make_user, superuser=True).get(f"/admin/accounts/profile/{user.pk}/change/").content.decode()
        assert "Istorija pristanka" in html and "Pristanak dat" in html and "Pristanak povučen" in html

    def test_researcher_cannot_open_profiles_or_histories(self, make_user, user):
        c = self._staff(make_user, "Istraživač")
        assert c.get(f"/admin/accounts/profile/{user.pk}/change/").status_code == 403
        assert c.get("/admin/accounts/consentdocument/").status_code == 200  # may read the texts
        assert c.get("/admin/exercises/exerciseresult/?valid_consent=yes").status_code == 200

    def test_support_sees_status_but_not_history(self, make_user, user):
        consent.grant(user, current())
        html = self._staff(make_user, "Podrška").get(f"/admin/accounts/profile/{user.pk}/change/").content.decode()
        assert "Istorija pristanka" not in html

    def test_consent_text_editable_only_by_superusers_and_only_before_use(self, make_user, user):
        doc = consent.current_document()
        assert self._staff(make_user, "Istraživač").post(f"/admin/accounts/consentdocument/{doc.pk}/change/", {}).status_code == 403
        su = self._staff(make_user, superuser=True)
        assert su.get(f"/admin/accounts/consentdocument/{doc.pk}/change/").status_code == 200
        consent.grant(user, doc.version)
        r = su.post(f"/admin/accounts/consentdocument/{doc.pk}/change/", {"version": doc.version, "title": "x", "body": "izmijenjeno", "published_at_0": "2026-11-15", "published_at_1": "10:00", "is_current": "on"})
        doc.refresh_from_db()
        assert doc.body != "izmijenjeno"  # a text someone agreed to is never rewritten

    def test_valid_consent_filters(self, make_user, user, other):
        consent.grant(user, current())
        c = self._staff(make_user, superuser=True)
        assert user.email in c.get("/admin/accounts/user/?valid_consent=yes").content.decode()
        assert other.email not in c.get("/admin/accounts/user/?valid_consent=yes").content.decode()
        assert other.email in c.get("/admin/accounts/user/?valid_consent=no").content.decode()


class TestAdminPresentation:
    def _su(self, make_user):
        c = Client()
        c.force_login(make_user(is_staff=True, is_superuser=True))
        return c

    def test_results_list_shows_how_many_a_research_export_would_include(self, make_user, user, auth, auth_other, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
        auth_other.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
        consent.grant(user, current())
        c = self._su(make_user)
        html = c.get("/admin/exercises/exerciseresult/").content.decode()
        assert "data-research-banner" in html and "verzija 2026-11-v1" in html
        assert re.search(r"data-eligible>1<.*data-total>2<.*data-excluded>1<", html, re.S)
        # The banner follows the list's filters.
        filtered = c.get(f"/admin/exercises/exerciseresult/?user__id__exact={user.pk}").content.decode()
        assert re.search(r"data-eligible>1<.*data-total>1<.*data-excluded>0<", filtered, re.S)
        for path in ("/admin/analytics/focussession/", "/admin/analytics/distractionevent/"):
            assert "data-research-banner" in c.get(path).content.decode()

    def test_export_file_name_states_exclusions(self, make_user, user, auth, auth_other, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
        auth_other.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
        consent.grant(user, current())
        ids = [str(i) for i in ExerciseResult.objects.values_list("pk", flat=True)]
        r = self._su(make_user).post("/admin/exercises/exerciseresult/", {"action": "export_results_csv", "_selected_action": ids})
        assert 'izostavljeno-1.csv"' in r["Content-Disposition"]
        assert r["X-Excluded-Without-Consent"] == "1"

    def test_dashboard_uses_montenegrin_names_and_consent_card(self, make_user, user, auth, stroop_payload):
        recent = (timezone.now() - timezone.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        auth.post("/api/v1/exercise-results/", stroop_payload(0, startedAt=recent, completedAt=recent), format="json")
        consent.grant(user, current())
        publish("2027-01-v2")
        html = self._su(make_user).get("/admin/?range=7").content.decode()
        assert "Stroop izazov" in html and "Istraživanje" in html
        assert re.search(r"Važeći pristanak \(trenutna verzija\)</span><span[^>]*>0<", html)
        assert re.search(r"čeka potvrdu\)</span><span[^>]*>1<", html)

    def test_results_list_shows_exercise_names(self, make_user, auth, stroop_payload):
        auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
        assert "Stroop izazov" in self._su(make_user).get("/admin/exercises/exerciseresult/").content.decode()


def test_unfold_interface_is_in_montenegrin(make_user):
    c = Client()
    c.force_login(make_user(is_staff=True, is_superuser=True))
    html = c.get("/admin/exercises/exerciseresult/").content.decode()
    assert "Pretraga…" in html and "Nema rezultata" in html and "Filteri" in html
    assert "Type to search" not in html and "No results found" not in html
    login = Client().get("/admin/login/").content.decode()
    assert "Dobro došli nazad u" in login and "Welcome back to" not in login
