from django.utils import timezone

from apps.analytics.serializers import DistractionSerializer, FocusSessionSerializer
from apps.exercises.serializers import ExerciseResultDetailSerializer, ExerciseResultSerializer, ProgramRunSerializer

from .serializers import MeSerializer, PreferencesSerializer, ProfileSerializer


def export_user_data(user) -> dict:
    results = user.exercise_results.prefetch_related("trials").order_by("completed_at")
    return {
        "exportedAt": timezone.now().isoformat(),
        "account": {k: v for k, v in MeSerializer(user).data.items() if k not in ("profile", "preferences")},
        "data": {
            "profile": ProfileSerializer(user.profile).data,
            "preferences": PreferencesSerializer(user.preferences).data,
            "sessions": FocusSessionSerializer(user.focus_sessions.order_by("started_at"), many=True).data,
            "distractions": DistractionSerializer(user.distractions.order_by("at"), many=True).data,
            "exerciseResults": ExerciseResultDetailSerializer(results, many=True).data,
            "programRuns": ProgramRunSerializer(user.program_runs.order_by("started_at"), many=True).data,
        },
    }


def user_state(user) -> dict:
    """
    The app's working copy of the account: like the export, but results come
    without their trials (only `trialCount`). Trials are fetched per result when
    needed (GET exercise-results/{id}/), so starting the app stays fast.
    """
    results = user.exercise_results.order_by("-completed_at")
    return {
        "trialsIncluded": False,
        "account": {k: v for k, v in MeSerializer(user).data.items() if k not in ("profile", "preferences")},
        "data": {
            "profile": ProfileSerializer(user.profile).data,
            "preferences": PreferencesSerializer(user.preferences).data,
            "sessions": FocusSessionSerializer(user.focus_sessions.order_by("-started_at"), many=True).data,
            "distractions": DistractionSerializer(user.distractions.order_by("-at"), many=True).data,
            "exerciseResults": ExerciseResultSerializer(results, many=True).data,
            "programRuns": ProgramRunSerializer(user.program_runs.order_by("-started_at"), many=True).data,
        },
    }
