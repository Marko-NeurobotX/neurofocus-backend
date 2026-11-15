from django.db.models import Prefetch
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.schema import ERROR_RESPONSES

from .models import ExerciseDefinition, ExerciseResult, ExerciseTaskVersion, ProgramRun
from .serializers import (
    ExerciseDefinitionSerializer,
    ExerciseResultDetailSerializer,
    ExerciseResultInputSerializer,
    ExerciseResultSerializer,
    ProgramRunSerializer,
)
from .submission import semantic_problems, store

STROOP_EXAMPLE = {
    "id": "6f1c2a0e-8a43-4d1b-9a55-0c1f3e2b7d10",
    "schemaVersion": 3,
    "taskVersion": 1,
    "source": "user",
    "exerciseId": "stroop",
    "sessionId": "0b7e8f0c-1e2d-4c3b-8a9f-112233445566",
    "difficulty": {"level": "beginner", "params": {"colors": 3, "trials": 24, "blocks": 1, "deadlineMs": 0, "adaptive": False}, "options": {}},
    "configKey": "stroop|default|beginner|-",
    "seed": 123456,
    "startedAt": "2026-11-15T09:00:00.000Z",
    "completedAt": "2026-11-15T09:02:31.420Z",
    "durationMs": 151420,
    "interruptions": 0,
    "trials": [
        {"index": 0, "block": 0, "condition": "incongruent", "stimulus": "word=blue;ink=red", "stimulusData": {"word": "blue", "ink": "red", "colors": 3},
         "responseMode": "choice", "scored": True, "expected": "red", "response": "red", "correct": True, "rtMs": 712, "outcome": "correct", "input": "keyboard"},
        "… 23 more trials …",
    ],
    "metrics": {"accuracy": 0.958, "rtCongruent": 590, "rtNeutral": 615, "rtIncongruent": 702, "interference": 87, "facilitation": 25,
                "errorsIncongruent": 1, "timeouts": 0},
    "primaryMetric": "interference",
    "accuracy": 0.958,
    "medianRtMs": 640,
}


@extend_schema(tags=["exercises"], summary="Katalog vježbi", responses=ExerciseDefinitionSerializer(many=True))
class ExerciseListView(generics.ListAPIView):
    """The 12 exercises with their current task version and whether the server verifies their scoring."""

    serializer_class = ExerciseDefinitionSerializer
    permission_classes = [AllowAny]
    pagination_class = None
    queryset = ExerciseDefinition.objects.filter(is_active=True).prefetch_related(
        Prefetch("versions", queryset=ExerciseTaskVersion.objects.order_by("version"))
    )


