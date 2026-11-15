from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.errors import Conflict
from apps.accounts.schema import ERROR_RESPONSES
from apps.exercises.models import ExerciseDefinition

from . import services
from .models import DistractionEvent, FocusSession
from .serializers import DistractionSerializer, FocusSessionCreateSerializer, FocusSessionSerializer

TZ = OpenApiParameter("tz", str, description="IANA timezone for day buckets; defaults to profile.timezone")


def _save_distraction(user, d: dict, session=None) -> DistractionEvent:
    d = {**d}
    d.pop("source", None)
    sid = d.pop("session_id", None)
    if session is None and sid is not None:
        session = FocusSession.objects.filter(user=user, pk=sid).first()
        if session is None:
            raise serializers.ValidationError({"sessionId": "unknown focus session."})
    return DistractionEvent(user=user, session=session, **d)


def _idempotent(model, user, pk):
    """Existing record with this id: same owner → reuse it; another owner → 409."""
    existing = model.objects.filter(pk=pk).first()
    if existing and existing.user_id != user.pk:
        raise Conflict()
    return existing


@extend_schema_view(
    list=extend_schema(summary="Moje fokus sesije", responses={200: FocusSessionSerializer(many=True), **ERROR_RESPONSES}),
    create=extend_schema(
        summary="Sačuvaj fokus sesiju s prekidima",
        description="repository.addSession(session, interruptions). One transaction. Retrying the same session id returns 200 with the stored session.",
        request=FocusSessionCreateSerializer,
        responses={201: FocusSessionSerializer, 200: FocusSessionSerializer, **ERROR_RESPONSES},
    ),
)
class FocusSessionViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = FocusSessionSerializer

    def get_queryset(self):
        return FocusSession.objects.filter(user=self.request.user).order_by("-started_at")

    def create(self, request, *args, **kwargs):
        ser = FocusSessionCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        s = {**ser.validated_data["session"]}
        s.pop("source", None)
        if existing := _idempotent(FocusSession, request.user, s["id"]):
            return Response(FocusSessionSerializer(existing).data, status=status.HTTP_200_OK)
        try:
            with transaction.atomic():
                session = FocusSession.objects.create(user=request.user, **s)
                events = [_save_distraction(request.user, d, session) for d in ser.validated_data.get("interruptions", [])]
                for e in events:
                    if _idempotent(DistractionEvent, request.user, e.pk):
                        raise Conflict()
                DistractionEvent.objects.bulk_create(events)
        except IntegrityError:
            raise Conflict()
        return Response(FocusSessionSerializer(session).data, status=status.HTTP_201_CREATED)


@extend_schema_view(
    list=extend_schema(summary="Moja ometanja", responses={200: DistractionSerializer(many=True), **ERROR_RESPONSES}),
    create=extend_schema(
        summary="Dodaj ometanja (batch)",
        description="repository.addDistractions(events). Body is a list. Ids already stored for this user are skipped (idempotent).",
        request=DistractionSerializer(many=True),
        responses={201: DistractionSerializer(many=True), **ERROR_RESPONSES},
    ),
    destroy=extend_schema(summary="Obriši ometanje", responses={204: None, **ERROR_RESPONSES}),
)
class DistractionViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = DistractionSerializer
    lookup_value_regex = "[0-9a-fA-F-]{36}"

    def get_queryset(self):
        return DistractionEvent.objects.filter(user=self.request.user).order_by("-at")

    def create(self, request, *args, **kwargs):
        if not isinstance(request.data, list):
            raise serializers.ValidationError({"detail": "Expected a list of distraction events."})
        ser = DistractionSerializer(data=request.data, many=True, max_length=500)
        ser.is_valid(raise_exception=True)
        fresh = []
        for d in ser.validated_data:
            if not _idempotent(DistractionEvent, request.user, d["id"]):
                fresh.append(_save_distraction(request.user, d))
        with transaction.atomic():
            DistractionEvent.objects.bulk_create(fresh)
        return Response(DistractionSerializer(fresh, many=True).data, status=status.HTTP_201_CREATED)


class SummaryView(APIView):
    @extend_schema(tags=["analytics"], summary="Sažetak", parameters=[TZ], responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES})
    def get(self, request):
        return Response(services.summary(request.user, services.zone(request.query_params.get("tz"), request.user)))


class ExerciseAnalyticsView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Rezultati jedne vježbe po konfiguraciji",
        description="Groups by (configKey, taskVersion). Values are compared only inside a group; no cross-configuration or cross-user comparison.",
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request, exercise_id: str):
        if not ExerciseDefinition.objects.filter(pk=exercise_id).exists():
            from rest_framework.exceptions import NotFound

            raise NotFound("Unknown exercise.")
        return Response(services.exercise_overview(request.user, exercise_id))


class TrendView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Niz rezultata unutar jedne konfiguracije",
        parameters=[
            OpenApiParameter("config_key", str, required=True),
            OpenApiParameter("task_version", int, required=True),
            OpenApiParameter("limit", int, description="default 100, max 500"),
        ],
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        p = request.query_params
        errors = {}
        if not p.get("config_key"):
            errors["config_key"] = "required."
        if not (p.get("task_version") or "").isdigit():
            errors["task_version"] = "required integer."
        limit = p.get("limit", "100")
        if not limit.isdigit() or not 1 <= int(limit) <= 500:
            errors["limit"] = "1–500."
        if errors:
            raise serializers.ValidationError(errors)
        return Response(services.trend(request.user, p["config_key"], int(p["task_version"]), int(limit)))


class FocusAnalyticsView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Fokus po danima/sedmicama",
        parameters=[TZ, OpenApiParameter("range", str, enum=["7d", "month", "week"], description="7 days, 30 days, or 12 ISO weeks")],
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        r = request.query_params.get("range", "7d")
        if r not in ("7d", "month", "week"):
            raise serializers.ValidationError({"range": "one of 7d, month, week."})
        return Response(services.focus(request.user, services.zone(request.query_params.get("tz"), request.user), r))


class DistractionAnalyticsView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Obrasci ometanja",
        parameters=[TZ, OpenApiParameter("days", int, description="window, default 30, max 365")],
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        days = request.query_params.get("days", "30")
        if not days.isdigit() or not 1 <= int(days) <= 365:
            raise serializers.ValidationError({"days": "1–365."})
        return Response(services.distractions(request.user, services.zone(request.query_params.get("tz"), request.user), int(days)))


class ProgramAnalyticsView(APIView):
    @extend_schema(tags=["analytics"], summary="Napredak kroz programe", responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES})
    def get(self, request):
        return Response(services.programs(request.user))


class ActivityView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Učestalost aktivnosti",
        description="Exercise results, focus sessions and distraction logs per day (7d, month) or ISO week (week), in the user's timezone. Counts only.",
        parameters=[TZ, OpenApiParameter("range", str, enum=["7d", "month", "week"])],
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        r = request.query_params.get("range", "7d")
        if r not in ("7d", "month", "week"):
            raise serializers.ValidationError({"range": "one of 7d, month, week."})
        return Response(services.activity(request.user, services.zone(request.query_params.get("tz"), request.user), r))


class OverviewView(APIView):
    @extend_schema(
        tags=["analytics"],
        summary="Pregled za početnu stranu",
        description="Summary, this week's totals, programme progress, the last 7 days of Digital Balance and the 5 latest results (no trials), in one request.",
        parameters=[TZ],
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        return Response(services.overview(request.user, services.zone(request.query_params.get("tz"), request.user)))
