import pytest
from django.conf import settings
from rest_framework.test import APIClient

from apps.accounts.models import Preferences, Profile, User
from apps.exercises.models import ExerciseResult

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db


def register(client, email="nova@example.test", password=PASSWORD, **extra):
    return client.post("/api/v1/auth/register/", {"email": email, "password": password, **extra}, format="json")


def test_register_creates_user_profile_preferences_and_logs_in(client):
    r = register(client, email="Nova@Example.test", name="Nova")
    assert r.status_code == 201, r.data
    assert r.data["email"] == "nova@example.test"
    assert r.data["profile"]["name"] == "Nova"
    assert r.data["preferences"]["theme"] == "light"
    assert r.data["roles"] == ["user"]
    u = User.objects.get(email="nova@example.test")
    assert Profile.objects.filter(user=u).exists() and Preferences.objects.filter(user=u).exists()
    assert client.get("/api/v1/me/").status_code == 200


def test_session_cookie_is_httponly(client):
    r = register(client)
    cookie = r.cookies[settings.SESSION_COOKIE_NAME]
    assert cookie["httponly"]
    assert cookie["samesite"] == "Lax"
    assert "token" not in r.data  # nothing a client could stash in localStorage


@pytest.mark.parametrize(
    "payload,field",
    [
        ({"email": "x@example.test", "password": "kratka"}, "password"),
        ({"email": "x@example.test", "password": "1234567890"}, "password"),
        ({"email": "not-an-email", "password": PASSWORD}, "email"),
    ],
)
def test_register_validation(client, payload, field):
    r = client.post("/api/v1/auth/register/", payload, format="json")
    assert r.status_code == 400
    assert r.data["error"]["code"] == "validation"
    assert field in r.data["error"]["fields"]


def test_register_duplicate_email_case_insensitive(client, user):
    r = register(client, email="ANA@example.test")
    assert r.status_code == 400
    assert "email" in r.data["error"]["fields"]


def test_login_logout(client, user):
    r = client.post("/api/v1/auth/login/", {"email": "ana@example.test", "password": PASSWORD}, format="json")
    assert r.status_code == 200
    assert r.data["id"] == str(user.id)
    assert client.get("/api/v1/me/").status_code == 200
    assert client.post("/api/v1/auth/logout/").status_code == 204
    r = client.get("/api/v1/me/")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("email,password", [("ana@example.test", "pogresna-lozinka"), ("nema@example.test", PASSWORD)])
def test_invalid_credentials_same_message(client, user, email, password):
    r = client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")
    assert r.status_code == 400
    assert r.data["error"]["message"] == "Pogrešan email ili lozinka."


def test_inactive_user_cannot_login(client, make_user):
    make_user("off@example.test", is_active=False)
    r = client.post("/api/v1/auth/login/", {"email": "off@example.test", "password": PASSWORD}, format="json")
    assert r.status_code == 400


def test_login_is_throttled(client, user):
    codes = [client.post("/api/v1/auth/login/", {"email": "ana@example.test", "password": "x" * 12}, format="json").status_code for _ in range(12)]
    assert codes[-1] == 429


class TestCsrf:
    def csrf_client(self):
        c = APIClient(enforce_csrf_checks=True)
        token = c.get("/api/v1/auth/csrf/").data["csrfToken"]
        return c, token

    def test_login_without_token_is_rejected(self, user):
        c = APIClient(enforce_csrf_checks=True)
        r = c.post("/api/v1/auth/login/", {"email": "ana@example.test", "password": PASSWORD}, format="json")
        assert r.status_code == 403
        assert r.data["error"]["code"] == "csrf"

    def test_register_without_token_is_rejected(self):
        c = APIClient(enforce_csrf_checks=True)
        assert register(c).status_code == 403

    def test_login_with_token(self, user):
        c, token = self.csrf_client()
        r = c.post("/api/v1/auth/login/", {"email": "ana@example.test", "password": PASSWORD}, format="json", HTTP_X_CSRFTOKEN=token)
        assert r.status_code == 200

    def test_authenticated_writes_need_token(self, user, stroop_payload):
        c, token = self.csrf_client()
        c.post("/api/v1/auth/login/", {"email": "ana@example.test", "password": PASSWORD}, format="json", HTTP_X_CSRFTOKEN=token)
        token = c.cookies["csrftoken"].value  # rotated on login
        assert c.patch("/api/v1/me/preferences/", {"theme": "dark"}, format="json").status_code == 403
        assert c.post("/api/v1/exercise-results/", stroop_payload(), format="json").status_code == 403
        assert c.patch("/api/v1/me/preferences/", {"theme": "dark"}, format="json", HTTP_X_CSRFTOKEN=token).status_code == 200
        assert c.get("/api/v1/me/").status_code == 200  # safe methods need no token


