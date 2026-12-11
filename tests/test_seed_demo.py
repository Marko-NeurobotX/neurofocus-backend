"""
seed_demo loads the SYNTHETIC demo dataset through the same validation and server
re-scoring as the API, and removes only demo accounts (domain demo.neurofocus.test).
"""

import copy
import json
import uuid
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import Profile, User
from apps.analytics.models import DistractionEvent, FocusSession
from apps.exercises.models import ExerciseResult

pytestmark = pytest.mark.django_db
FIXTURES = Path(__file__).parent / "fixtures"


def dataset(tmp_path, email="demo-01@demo.neurofocus.test", synthetic=True):
    results = []
    for name in ("stroop", "memory-grid"):
        r = copy.deepcopy(json.loads((FIXTURES / f"{name}_golden.json").read_text())["results"][0])
        r["id"], r["sessionId"] = str(uuid.uuid4()), str(uuid.uuid4())
        results.append(r)
    sid = str(uuid.uuid4())
    user = {
        "key": "demo-01", "email": email, "name": "Demo 01", "goals": ["study"],
        "joinedAt": "2026-11-01T08:00:00.000Z", "onboardedAt": "2026-11-01T09:00:00.000Z", "researchConsent": True,
        "results": results,
        "focusSessions": [{"id": sid, "goal": "Učenje", "plannedMinutes": 25, "startedAt": "2026-11-02T10:00:00.000Z",
                           "endedAt": "2026-11-02T10:25:00.000Z", "focusedSeconds": 1500, "status": "completed", "rating": "good"}],
        "distractions": [
            {"id": str(uuid.uuid4()), "at": "2026-11-02T10:10:00.000Z", "trigger": "noise", "kind": "interruption", "sessionId": sid, "offsetSeconds": 600},
            {"id": str(uuid.uuid4()), "at": "2026-11-02T18:00:00.000Z", "trigger": "social", "kind": "urge", "outcome": "resisted", "intensity": 3},
        ],
    }
    path = tmp_path / "demo.json"
    path.write_text(json.dumps({"synthetic": synthetic, "users": [user]}))
    return path


def test_loads_verified_results_and_marks_the_account_synthetic(tmp_path):
    call_command("seed_demo", file=str(dataset(tmp_path)))
    user = User.objects.get(email="demo-01@demo.neurofocus.test")
    assert not user.has_usable_password()  # no DEMO_PASSWORD → nobody can sign in
    assert list(ExerciseResult.objects.filter(user=user).values_list("validation_status", flat=True)) == ["verified", "verified"]
    assert FocusSession.objects.filter(user=user).count() == 1 and DistractionEvent.objects.filter(user=user).count() == 2
    profile = Profile.objects.get(user=user)
    assert profile.name == "Demo 01" and "SINTETIČKI" in profile.staff_note
    assert profile.research_consent is True


def test_remove_deletes_only_demo_accounts(tmp_path):
    real = User.objects.create_user(email="ana@example.test", password="lozinka-za-test-1")
    call_command("seed_demo", file=str(dataset(tmp_path)))
    call_command("seed_demo", remove=True)
    assert not User.objects.filter(email__endswith="@demo.neurofocus.test").exists()
    assert User.objects.filter(pk=real.pk).exists()


@pytest.mark.parametrize("email,synthetic,needle", [("ana@example.test", True, "demo.neurofocus.test"), ("demo-01@demo.neurofocus.test", False, "synthetic")])
def test_refuses_files_that_are_not_marked_demo_data(tmp_path, email, synthetic, needle):
    with pytest.raises(CommandError, match=needle):
        call_command("seed_demo", file=str(dataset(tmp_path, email=email, synthetic=synthetic)))
    assert not ExerciseResult.objects.exists()


def test_loads_a_gzipped_file(tmp_path):
    import gzip

    plain = dataset(tmp_path)
    packed = tmp_path / "demo.json.gz"
    packed.write_bytes(gzip.compress(plain.read_bytes()))
    call_command("seed_demo", file=str(packed))
    assert ExerciseResult.objects.filter(user__email="demo-01@demo.neurofocus.test").count() == 2


def test_the_bundled_dataset_is_synthetic_and_demo_only():
    import gzip

    from apps.accounts.management.commands.seed_demo import DEFAULT_FILE, DOMAIN

    data = json.loads(gzip.decompress(DEFAULT_FILE.read_bytes()))
    assert data["synthetic"] is True
    assert len(data["users"]) == 50
    assert all(u["email"].endswith(f"@{DOMAIN}") for u in data["users"])
    assert "password" not in json.dumps(data).lower()
