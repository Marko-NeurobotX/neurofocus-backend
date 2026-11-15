from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from . import consent
from .models import Preferences, Profile

User = get_user_model()
GOALS = ["study", "deep-work", "less-scrolling", "attention-practice", "better-breaks"]


class ProfileSerializer(serializers.ModelSerializer):
    """Frontend Profile plus server-side timezone and research consent. staff_note is never exposed."""

    onboardedAt = serializers.DateTimeField(source="onboarded_at", allow_null=True, required=False)
    goals = serializers.ListField(child=serializers.ChoiceField(choices=GOALS), max_length=len(GOALS), required=False)
    researchConsent = serializers.BooleanField(
        source="research_consent",
        required=False,
        help_text="Read: valid consent for the current consent version. Write (kept for compatibility): true = consent to the current version, false = withdraw. Prefer /me/consent/.",
    )

    class Meta:
        model = Profile
        fields = ["name", "goals", "onboardedAt", "timezone", "researchConsent"]

    def validate_timezone(self, v):
        import zoneinfo

        if v not in zoneinfo.available_timezones():
            raise serializers.ValidationError("Unknown IANA timezone.")
        return v

    def to_representation(self, instance):
        d = super().to_representation(instance)
        d["researchConsent"] = consent.is_valid(instance)
        return d

    def update(self, instance, data):
        if "research_consent" in data:
            wanted = data.pop("research_consent")
            if wanted and not consent.is_valid(instance):
                document = consent.current_document()
                if document is None:
                    raise serializers.ValidationError({"researchConsent": "Trenutno nema objavljenog teksta pristanka."})
                consent.grant(instance.user, document.version)
            elif not wanted and instance.research_consent:
                consent.withdraw(instance.user)
            instance.refresh_from_db()
        if "goals" in data:
            data["goals"] = list(dict.fromkeys(data["goals"]))
        return super().update(instance, data)


class PreferencesSerializer(serializers.ModelSerializer):
    textSize = serializers.ChoiceField(source="text_size", choices=["default", "large"], required=False)
    highContrast = serializers.BooleanField(source="high_contrast", required=False)
    showDemoData = serializers.BooleanField(source="show_demo_data", required=False)
    defaultFocusMinutes = serializers.IntegerField(source="default_focus_minutes", min_value=5, max_value=120, required=False)
    stimulusPatterns = serializers.BooleanField(source="stimulus_patterns", required=False)

    class Meta:
        model = Preferences
        fields = ["theme", "motion", "textSize", "highContrast", "locale", "showDemoData", "defaultFocusMinutes", "stimulusPatterns"]


class MeSerializer(serializers.ModelSerializer):
    isStaff = serializers.BooleanField(source="is_staff", read_only=True)
    roles = serializers.SerializerMethodField()
    dateJoined = serializers.DateTimeField(source="date_joined", read_only=True)
    profile = ProfileSerializer(read_only=True)
    preferences = PreferencesSerializer(read_only=True)

    class Meta:
        model = User
        fields = ["id", "email", "isStaff", "roles", "dateJoined", "profile", "preferences"]

    def get_roles(self, obj) -> list[str]:
        roles = ["user"]
        if obj.is_staff:
            roles.append("staff")
        if obj.is_superuser:
            roles.append("admin")
        return roles + sorted(g.name for g in obj.groups.all())


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, style={"input_type": "password"}, max_length=128)
    name = serializers.CharField(max_length=40, required=False, allow_blank=True)

    def validate_email(self, v):
        v = v.strip().lower()
        if User.objects.filter(email__iexact=v).exists():
            raise serializers.ValidationError("Nalog s ovom adresom već postoji.")
        return v

    def validate(self, data):
        try:
            password_validation.validate_password(data["password"], User(email=data["email"]))
        except DjangoValidationError as e:
            raise serializers.ValidationError({"password": list(e.messages)})
        return data

    def save(self):
        d = self.validated_data
        user = User.objects.create_user(d["email"], d["password"])
        if d.get("name"):
            user.profile.name = d["name"].strip()
            user.profile.save(update_fields=["name"])
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})


class PasswordChangeSerializer(serializers.Serializer):
    currentPassword = serializers.CharField(write_only=True)
    newPassword = serializers.CharField(write_only=True, max_length=128)

    def validate(self, data):
        user = self.context["request"].user
        if not user.check_password(data["currentPassword"]):
            raise serializers.ValidationError({"currentPassword": "Pogrešna lozinka."})
        try:
            password_validation.validate_password(data["newPassword"], user)
        except DjangoValidationError as e:
            raise serializers.ValidationError({"newPassword": list(e.messages)})
        return data


class DeleteAccountSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)


class ConsentDocumentSerializer(serializers.Serializer):
    version = serializers.CharField()
    title = serializers.CharField()
    body = serializers.CharField()
    publishedAt = serializers.DateTimeField(source="published_at")


class ConsentEventSerializer(serializers.Serializer):
    action = serializers.CharField()
    version = serializers.CharField(source="document_id", allow_null=True)
    at = serializers.DateTimeField()
    source = serializers.CharField()


class ConsentDecisionSerializer(serializers.Serializer):
    granted = serializers.BooleanField(help_text="true = I consent to this version; false = withdraw.")
    version = serializers.CharField(required=False, help_text="Required when granted: the version the user read (must be current).")

    def validate(self, data):
        if data["granted"] and not data.get("version"):
            raise serializers.ValidationError({"version": "Pristanak se daje za određenu verziju teksta."})
        return data
