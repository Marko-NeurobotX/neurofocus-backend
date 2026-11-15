"""Unfold admin overview. Only aggregates of stored records; no derived 'scores'."""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.exercises.models import ExerciseResult, ValidationStatus

from .models import DistractionEvent, FocusSession

DAYS = 14


def _daily(qs, field: str, since):
    rows = qs.filter(**{f"{field}__gte": since}).annotate(day=TruncDate(field)).values("day").annotate(n=Count("pk"))
    by_day = {r["day"]: r["n"] for r in rows}
    days = [(since + timedelta(days=i)).date() for i in range(DAYS)]
    return [d.strftime("%d.%m.") for d in days], [by_day.get(d, 0) for d in days]


def dashboard_callback(request, context):
    User = get_user_model()
    now = timezone.now()
    since = (now - timedelta(days=DAYS - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    week = now - timedelta(days=7)

    users = User.objects.filter(is_staff=False)
    results = ExerciseResult.objects.all()
    active_7 = results.filter(completed_at__gte=week).values("user").distinct().count()

    labels, result_counts = _daily(results, "completed_at", since)
    _, focus_counts = _daily(FocusSession.objects.all(), "started_at", since)

    by_status = dict(results.values_list("validation_status").annotate(n=Count("pk")))
    by_exercise = list(results.values("exercise_id").annotate(n=Count("pk"), users=Count("user", distinct=True)).order_by("-n")[:12])

    context.update(
        kpis=[
            {"title": "Korisnici", "value": users.count(), "footer": f"+{users.filter(date_joined__gte=week).count()} u posljednjih 7 dana"},
            {"title": "Aktivni (7 dana)", "value": active_7, "footer": "korisnici s barem jednim rezultatom"},
            {"title": "Rezultati vježbi", "value": results.count(), "footer": f"{results.filter(completed_at__gte=week).count()} u posljednjih 7 dana"},
            {"title": "Fokus sesije", "value": FocusSession.objects.count(), "footer": f"{DistractionEvent.objects.count()} zabilježenih ometanja"},
        ],
        validation=[
            {"label": ValidationStatus(k).label, "value": by_status.get(k, 0), "key": k}
            for k in (ValidationStatus.VERIFIED, ValidationStatus.UNVERIFIED, ValidationStatus.MISMATCH)
        ],
        activity_chart=json.dumps(
            {
                "labels": labels,
                "datasets": [
                    {"label": "Rezultati vježbi", "data": result_counts, "backgroundColor": "var(--color-primary-600)"},
                    {"label": "Fokus sesije", "data": focus_counts, "backgroundColor": "var(--color-primary-300)"},
                ],
            }
        ),
        exercise_table={
            "headers": ["Vježba", "Rezultata", "Korisnika"],
            "rows": [[r["exercise_id"], r["n"], r["users"]] for r in by_exercise],
        },
        recent_users=[
            [u.email, u.date_joined.strftime("%d.%m.%Y %H:%M")]
            for u in users.order_by("-date_joined")[:8]
        ],
        mismatches=results.filter(validation_status=ValidationStatus.MISMATCH).count(),
        consenting=users.filter(Q(profile__research_consent=True)).count(),
    )
    return context
