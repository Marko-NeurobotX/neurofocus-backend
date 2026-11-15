import re

from rest_framework import serializers

from .models import ExerciseDefinition, ExerciseResult, ExerciseTrial, Level, ProgramId, ProgramRun

OUTCOMES = {
    "choice": {"correct", "incorrect", "timeout"},
    "detection": {"hit", "miss", "false-alarm", "correct-rejection", "incorrect"},
    "recall": {"correct", "incorrect"},
}
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$")
MAX_TRIALS = 2000


class IsoUtcField(serializers.DateTimeField):
    """Accepts only the frontend's `toISOString()` form (UTC, 'Z')."""

    def to_internal_value(self, value):
        if not isinstance(value, str) or not ISO_UTC.match(value):
            raise serializers.ValidationError("Must be an ISO-8601 UTC timestamp ending in 'Z'.")
        return super().to_internal_value(value)

    def to_representation(self, value):
        if value is None:
            return None
        from datetime import timezone as tz

        v = value.astimezone(tz.utc)
        return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"


class ParamDictField(serializers.DictField):
    """Record<string, number | string | boolean>."""

    def to_internal_value(self, data):
        data = super().to_internal_value(data)
        for k, v in data.items():
            if not isinstance(v, (int, float, str, bool)) or v is None:
                raise serializers.ValidationError(f"{k}: must be a number, string or boolean.")
        return data


class DifficultySerializer(serializers.Serializer):
    level = serializers.ChoiceField(choices=Level.choices)
    params = ParamDictField()
    options = ParamDictField()


class ViewportSerializer(serializers.Serializer):
    width = serializers.IntegerField(min_value=0)
    height = serializers.IntegerField(min_value=0)


class ContextSerializer(serializers.Serializer):
    timezone = serializers.CharField(max_length=64)
    tzOffsetMinutes = serializers.IntegerField(min_value=-840, max_value=840)
    locale = serializers.CharField(max_length=35)
    inputMethod = serializers.ChoiceField(choices=["keyboard", "mouse", "touch", "pen", "mixed", "none"])
    viewport = ViewportSerializer()
    devicePixelRatio = serializers.FloatField(min_value=0)
    reducedMotion = serializers.BooleanField()
    userAgent = serializers.CharField(max_length=400, allow_blank=True)
    appVersion = serializers.CharField(max_length=40)


class TrialSerializer(serializers.Serializer):
    index = serializers.IntegerField(min_value=0)
    block = serializers.IntegerField(min_value=0)
    condition = serializers.CharField(max_length=40)
    stimulus = serializers.CharField(max_length=200, allow_blank=True)
    stimulusData = serializers.DictField(required=False)
    responseMode = serializers.ChoiceField(choices=list(OUTCOMES))
    scored = serializers.BooleanField()
    expected = serializers.CharField(max_length=80, allow_null=True)
    response = serializers.CharField(max_length=80, allow_null=True)
    correct = serializers.BooleanField()
    rtMs = serializers.IntegerField(min_value=0, max_value=600_000, allow_null=True)
    outcome = serializers.ChoiceField(choices=sorted(set().union(*OUTCOMES.values())))
    anticipation = serializers.BooleanField(required=False)
    level = serializers.IntegerField(required=False)
    input = serializers.ChoiceField(choices=["keyboard", "mouse", "touch", "pen"], required=False)

    def validate(self, t):
        if t["outcome"] not in OUTCOMES[t["responseMode"]]:
            raise serializers.ValidationError({"outcome": f"'{t['outcome']}' is not valid for {t['responseMode']}."})
        return t


