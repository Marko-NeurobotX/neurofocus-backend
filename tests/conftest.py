import copy
import json
import uuid
from pathlib import Path

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import User

FIXTURES = Path(__file__).parent / "fixtures"
PASSWORD = "dugacka-lozinka-42"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # throttling counters
    yield


@pytest.fixture
def golden():
    return json.loads((FIXTURES / "stroop_golden.json").read_text())["results"]


@pytest.fixture
def stroop_payload(golden):
    """A fresh copy of a verified Stroop result with new ids."""

    def make(i: int = 0, **overrides):
        p = copy.deepcopy(golden[i])
        p["id"] = str(uuid.uuid4())
        p["sessionId"] = str(uuid.uuid4())
        p.update(overrides)
        return p

    return make


@pytest.fixture
def make_user(db):
    def make(email=None, password=PASSWORD, **extra):
        return User.objects.create_user(email or f"{uuid.uuid4().hex[:8]}@example.test", password, **extra)

    return make


@pytest.fixture
def user(make_user):
    return make_user("ana@example.test")


@pytest.fixture
def other(make_user):
    return make_user("boris@example.test")


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def auth(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def auth_other(other):
    c = APIClient()
    c.force_login(other)
    return c
