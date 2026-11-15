from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.db import transaction
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .export import export_user_data, user_state
from .schema import ERROR_RESPONSES
from drf_spectacular.types import OpenApiTypes

from .serializers import (
    ConsentDecisionSerializer,
    DeleteAccountSerializer,
    LoginSerializer,
    MeSerializer,
    PasswordChangeSerializer,
    PreferencesSerializer,
    ProfileSerializer,
    RegisterSerializer,
)

CsrfResponse = inline_serializer("Csrf", fields={"csrfToken": serializers.CharField()})


class EnforceCsrf:
    """
    DRF only checks CSRF for already-authenticated session requests. Login and
    registration must be protected too (login CSRF), so check them explicitly.
    """

    def initial(self, request, *args, **kwargs):
        SessionAuthentication().enforce_csrf(request)
        super().initial(request, *args, **kwargs)


def me_payload(user):
    return MeSerializer(user).data


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Sets the `csrftoken` cookie. Call once before the first POST; send it back as `X-CSRFToken`."""

    permission_classes = [AllowAny]

    @extend_schema(tags=["auth"], summary="CSRF kolačić", responses=CsrfResponse)
    def get(self, request):
        return Response({"csrfToken": get_token(request)})


class RegisterView(EnforceCsrf, APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(tags=["auth"], summary="Registracija", request=RegisterSerializer, responses={201: MeSerializer, **ERROR_RESPONSES})
    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = ser.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return Response(me_payload(user), status=status.HTTP_201_CREATED)


class LoginView(EnforceCsrf, APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(tags=["auth"], summary="Prijava", request=LoginSerializer, responses={200: MeSerializer, **ERROR_RESPONSES})
    def post(self, request):
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = authenticate(request, email=ser.validated_data["email"].strip().lower(), password=ser.validated_data["password"])
        if user is None:
            # Same message for unknown email and wrong password.
            raise serializers.ValidationError({"detail": "Pogrešan email ili lozinka."})
        login(request, user)  # rotates the session key
        return Response(me_payload(user))


class LogoutView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(tags=["auth"], summary="Odjava", request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordChangeView(APIView):
    @extend_schema(tags=["auth"], summary="Promjena lozinke", request=PasswordChangeSerializer, responses={204: None, **ERROR_RESPONSES})
    def post(self, request):
        ser = PasswordChangeSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        request.user.set_password(ser.validated_data["newPassword"])
        request.user.save(update_fields=["password"])
        update_session_auth_hash(request, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["me"], summary="Trenutni korisnik", responses={200: MeSerializer, **ERROR_RESPONSES})
    def get(self, request):
        return Response(me_payload(request.user))

    @extend_schema(
        tags=["me"],
        summary="Obriši nalog",
        description="Permanently deletes the account and every record it owns (results, trials, focus sessions, distractions, programmes). Requires the current password.",
        request=DeleteAccountSerializer,
        responses={204: None, **ERROR_RESPONSES},
    )
    def delete(self, request):
        ser = DeleteAccountSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not request.user.check_password(ser.validated_data["password"]):
            raise serializers.ValidationError({"password": "Pogrešna lozinka."})
        user = request.user
        with transaction.atomic():
            logout(request)
            user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyDataView(APIView):
    @extend_schema(
        tags=["me"],
        summary="Obriši sve moje zapise (nalog ostaje)",
        description="repository.clearAll(): removes results, trials, focus sessions, distractions and programme runs, and resets profile and preferences. The account and session stay.",
        request=None,
        responses={204: None, **ERROR_RESPONSES},
    )
    def delete(self, request):
        from .models import Preferences, Profile

        user = request.user
        with transaction.atomic():
            for rel in ("exercise_results", "focus_sessions", "distractions", "program_runs"):
                getattr(user, rel).all().delete()
            Profile.objects.filter(user=user).update(name="", goals=[], onboarded_at=None)
            Preferences.objects.filter(user=user).delete()
            Preferences.objects.create(user=user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProfileView(APIView):
    @extend_schema(tags=["me"], summary="Profil", responses=ProfileSerializer)
    def get(self, request):
        return Response(ProfileSerializer(request.user.profile).data)

    @extend_schema(tags=["me"], summary="Izmijeni profil", request=ProfileSerializer, responses={200: ProfileSerializer, **ERROR_RESPONSES})
    def patch(self, request):
        ser = ProfileSerializer(request.user.profile, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


class PreferencesView(APIView):
    @extend_schema(tags=["me"], summary="Podešavanja", responses=PreferencesSerializer)
    def get(self, request):
        return Response(PreferencesSerializer(request.user.preferences).data)

    @extend_schema(
        tags=["me"], summary="Izmijeni podešavanja (patch)", request=PreferencesSerializer, responses={200: PreferencesSerializer, **ERROR_RESPONSES}
    )
    def patch(self, request):
        ser = PreferencesSerializer(request.user.preferences, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


class ExportView(APIView):
    @extend_schema(
        tags=["me"],
        summary="Izvoz svih mojih podataka",
        description="Everything stored for the signed-in user, in the frontend `AppData` shape (+ account). Served as a JSON download.",
        responses={200: inline_serializer("Export", fields={"account": serializers.DictField(), "data": serializers.DictField()})},
    )
    def get(self, request):
        response = Response(export_user_data(request.user))
        response["Content-Disposition"] = 'attachment; filename="neurofocus-izvoz.json"'
        return response


class StateView(APIView):
    @extend_schema(
        tags=["me"],
        summary="Radna kopija naloga (bez pokušaja)",
        description="What the app loads on start: profile, preferences, focus sessions, distractions, programme runs and results with `trialCount` but without trials. Use me/export/ for a complete download.",
        responses={200: inline_serializer("State", fields={"trialsIncluded": serializers.BooleanField(), "account": serializers.DictField(), "data": serializers.DictField()})},
    )
    def get(self, request):
        return Response(user_state(request.user))


def consent_payload(user) -> dict:
    from .consent import current_document, status
    from .serializers import ConsentDocumentSerializer, ConsentEventSerializer

    document = current_document()
    return {
        "current": ConsentDocumentSerializer(document).data if document else None,
        "status": status(user),
        "history": ConsentEventSerializer(user.consent_events.order_by("-at", "-id")[:50], many=True).data,
    }


class ConsentView(APIView):
    @extend_schema(
        tags=["me"],
        summary="Pristanak za istraživanje",
        description="The current consent text and version, this user's consent status, and the history of their decisions. Using the app never depends on it.",
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def get(self, request):
        return Response(consent_payload(request.user))

    @extend_schema(
        tags=["me"],
        summary="Daj ili povuci pristanak",
        description="Opt-in requires the version the user read; it must be the current one (409 otherwise). Withdrawal is always accepted. Every decision is recorded.",
        request=ConsentDecisionSerializer,
        responses={200: OpenApiTypes.OBJECT, **ERROR_RESPONSES},
    )
    def post(self, request):
        from .consent import ConsentError, grant, withdraw
        from .errors import Conflict

        ser = ConsentDecisionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if ser.validated_data["granted"]:
            try:
                grant(request.user, ser.validated_data["version"])
            except ConsentError as e:
                raise Conflict(str(e))
        elif request.user.profile.research_consent:
            withdraw(request.user)
        return Response(consent_payload(request.user))
