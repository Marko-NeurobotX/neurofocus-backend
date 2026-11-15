"""
Analytics computed from stored records only. No composite 'brain score', no
percentile against other users and no improvement percentages: just counts,
medians and the raw series, always within one configKey + taskVersion.
"""

import statistics
import zoneinfo
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from django.db.models import Count, Max, Min, Sum
from django.utils import timezone

from apps.exercises.models import ExerciseResult, ProgramRun

from .models import TRIGGER_ORIGIN, DistractionEvent, FocusSession

# Direction of "better" per primary metric. Unknown metrics get no direction.
LOWER_IS_BETTER = {"interference", "medianRt", "switchCost", "flankerEffect", "rtSd", "commissionErrors", "errors", "setSize"}
MIN_COMPARABLE = 2
HIGHER_IS_BETTER = {"accuracy", "dprime", "span", "maxN", "itemsCompleted", "correctPerMinute", "maxSpan", "itemAccuracy"}


def zone(name: str | None, user) -> zoneinfo.ZoneInfo:
    for candidate in (name, getattr(getattr(user, "profile", None), "timezone", None), "UTC"):
        if candidate:
            try:
                return zoneinfo.ZoneInfo(candidate)
            except (zoneinfo.ZoneInfoNotFoundError, ValueError):
                continue
    return zoneinfo.ZoneInfo("UTC")


def local_day(dt: datetime, tz) -> date:
    return dt.astimezone(tz).date()


def streak(days: set[date], today: date) -> int:
    """Consecutive days with activity, ending today or yesterday."""
    d = today if today in days else today - timedelta(days=1)
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


def summary(user, tz) -> dict:
    results = ExerciseResult.objects.filter(user=user)
    sessions = FocusSession.objects.filter(user=user)
    today = timezone.now().astimezone(tz).date()
    active_days = {local_day(t, tz) for t in results.values_list("completed_at", flat=True)} | {
        local_day(t, tz) for t in sessions.values_list("started_at", flat=True)
    }
    week_start = today - timedelta(days=6)
    per_exercise = list(
        results.values("exercise_id").annotate(count=Count("pk"), lastCompletedAt=Max("completed_at"), firstCompletedAt=Min("completed_at")).order_by("exercise_id")
    )
    for row in per_exercise:
        row["exerciseId"] = row.pop("exercise_id")
    validation = dict(results.values_list("validation_status").annotate(n=Count("pk")))
    return {
        "timezone": str(tz),
        "exerciseResults": results.count(),
        "focusSessions": sessions.count(),
        "focusedMinutes": round((sessions.aggregate(s=Sum("focused_seconds"))["s"] or 0) / 60, 1),
        "distractions": DistractionEvent.objects.filter(user=user).count(),
        "activeDays": len(active_days),
        "activeDaysLast7": sum(1 for d in active_days if week_start <= d <= today),
        "currentStreakDays": streak(active_days, today),
        "validation": {k: validation.get(k, 0) for k in ("verified", "mismatch", "unverified")},
        "exercises": per_exercise,
    }


def _point(r: ExerciseResult) -> dict:
    return {
        "id": str(r.id),
        "completedAt": r.completed_at.isoformat().replace("+00:00", "Z"),
        "value": r.primary_value,
        "accuracy": r.accuracy,
        "medianRtMs": r.median_rt_ms,
        "validation": r.validation_status,
    }


def direction(metric: str) -> str | None:
    if metric in LOWER_IS_BETTER or metric.startswith("rt"):
        return "lower"
    if metric in HIGHER_IS_BETTER:
        return "higher"
    return None