def test_password_change_keeps_session(auth, user):
    r = auth.post("/api/v1/auth/password/", {"currentPassword": PASSWORD, "newPassword": "nova-duga-lozinka-7"}, format="json")
    assert r.status_code == 204
    assert auth.get("/api/v1/me/").status_code == 200
    user.refresh_from_db()
    assert user.check_password("nova-duga-lozinka-7")


def test_password_change_wrong_current(auth):
    r = auth.post("/api/v1/auth/password/", {"currentPassword": "nije-ta", "newPassword": "nova-duga-lozinka-7"}, format="json")
    assert r.status_code == 400 and "currentPassword" in r.data["error"]["fields"]


def test_profile_and_preferences_patch(auth, user):
    r = auth.patch("/api/v1/me/profile/", {"name": "Ana", "goals": ["study", "study", "deep-work"], "timezone": "Europe/Belgrade"}, format="json")
    assert r.status_code == 200
    assert r.data["goals"] == ["study", "deep-work"]
    assert "staff_note" not in r.data and "staffNote" not in r.data
    assert auth.patch("/api/v1/me/profile/", {"goals": ["nepoznat"]}, format="json").status_code == 400
    assert auth.patch("/api/v1/me/profile/", {"timezone": "Mars/Olympus"}, format="json").status_code == 400
    r = auth.patch("/api/v1/me/preferences/", {"defaultFocusMinutes": 50, "highContrast": True}, format="json")
    assert r.status_code == 200 and r.data["defaultFocusMinutes"] == 50 and r.data["highContrast"] is True
    assert auth.patch("/api/v1/me/preferences/", {"theme": "neon"}, format="json").status_code == 400


def test_research_consent_timestamp(auth, user):
    auth.patch("/api/v1/me/profile/", {"researchConsent": True}, format="json")
    user.profile.refresh_from_db()
    assert user.profile.research_consent and user.profile.research_consent_at
    auth.patch("/api/v1/me/profile/", {"researchConsent": False}, format="json")
    user.profile.refresh_from_db()
    assert user.profile.research_consent_at is None


def test_export_contains_only_own_data(auth, auth_other, stroop_payload):
    auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
    auth_other.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
    r = auth.get("/api/v1/me/export/")
    assert r.status_code == 200
    assert "attachment" in r["Content-Disposition"]
    data = r.data["data"]
    assert set(data) == {"profile", "preferences", "sessions", "distractions", "exerciseResults", "programRuns"}
    assert len(data["exerciseResults"]) == 1
    assert len(data["exerciseResults"][0]["trials"]) == 24


def test_delete_account_requires_password_and_cascades(auth, user, stroop_payload):
    auth.post("/api/v1/exercise-results/", stroop_payload(), format="json")
    assert auth.delete("/api/v1/me/", {"password": "pogresna"}, format="json").status_code == 400
    assert User.objects.filter(pk=user.pk).exists()
    assert auth.delete("/api/v1/me/", {"password": PASSWORD}, format="json").status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()
    assert ExerciseResult.objects.count() == 0
    assert auth.get("/api/v1/me/").status_code == 403


def test_clear_my_data_keeps_account(auth, auth_other, user, stroop_payload):
    auth.post("/api/v1/exercise-results/", stroop_payload(0), format="json")
    auth_other.post("/api/v1/exercise-results/", stroop_payload(1), format="json")
    auth.patch("/api/v1/me/profile/", {"name": "Ana", "researchConsent": True}, format="json")
    auth.patch("/api/v1/me/preferences/", {"theme": "dark"}, format="json")
    assert auth.delete("/api/v1/me/data/").status_code == 204
    assert ExerciseResult.objects.filter(user=user).count() == 0
    assert ExerciseResult.objects.count() == 1  # other user untouched
    me = auth.get("/api/v1/me/").data
    assert me["profile"]["name"] == "" and me["preferences"]["theme"] == "light"
    assert me["profile"]["researchConsent"] is True  # consent is an account decision, not "data"
