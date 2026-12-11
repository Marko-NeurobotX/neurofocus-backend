"""
Loads the SYNTHETIC demo dataset (50 simulated accounts) produced by the frontend's
tests/export-demo-dataset.test.ts, for demonstrations and screenshots.

Every exercise result goes through the same validation, server re-scoring and storage
as an API submission (ExerciseResultInputSerializer → semantic_problems → store), so its
verification status is the server's own. Accounts are recognisable everywhere: the
e-mail domain demo.neurofocus.test, the name "Demo NN" and a staff note saying the
account is synthetic.

    .venv/bin/python manage.py seed_demo --reset            # uses demo/demo_dataset.json.gz from the repository
    .venv/bin/python manage.py seed_demo --file var/demo/demo_dataset.json --reset
    .venv/bin/python manage.py seed_demo --remove

Demo accounts get a usable password only when DEMO_PASSWORD is set in the environment;
otherwise nobody can sign in to them. The password is never printed.
"""

import gzip
import json
import os
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts import consent
from apps.accounts.models import Profile, User
from apps.analytics.models import DistractionEvent, FocusSession
from apps.exercises.serializers import ExerciseResultInputSerializer
from apps.exercises.submission import semantic_problems, store

DOMAIN = "demo.neurofocus.test"
DEFAULT_FILE = Path(__file__).resolve().parents[4] / "demo" / "demo_dataset.json.gz"
NOTE = "SINTETIČKI DEMO NALOG: generisan za demonstraciju i prezentaciju. Nije stvarna osoba ni stvarni podaci."


def ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Command(BaseCommand):
    help = "Učitava ili uklanja sintetički demo skup (50 simuliranih naloga, domen demo.neurofocus.test)."

    def add_arguments(self, parser):
        parser.add_argument("--file", help=f"JSON (or .json.gz) from EXPORT_DEMO; default {DEFAULT_FILE.relative_to(DEFAULT_FILE.parents[1])}")
        parser.add_argument("--reset", action="store_true", help="remove existing demo accounts first")
        parser.add_argument("--remove", action="store_true", help="only remove demo accounts and stop")

    def handle(self, *args, **opts):
        demo = User.objects.filter(email__endswith=f"@{DOMAIN}")
        if opts["remove"] or opts["reset"]:
            n = demo.count()
            demo.delete()  # cascades to their results, trials, sessions, distractions and consent history
            self.stdout.write(f"Uklonjeno demo naloga: {n}")
            if opts["remove"]:
                return
        path = Path(opts["file"]) if opts["file"] else DEFAULT_FILE
        if not path.exists():
            raise CommandError(f"{path} does not exist")
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        data = json.loads(raw)
        if not data.get("synthetic"):
            raise CommandError("the file is not marked synthetic")
        password = os.environ.get("DEMO_PASSWORD")
        document = consent.current_document()
        totals = {"users": 0, "results": 0, "verified": 0, "mismatch": 0, "unverified": 0, "focus": 0, "distractions": 0}
        for u in data["users"]:
            if not u["email"].endswith(f"@{DOMAIN}"):
                raise CommandError(f"{u['email']}: demo accounts must use @{DOMAIN}")
            if User.objects.filter(email=u["email"]).exists():
                raise CommandError(f"{u['email']} already exists; use --reset")
            with transaction.atomic():
                user = User.objects.create_user(email=u["email"], password=password or None)
                if not password:
                    user.set_unusable_password()
                    user.save(update_fields=["password"])
                User.objects.filter(pk=user.pk).update(date_joined=ts(u["joinedAt"]))
                Profile.objects.filter(user=user).update(name=u["name"], goals=u["goals"], onboarded_at=ts(u["onboardedAt"]), staff_note=NOTE)
                for raw in u["results"]:
                    ser = ExerciseResultInputSerializer(data=raw)
                    if not ser.is_valid():
                        raise CommandError(f"{u['email']} {raw['exerciseId']}: {ser.errors}")
                    problems = semantic_problems(ser.validated_data, raw)
                    if problems:
                        raise CommandError(f"{u['email']} {raw['exerciseId']}: {problems[:3]}")
                    result, _ = store(user, ser.validated_data, raw)
                    totals["results"] += 1
                    totals[result.validation_status] += 1
                for s in u["focusSessions"]:
                    FocusSession.objects.create(
                        id=s["id"], user=user, goal=s["goal"], planned_minutes=s["plannedMinutes"], started_at=ts(s["startedAt"]),
                        ended_at=ts(s["endedAt"]), focused_seconds=s["focusedSeconds"], status=s["status"], rating=s.get("rating", ""),
                    )
                    totals["focus"] += 1
                for d in u["distractions"]:
                    DistractionEvent.objects.create(
                        id=d["id"], user=user, at=ts(d["at"]), trigger=d["trigger"], kind=d["kind"], session_id=d.get("sessionId"),
                        offset_seconds=d.get("offsetSeconds"), outcome=d.get("outcome", ""), intensity=d.get("intensity"),
                    )
                    totals["distractions"] += 1
                if u.get("researchConsent") and document:
                    consent.grant(user, document.version, source="app")
                totals["users"] += 1
        self.stdout.write(self.style.SUCCESS("Sintetički demo skup učitan: " + ", ".join(f"{k} {v}" for k, v in totals.items())))