def exercise_overview(user, exercise_id: str) -> dict:
    """One group per (configKey, taskVersion): only results inside a group are comparable."""
    rows = ExerciseResult.objects.filter(user=user, exercise_id=exercise_id).order_by("completed_at")
    groups: dict[tuple[str, int], list[ExerciseResult]] = defaultdict(list)
    for r in rows:
        groups[(r.config_key, r.task_version)].append(r)
    out = []
    for (key, version), rs in groups.items():
        values = [r.primary_value for r in rs if r.primary_value is not None]
        metric = rs[-1].primary_metric
        best = None
        d = direction(metric)
        if values and d:
            best = min(values) if d == "lower" else max(values)
        out.append(
            {
                "configKey": key,
                "taskVersion": version,
                "level": rs[-1].level,
                "variant": rs[-1].variant or None,
                "primaryMetric": metric,
                "direction": d,
                "count": len(rs),
                "comparable": len(rs) >= MIN_COMPARABLE,
                "latest": _point(rs[-1]),
                "previous": _point(rs[-2]) if len(rs) > 1 else None,
                "best": best,
                "medianOfLast5": statistics.median(values[-5:]) if values else None,
                "medianAccuracyOfLast5": statistics.median([r.accuracy for r in rs[-5:]]),
            }
        )
    out.sort(key=lambda g: g["latest"]["completedAt"], reverse=True)
    return {"exerciseId": exercise_id, "groups": out}


def trend(user, config_key: str, task_version: int, limit: int = 100) -> dict:
    rs = list(ExerciseResult.objects.filter(user=user, config_key=config_key, task_version=task_version).order_by("-completed_at")[:limit])
    rs.reverse()
    metric = rs[-1].primary_metric if rs else None
    return {
        "configKey": config_key,
        "taskVersion": task_version,
        "exerciseId": rs[-1].exercise_id if rs else None,
        "level": rs[-1].level if rs else None,
        "primaryMetric": metric,
        "direction": direction(metric) if metric else None,
        "count": len(rs),
        # A trend needs at least two results with the same configuration and task version.
        "minimumForTrend": MIN_COMPARABLE,
        "comparable": len(rs) >= MIN_COMPARABLE,
        "points": [_point(r) for r in rs],
    }


def focus(user, tz, range_: str) -> dict:
    today = timezone.now().astimezone(tz).date()
    if range_ == "week":
        n, step = 12, 7
        start = today - timedelta(days=today.weekday()) - timedelta(weeks=n - 1)
    else:
        n, step = 30 if range_ == "month" else 7, 1
        start = today - timedelta(days=n - 1)
    since = datetime.combine(start, datetime.min.time(), tzinfo=tz)
    sessions = FocusSession.objects.filter(user=user, started_at__gte=since).annotate(n_int=Count("interruption_events"))
    buckets = {start + timedelta(days=i * step): {"sessions": 0, "focusedSeconds": 0, "completed": 0, "interruptions": 0} for i in range(n)}
    for s in sessions:
        d = local_day(s.started_at, tz)
        key = d - timedelta(days=d.weekday()) if step == 7 else d
        b = buckets.get(key)
        if b is None:
            continue
        b["sessions"] += 1
        b["focusedSeconds"] += s.focused_seconds
        b["completed"] += s.status == "completed"
        b["interruptions"] += s.n_int
    return {
        "range": range_,
        "timezone": str(tz),
        "bucket": "week" if step == 7 else "day",
        "buckets": [
            {"start": k.isoformat(), **v, "focusedMinutes": round(v["focusedSeconds"] / 60, 1)} for k, v in sorted(buckets.items())
        ],
    }


def distractions(user, tz, days: int = 30) -> dict:
    since = timezone.now() - timedelta(days=days)
    events = list(DistractionEvent.objects.filter(user=user, at__gte=since))
    by_trigger = Counter(e.trigger for e in events)
    hours = Counter(e.at.astimezone(tz).hour for e in events)
    weekdays = Counter(e.at.astimezone(tz).isoweekday() for e in events)
    urges = [e for e in events if e.kind == "urge"]
    return {
        "days": days,
        "timezone": str(tz),
        "total": len(events),
        "byKind": dict(Counter(e.kind for e in events)),
        "byTrigger": [
            {"trigger": t, "origin": TRIGGER_ORIGIN.get(t, "internal"), "count": c} for t, c in by_trigger.most_common()
        ],
        "byHour": [{"hour": h, "count": hours.get(h, 0)} for h in range(24)],
        "byWeekday": [{"isoWeekday": d, "count": weekdays.get(d, 0)} for d in range(1, 8)],
        "urges": {
            "total": len(urges),
            "resisted": sum(1 for e in urges if e.outcome == "resisted"),
            "gaveIn": sum(1 for e in urges if e.outcome == "gave-in"),
            "medianIntensity": statistics.median([e.intensity for e in urges if e.intensity]) if any(e.intensity for e in urges) else None,
        },
    }


