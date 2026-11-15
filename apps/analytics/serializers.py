from rest_framework import serializers

from apps.exercises.serializers import IsoUtcField

from .models import TRIGGERS, DistractionEvent, FocusSession


class DistractionSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField()
    source = serializers.ChoiceField(choices=["user"], default="user", write_only=True)
    at = IsoUtcField()
    trigger = serializers.ChoiceField(choices=[t[0] for t in TRIGGERS])
    sessionId = serializers.UUIDField(source="session_id", required=False, allow_null=True)
    offsetSeconds = serializers.IntegerField(source="offset_seconds", required=False, allow_null=True, min_value=0)
    outcome = serializers.ChoiceField(choices=["resisted", "gave-in"], required=False, allow_blank=True)
    intensity = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)

    class Meta:
        model = DistractionEvent
        fields = ["id", "source", "at", "trigger", "kind", "sessionId", "offsetSeconds", "outcome", "intensity", "note"]

    def validate(self, x):
        if x["kind"] == "interruption" and x.get("outcome"):
            raise serializers.ValidationError({"outcome": "only urges have an outcome."})
        if x["kind"] == "urge" and x.get("session_id"):
            raise serializers.ValidationError({"sessionId": "urges are not tied to a focus session."})
        return x

    def to_representation(self, obj):
        d = super().to_representation(obj)
        d["source"] = "user"
        for k in ("sessionId", "offsetSeconds", "intensity"):
            if d.get(k) is None:
                d.pop(k)
        for k in ("outcome", "note"):
            if not d.get(k):
                d.pop(k)
        return d


class FocusSessionSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField()
    source = serializers.ChoiceField(choices=["user"], default="user", write_only=True)
    plannedMinutes = serializers.IntegerField(source="planned_minutes", min_value=1, max_value=240)
    startedAt = IsoUtcField(source="started_at")
    endedAt = IsoUtcField(source="ended_at")
    focusedSeconds = serializers.IntegerField(source="focused_seconds", min_value=0, max_value=6 * 3600)
    rating = serializers.ChoiceField(choices=["hard", "okay", "good"], required=False, allow_blank=True)
    goal = serializers.CharField(max_length=200, required=False, allow_blank=True)

    class Meta:
        model = FocusSession
        fields = ["id", "source", "goal", "plannedMinutes", "startedAt", "endedAt", "focusedSeconds", "status", "rating"]

    def validate(self, x):
        if x["ended_at"] < x["started_at"]:
            raise serializers.ValidationError({"endedAt": "endedAt is before startedAt."})
        span = (x["ended_at"] - x["started_at"]).total_seconds()
        if x["focused_seconds"] > span + 5:
            raise serializers.ValidationError({"focusedSeconds": "longer than the time between startedAt and endedAt."})
        return x

    def to_representation(self, obj):
        d = super().to_representation(obj)
        d["source"] = "user"
        if not d.get("rating"):
            d.pop("rating", None)
        return d


class FocusSessionCreateSerializer(serializers.Serializer):
    """repository.addSession(session, interruptions): both are stored in one transaction."""

    session = FocusSessionSerializer()
    interruptions = DistractionSerializer(many=True, required=False, max_length=500)

    def validate(self, x):
        sid = x["session"]["id"]
        for i, d in enumerate(x.get("interruptions", [])):
            if d["kind"] != "interruption":
                raise serializers.ValidationError({f"interruptions[{i}].kind": "must be 'interruption'."})
            if d.get("session_id") not in (None, sid):
                raise serializers.ValidationError({f"interruptions[{i}].sessionId": "must match session.id."})
        return x