class ExerciseResultInputSerializer(serializers.Serializer):
    """
    POST body: a schema-3 ExerciseResult exactly as the frontend stores it.
    Mirrors validateExerciseResult() in src/data/validate.ts, plus stricter checks.
    """

    id = serializers.UUIDField()
    schemaVersion = serializers.IntegerField()
    taskVersion = serializers.IntegerField(min_value=1)
    source = serializers.CharField()
    exerciseId = serializers.SlugRelatedField(slug_field="id", queryset=ExerciseDefinition.objects.filter(is_active=True))
    sessionId = serializers.UUIDField()
    variant = serializers.CharField(max_length=40, required=False)
    difficulty = DifficultySerializer()
    configKey = serializers.CharField(max_length=200)
    seed = serializers.IntegerField(min_value=-(2**63), max_value=2**63 - 1)
    startedAt = IsoUtcField()
    completedAt = IsoUtcField()
    durationMs = serializers.IntegerField(min_value=0, max_value=6 * 3600 * 1000)
    interruptions = serializers.IntegerField(min_value=0, max_value=1000)
    trials = TrialSerializer(many=True, allow_empty=True, max_length=MAX_TRIALS)
    metrics = serializers.DictField(child=serializers.FloatField())
    primaryMetric = serializers.CharField(max_length=40)
    accuracy = serializers.FloatField(min_value=0, max_value=1)
    medianRtMs = serializers.IntegerField(min_value=0, required=False)
    context = ContextSerializer(required=False)

    def validate_schemaVersion(self, v):
        if v != 3:
            raise serializers.ValidationError("schemaVersion must be 3.")
        return v

    def validate_source(self, v):
        # Demo records are generated fixtures; they must never become stored user data.
        if v != "user":
            raise serializers.ValidationError("Only source='user' results are accepted; demo data stays on the device.")
        return v

    def validate(self, x):
        errors: dict[str, str] = {}
        ex = x["exerciseId"]
        if x["completedAt"] < x["startedAt"]:
            errors["completedAt"] = "completedAt is before startedAt."
        level = x["difficulty"]["level"]
        if level not in ex.levels:
            errors["difficulty.level"] = f"{ex.id} has no level '{level}'."
        variant = x.get("variant")
        if variant and variant not in ex.variants:
            errors["variant"] = f"{ex.id} has no variant '{variant}'."
        parts = x["configKey"].split("|")
        if len(parts) != 4:
            errors["configKey"] = "configKey must have 4 '|'-separated parts."
        elif parts[0] != ex.id or parts[1] != (variant or "default") or parts[2] != level:
            errors["configKey"] = "configKey does not match exerciseId, variant and level."
        if not ex.versions.filter(version=x["taskVersion"]).exists():
            errors["taskVersion"] = f"Unknown task version {x['taskVersion']} for {ex.id}."
        if x["primaryMetric"] not in x["metrics"]:
            errors["primaryMetric"] = "primary metric value missing from metrics."
        indexes = [t["index"] for t in x["trials"]]
        if len(set(indexes)) != len(indexes):
            errors["trials"] = "trial indexes must be unique."
        scored = [t for t in x["trials"] if t["scored"]]
        if x["trials"]:
            acc = sum(1 for t in scored if t["correct"]) / len(scored) if scored else 0
            if abs(acc - x["accuracy"]) > 1e-9:
                errors["accuracy"] = "accuracy does not equal correct ÷ scored trials."
        if errors:
            raise serializers.ValidationError(errors)
        return x


class TrialOutputSerializer(serializers.ModelSerializer):
    stimulusData = serializers.JSONField(source="stimulus_data")
    responseMode = serializers.CharField(source="response_mode")
    rtMs = serializers.IntegerField(source="rt_ms")

    class Meta:
        model = ExerciseTrial
        fields = ["index", "block", "condition", "stimulus", "stimulusData", "responseMode", "scored", "expected", "response",
                  "correct", "rtMs", "outcome", "anticipation", "level", "input"]

    def to_representation(self, obj):
        d = super().to_representation(obj)
        # Match the frontend TrialRecord: optional keys are omitted, not null/false/"".
        for k, empty in (("stimulusData", None), ("anticipation", False), ("level", None), ("input", "")):
            if d.get(k) == empty:
                d.pop(k)
        return d