def programs(user) -> dict:
    runs = list(ProgramRun.objects.filter(user=user))
    per: dict[str, dict] = defaultdict(lambda: {"started": 0, "completed": 0, "abandoned": 0, "active": 0, "lastStartedAt": None})
    for r in runs:
        p = per[r.program_id]
        p["started"] += 1
        p[r.status] += 1
        ts = r.started_at.isoformat().replace("+00:00", "Z")
        p["lastStartedAt"] = max(p["lastStartedAt"] or ts, ts)
    active = next((r for r in runs if r.status == "active"), None)
    return {
        "programs": [{"programId": k, **v} for k, v in sorted(per.items())],
        "active": (
            {"id": str(active.id), "programId": active.program_id, "stepsDone": sum(1 for c in active.completed if c), "steps": len(active.steps)}
            if active
            else None
        ),
    }


def _buckets(tz, range_: str):
    """Day buckets (7d / month) or ISO-week buckets (week) ending today in the user's zone."""
    today = timezone.now().astimezone(tz).date()
    if range_ == "week":
        n, step = 12, 7
        start = today - timedelta(days=today.weekday()) - timedelta(weeks=n - 1)
    else:
        n, step = 30 if range_ == "month" else 7, 1
        start = today - timedelta(days=n - 1)
    keys = [start + timedelta(days=i * step) for i in range(n)]

    def key(dt: datetime):
        d = local_day(dt, tz)
        return d - timedelta(days=d.weekday()) if step == 7 else d

    return keys, key, datetime.combine(start, datetime.min.time(), tzinfo=tz), "week" if step == 7 else "day"


def activity(user, tz, range_: str) -> dict:
    """How often the user trained, focused and logged distractions, per day or week. Counts only."""
    keys, key, since, bucket = _buckets(tz, range_)
    rows = {k: {"exercises": 0, "focusSessions": 0, "focusedSeconds": 0, "urges": 0, "interruptions": 0} for k in keys}
    for t in ExerciseResult.objects.filter(user=user, completed_at__gte=since).values_list("completed_at", flat=True):
        if (k := key(t)) in rows:
            rows[k]["exercises"] += 1
    for t, secs in FocusSession.objects.filter(user=user, started_at__gte=since).values_list("started_at", "focused_seconds"):
        if (k := key(t)) in rows:
            rows[k]["focusSessions"] += 1
            rows[k]["focusedSeconds"] += secs
    for t, kind in DistractionEvent.objects.filter(user=user, at__gte=since).values_list("at", "kind"):
        if (k := key(t)) in rows:
            rows[k]["urges" if kind == "urge" else "interruptions"] += 1
    buckets = [{"start": k.isoformat(), **v, "focusedMinutes": round(v["focusedSeconds"] / 60, 1)} for k, v in sorted(rows.items())]
    return {
        "range": range_,
        "timezone": str(tz),
        "bucket": bucket,
        "buckets": buckets,
        "totals": {
            "exercises": sum(b["exercises"] for b in buckets),
            "focusSessions": sum(b["focusSessions"] for b in buckets),
            "focusedMinutes": round(sum(b["focusedSeconds"] for b in buckets) / 60, 1),
            "activeBuckets": sum(1 for b in buckets if b["exercises"] or b["focusSessions"]),
        },
    }


def recent_results(user, limit: int = 5) -> list[dict]:
    rows = ExerciseResult.objects.filter(user=user).order_by("-completed_at")[:limit]
    return [
        {
            **_point(r),
            "exerciseId": r.exercise_id,
            "configKey": r.config_key,
            "taskVersion": r.task_version,
            "level": r.level,
            "primaryMetric": r.primary_metric,
        }
        for r in rows
    ]


def overview(user, tz) -> dict:
    """Everything the signed-in dashboard needs, in one request and without trial data."""
    week = activity(user, tz, "7d")
    return {
        "summary": summary(user, tz),
        "week": week["totals"],
        "programs": programs(user),
        "balance": distractions(user, tz, 7),
        "recentResults": recent_results(user),
    }
