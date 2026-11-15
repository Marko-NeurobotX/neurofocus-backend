"""
Unfold admin overview. Counts and simple rates of stored records only; no
derived ability scores. `admin_stats()` is a pure function of the database and
a time window, so the numbers shown are directly testable.
"""

import json
from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.accounts.consent import consenting_users_filter
from apps.exercises.models import ExerciseResult, ProgramRun, ValidationStatus
from apps.exercises.names import name as exercise_name

from .models import DistractionEvent, FocusSession

RANGES = (7, 14, 30)
DEFAULT_RANGE = 14

# Plain hex colours: Chart.js draws on a canvas and cannot resolve every CSS variable.
BLUE = "#2F5BEA"
TEAL = "#0E9F8E"
MUTED = "#6B7280"
GRID = "rgba(107,114,128,0.18)"


def chart_options(*, horizontal: bool = False, y_title: str = "Broj", legend: bool = True) -> str:
    """Complete Chart.js options. Unfold's defaults (4 px bars, overlapping datasets, no legend) made the old chart unreadable."""
    value_axis = {"beginAtZero": True, "grid": {"color": GRID}, "ticks": {"precision": 0, "color": MUTED}, "title": {"display": True, "text": y_title, "color": MUTED}}
    category_axis = {"grid": {"display": False, "color": GRID}, "ticks": {"color": MUTED, "autoSkip": True, "maxRotation": 0}}
    return json.dumps(
        {
            "responsive": True,
            "maintainAspectRatio": False,
            "animation": False,
            "indexAxis": "y" if horizontal else "x",
            "datasets": {"bar": {"borderRadius": 4, "maxBarThickness": 26, "categoryPercentage": 0.7, "barPercentage": 0.9}},
            "plugins": {
                "legend": {"display": legend, "position": "top", "align": "end", "labels": {"usePointStyle": True, "boxWidth": 8, "boxHeight": 8, "color": MUTED}},
                "tooltip": {"enabled": True},
            },
            "scales": {"x": value_axis if horizontal else category_axis, "y": category_axis if horizontal else value_axis},
        }
    )


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 1) if whole else None


def _consent_stats(users) -> dict:
    from apps.accounts.consent import current_document

    document = current_document()
    version = document.version if document else None
    outdated = users.filter(profile__research_consent=True).exclude(profile__research_consent_version=version or "").count()
    return {"version": version, "outdated": outdated}


def admin_stats(days: int, now: datetime | None = None) -> dict:
    now = now or timezone.now()
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    User = get_user_model()
    users = User.objects.filter(is_staff=False)
    results = ExerciseResult.objects.all()
    in_range = results.filter(completed_at__gte=since)
    focus = FocusSession.objects.filter(started_at__gte=since)
    runs = ProgramRun.objects.filter(started_at__gte=since)

    active_ids = set(in_range.values_list("user_id", flat=True)) | set(focus.values_list("user_id", flat=True))

    day_list = [(since + timedelta(days=i)).date() for i in range(days)]

    def per_day(qs, field):
        rows = qs.annotate(day=TruncDate(field)).values("day").annotate(n=Count("pk"))
        by_day = {r["day"]: r["n"] for r in rows}
        return [by_day.get(d, 0) for d in day_list]

    by_exercise = list(in_range.values("exercise_id").annotate(n=Count("pk"), users=Count("user", distinct=True)).order_by("-n", "exercise_id"))
    status_all = dict(results.values_list("validation_status").annotate(n=Count("pk")))
    focus_n = focus.count()
    focus_completed = focus.filter(status="completed").count()
    focus_seconds = focus.aggregate(s=Sum("focused_seconds"))["s"] or 0
    interruptions = DistractionEvent.objects.filter(kind="interruption", at__gte=since).count()
    runs_n = runs.count()
    runs_done = runs.filter(completed_at__isnull=False).count()
    runs_abandoned = runs.filter(abandoned_at__isnull=False, completed_at__isnull=True).count()

    return {
        "days": days,
        "since": since,
        "users": {
            "total": users.count(),
            "new": users.filter(date_joined__gte=since).count(),
            "active": len(active_ids),
            "consenting": users.filter(**consenting_users_filter()).count(),
        },
        "results": {
            "total": results.count(),
            "inRange": in_range.count(),
            "byExercise": by_exercise,
            "mostUsed": by_exercise[0]["exercise_id"] if by_exercise else None,
            "status": {k: status_all.get(k, 0) for k in (ValidationStatus.VERIFIED, ValidationStatus.UNVERIFIED, ValidationStatus.MISMATCH)},
        },
        "focus": {
            "sessions": focus_n,
            "hours": round(focus_seconds / 3600, 1),
            "avgMinutes": round(focus_seconds / 60 / focus_n, 1) if focus_n else None,
            "completedRate": _rate(focus_completed, focus_n),
            "interruptionsPerSession": round(interruptions / focus_n, 2) if focus_n else None,
        },
        "programs": {
            "started": runs_n,
            "completed": runs_done,
            "abandoned": runs_abandoned,
            "completedRate": _rate(runs_done, runs_n),
        },
        "series": {
            "labels": [d.strftime("%d.%m.") for d in day_list],
            "results": per_day(in_range, "completed_at"),
            "focus": per_day(focus, "started_at"),
            "registrations": per_day(users.filter(date_joined__gte=since), "date_joined"),
        },
        "recentUsers": list(users.order_by("-date_joined").values_list("email", "date_joined")[:8]),
        "consent": _consent_stats(users),
    }