class ExerciseResultSerializer(serializers.ModelSerializer):
    """Read shape: the frontend ExerciseResult plus server-side verification fields."""

    schemaVersion = serializers.IntegerField(source="schema_version")
    source = serializers.CharField(read_only=True)
    taskVersion = serializers.IntegerField(source="task_version")
    exerciseId = serializers.CharField(source="exercise_id")
    sessionId = serializers.UUIDField(source="session_id")
    difficulty = serializers.SerializerMethodField()
    configKey = serializers.CharField(source="config_key")
    startedAt = IsoUtcField(source="started_at")
    completedAt = IsoUtcField(source="completed_at")
    durationMs = serializers.IntegerField(source="duration_ms")
    primaryMetric = serializers.CharField(source="primary_metric")
    medianRtMs = serializers.IntegerField(source="median_rt_ms", allow_null=True)
    trialCount = serializers.IntegerField(source="trial_count")
    validation = serializers.SerializerMethodField()
    receivedAt = IsoUtcField(source="received_at")

    class Meta:
        model = ExerciseResult
        fields = ["id", "schemaVersion", "taskVersion", "source", "exerciseId", "sessionId", "variant", "difficulty", "configKey", "seed",
                  "startedAt", "completedAt", "durationMs", "interruptions", "trialCount", "metrics", "primaryMetric", "accuracy",
                  "medianRtMs", "context", "validation", "receivedAt"]

    def get_difficulty(self, obj) -> dict:
        return {"level": obj.level, "params": obj.params, "options": obj.options}

    def get_validation(self, obj) -> dict:
        return {"status": obj.validation_status, "notes": obj.validation_notes}

    def to_representation(self, obj):
        d = super().to_representation(obj)
        for k in ("variant", "medianRtMs", "context"):
            if d.get(k) in (None, ""):
                d.pop(k)
        return d


class ExerciseResultDetailSerializer(ExerciseResultSerializer):
    trials = TrialOutputSerializer(many=True, read_only=True)

    class Meta(ExerciseResultSerializer.Meta):
        fields = ExerciseResultSerializer.Meta.fields + ["trials"]


class ExerciseDefinitionSerializer(serializers.ModelSerializer):
    taskVersion = serializers.SerializerMethodField()
    serverScoring = serializers.SerializerMethodField()

    class Meta:
        model = ExerciseDefinition
        fields = ["id", "category", "evidence", "minutes", "levels", "variants", "taskVersion", "serverScoring"]

    def _latest(self, obj):
        versions = list(obj.versions.all())
        return max(versions, key=lambda v: v.version) if versions else None

    def get_taskVersion(self, obj) -> int | None:
        v = self._latest(obj)
        return v.version if v else None

    def get_serverScoring(self, obj) -> bool:
        v = self._latest(obj)
        return bool(v and v.server_scoring)


class ProgramStepField(serializers.JSONField):
    pass


class ProgramRunSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(read_only=True)
    programId = serializers.ChoiceField(source="program_id", choices=ProgramId.choices)
    startedAt = IsoUtcField(source="started_at")
    steps = serializers.ListField(child=serializers.DictField(), max_length=12)
    completed = serializers.ListField(child=serializers.CharField(allow_null=True, max_length=64), max_length=12)
    completedAt = IsoUtcField(source="completed_at", required=False, allow_null=True)
    abandonedAt = IsoUtcField(source="abandoned_at", required=False, allow_null=True)

    class Meta:
        model = ProgramRun
        fields = ["id", "programId", "startedAt", "steps", "completed", "completedAt", "abandonedAt"]

    def validate(self, x):
        steps, completed = x.get("steps", []), x.get("completed", [])
        if len(steps) != len(completed):
            raise serializers.ValidationError({"completed": "completed must have one entry per step."})
        for i, s in enumerate(steps):
            if s.get("kind") not in ("exercise", "focus"):
                raise serializers.ValidationError({f"steps[{i}].kind": "must be 'exercise' or 'focus'."})
        return x

    def to_representation(self, obj):
        d = super().to_representation(obj)
        for k in ("completedAt", "abandonedAt"):
            if d.get(k) is None:
                d.pop(k)
        return d