@extend_schema_view(
    list=extend_schema(
        summary="Moji rezultati",
        parameters=[
            OpenApiParameter("exercise", str, description="exercise id, e.g. `stroop`"),
            OpenApiParameter("config_key", str, description="exact configKey; compare results only within one"),
            OpenApiParameter("level", str, enum=["beginner", "intermediate", "advanced", "adaptive"]),
            OpenApiParameter("task_version", int),
            OpenApiParameter("validation", str, enum=["verified", "mismatch", "unverified"]),
            OpenApiParameter("from", OpenApiTypes.DATETIME, description="completedAt ≥ (ISO-8601)"),
            OpenApiParameter("to", OpenApiTypes.DATETIME, description="completedAt < (ISO-8601)"),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int, description="default 50, max 200"),
        ],
        responses={200: ExerciseResultSerializer(many=True), **ERROR_RESPONSES},
    ),
    retrieve=extend_schema(summary="Jedan rezultat s pokušajima", responses={200: ExerciseResultDetailSerializer, **ERROR_RESPONSES}),
    create=extend_schema(
        summary="Pošalji završen rezultat",
        description=(
            "Body is a schema-3 `ExerciseResult` exactly as the frontend stores it. The client UUID `id` is the idempotency key:\n\n"
            "- new id → **201** with the stored result\n"
            "- same id, byte-identical payload → **200** with the stored result (safe retry)\n"
            "- same id, different payload or another user's id → **409** `conflict`\n\n"
            "Result and trials are written in one transaction. For exercises with a ported scorer (currently **Stroop v1**), "
            "trials are checked for internal consistency (400 on contradictions) and metrics are recomputed; "
            "`validation.status` is `verified` or `mismatch`. All other exercises are stored as `unverified`."
        ),
        request=ExerciseResultInputSerializer,
        responses={
            201: ExerciseResultSerializer,
            200: OpenApiResponse(ExerciseResultSerializer, description="Idempotent retry; result already stored."),
            **ERROR_RESPONSES,
        },
        examples=[OpenApiExample("Stroop (skraćeno)", value=STROOP_EXAMPLE, request_only=True)],
    ),
)
class ExerciseResultViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Every queryset is scoped to request.user; other users' ids return 404."""

    throttle_classes = [ScopedRateThrottle]
    lookup_value_regex = "[0-9a-fA-F-]{36}"

    def get_throttles(self):
        self.throttle_scope = "submit" if self.action == "create" else None
        return super().get_throttles() if self.action == "create" else []

    def get_serializer_class(self):
        if self.action == "create":
            return ExerciseResultInputSerializer
        if self.action == "retrieve":
            return ExerciseResultDetailSerializer
        return ExerciseResultSerializer

    def get_queryset(self):
        qs = ExerciseResult.objects.filter(user=self.request.user)
        if self.action == "retrieve":
            return qs.prefetch_related("trials")
        p = self.request.query_params
        if v := p.get("exercise"):
            qs = qs.filter(exercise_id=v)
        if v := p.get("config_key"):
            qs = qs.filter(config_key=v)
        if v := p.get("level"):
            qs = qs.filter(level=v)
        if v := p.get("validation"):
            qs = qs.filter(validation_status=v)
        if v := p.get("task_version"):
            if not v.isdigit():
                raise serializers.ValidationError({"task_version": "must be an integer."})
            qs = qs.filter(task_version=int(v))
        for name, lookup in (("from", "completed_at__gte"), ("to", "completed_at__lt")):
            if v := p.get(name):
                dt = parse_datetime(v)
                if dt is None:
                    raise serializers.ValidationError({name: "must be an ISO-8601 datetime."})
                qs = qs.filter(**{lookup: dt})
        return qs.order_by("-completed_at")

    def create(self, request, *args, **kwargs):
        ser = ExerciseResultInputSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        problems = semantic_problems(ser.validated_data, request.data)
        if problems:
            raise serializers.ValidationError({"trials": problems})
        result, created = store(request.user, ser.validated_data, request.data)
        return Response(ExerciseResultSerializer(result).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@extend_schema_view(
    list=extend_schema(summary="Moji programi", responses={200: ProgramRunSerializer(many=True), **ERROR_RESPONSES}),
    update=extend_schema(
        summary="Sačuvaj program (upsert)",
        description="PUT with the client UUID creates or replaces the run (repository.saveProgramRun). 201 on create, 200 on update.",
        responses={200: ProgramRunSerializer, 201: ProgramRunSerializer, **ERROR_RESPONSES},
    ),
    retrieve=extend_schema(summary="Jedan program"),
)
class ProgramRunViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = ProgramRunSerializer
    lookup_value_regex = "[0-9a-fA-F-]{36}"
    http_method_names = ["get", "put", "head", "options"]

    def get_queryset(self):
        return ProgramRun.objects.filter(user=self.request.user)

    def update(self, request, *args, **kwargs):
        pk = kwargs["pk"]
        existing = ProgramRun.objects.filter(pk=pk).first()
        if existing and existing.user_id != request.user.pk:
            from apps.accounts.errors import Conflict

            raise Conflict()
        ser = self.get_serializer(existing, data=request.data)
        ser.is_valid(raise_exception=True)
        run = ser.save(id=pk, user=request.user) if existing is None else ser.save()
        return Response(self.get_serializer(run).data, status=status.HTTP_201_CREATED if existing is None else status.HTTP_200_OK)