def dashboard_callback(request, context):
    try:
        days = int(request.GET.get("range", DEFAULT_RANGE))
    except ValueError:
        days = DEFAULT_RANGE
    if days not in RANGES:
        days = DEFAULT_RANGE
    s = admin_stats(days)
    status_labels = {k: ValidationStatus(k).label for k in s["results"]["status"]}

    def fmt(v, suffix=""):
        return "—" if v is None else f"{v:g}{suffix}"

    context.update(
        range_days=days,
        ranges=[{"days": d, "active": d == days} for d in RANGES],
        kpis=[
            {"title": "Registrovani korisnici", "value": s["users"]["total"], "footer": f"+{s['users']['new']} novih u {days} dana"},
            {"title": f"Aktivni ({days} dana)", "value": s["users"]["active"], "footer": "barem jedna vježba ili fokus sesija"},
            {"title": "Rezultati vježbi", "value": s["results"]["inRange"], "footer": f"{s['results']['total']} ukupno"},
            {"title": f"Fokus sesije ({days} dana)", "value": s["focus"]["sessions"], "footer": f"{fmt(s['focus']['hours'])} h fokusa"},
        ],
        focus_stats=[
            ("Prosječno trajanje", fmt(s["focus"]["avgMinutes"], " min")),
            ("Završeno do kraja", fmt(s["focus"]["completedRate"], " %")),
            ("Prekida po sesiji", fmt(s["focus"]["interruptionsPerSession"])),
        ],
        program_stats=[
            ("Započeto", s["programs"]["started"]),
            ("Završeno", s["programs"]["completed"]),
            ("Odustato", s["programs"]["abandoned"]),
            ("Stopa završavanja", fmt(s["programs"]["completedRate"], " %")),
        ],
        validation=[{"label": status_labels[k], "value": v, "key": k} for k, v in s["results"]["status"].items()],
        most_used=exercise_name(s["results"]["mostUsed"]) if s["results"]["mostUsed"] else None,
        consent_version=s["consent"]["version"],
        consent_stats=[
            ("Važeći pristanak (trenutna verzija)", s["users"]["consenting"]),
            ("Pristanak za stariju verziju (čeka potvrdu)", s["consent"]["outdated"]),
        ],
        consenting=s["users"]["consenting"],
        activity_chart=json.dumps(
            {
                "labels": s["series"]["labels"],
                "datasets": [
                    {"label": "Rezultati vježbi", "data": s["series"]["results"], "backgroundColor": BLUE},
                    {"label": "Fokus sesije", "data": s["series"]["focus"], "backgroundColor": TEAL},
                ],
            }
        ),
        activity_options=chart_options(y_title="Broj zapisa po danu"),
        exercise_chart=json.dumps(
            {
                "labels": [exercise_name(r["exercise_id"]) for r in s["results"]["byExercise"]],
                "datasets": [{"label": "Rezultati", "data": [r["n"] for r in s["results"]["byExercise"]], "backgroundColor": BLUE}],
            }
        ),
        exercise_options=chart_options(horizontal=True, y_title="Broj rezultata", legend=False),
        exercise_chart_height=max(120, 34 * len(s["results"]["byExercise"]) + 60),
        exercise_table={
            "headers": ["Vježba", "Rezultata", "Korisnika"],
            "rows": [[exercise_name(r["exercise_id"]), r["n"], r["users"]] for r in s["results"]["byExercise"]],
        },
        recent_users=[[email, joined.strftime("%d.%m.%Y %H:%M")] for email, joined in s["recentUsers"]],
    )
    return context
