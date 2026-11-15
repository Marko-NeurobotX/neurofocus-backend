from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.db.models import Count
from unfold.admin import ModelAdmin, StackedInline, TabularInline
from unfold.contrib.filters.admin import RangeDateFilter
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from . import consent
from .admin_filters import ProfileValidConsentFilter, UserValidConsentFilter
from .models import ConsentDocument, ConsentEvent, Preferences, Profile, User

admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    pass


def can_see_notes(request) -> bool:
    return request.user.has_perm("accounts.view_sensitive_notes")


class ProfileInline(StackedInline):
    model = Profile
    can_delete = False
    extra = 0
    readonly_fields = ["research_consent", "research_consent_at", "research_consent_version"]

    def get_exclude(self, request, obj=None):
        return () if can_see_notes(request) else ("staff_note",)


class PreferencesInline(StackedInline):
    model = Preferences
    can_delete = False
    extra = 0


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    inlines = [ProfileInline, PreferencesInline]

    def get_inlines(self, request, obj):
        extra = [ConsentEventInline] if obj and request.user.has_perm("accounts.view_consentevent") else []
        return [*self.inlines, *extra]
    ordering = ["-date_joined"]
    list_display = ["email", "display_name", "results", "date_joined", "last_login", "is_staff", "is_active"]
    list_filter = [("date_joined", RangeDateFilter), "is_staff", "is_active", "groups", UserValidConsentFilter]
    list_filter_submit = True
    search_fields = ["email", "profile__name"]
    readonly_fields = ["date_joined", "last_login"]
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Uloge i dozvole", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Datumi", {"fields": ("date_joined", "last_login")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)
    filter_horizontal = ("groups", "user_permissions")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("profile").annotate(n_results=Count("exercise_results"))

    @display(description="Ime")
    def display_name(self, obj):
        return getattr(obj, "profile", None) and obj.profile.name or "—"

    @display(description="Rezultata", ordering="n_results")
    def results(self, obj):
        return obj.n_results

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        Profile.objects.get_or_create(user=obj)
        Preferences.objects.get_or_create(user=obj)


class ConsentEventInline(TabularInline):
    """On the user page (events belong to the user, not the profile)."""

    model = ConsentEvent
    fk_name = "user"
    extra = 0
    can_delete = False
    fields = ["at", "action", "document", "source"]
    readonly_fields = fields
    verbose_name_plural = "Istorija pristanka za istraživanje"

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.has_perm("accounts.view_consentevent")


@admin.register(Profile)
class ProfileAdmin(ModelAdmin):
    list_display = ["user", "name", "goals", "consent_status", "onboarded_at", "timezone"]
    list_filter = [ProfileValidConsentFilter, ("onboarded_at", RangeDateFilter)]
    list_filter_submit = True
    search_fields = ["user__email", "name"]
    # Consent is changed only by the user (app) — never edited here.
    readonly_fields = ["user", "updated_at", "research_consent", "research_consent_at", "research_consent_version"]

    def get_exclude(self, request, obj=None):
        return () if can_see_notes(request) else ("staff_note",)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        return fields + ["consent_history"] if request.user.has_perm("accounts.view_consentevent") else fields

    @display(description="Istorija pristanka za istraživanje")
    def consent_history(self, obj):
        from django.utils.html import format_html_join

        rows = obj.user.consent_events.order_by("-at", "-id")
        if not rows:
            return "—"
        return format_html_join(
            "", "<div>{} · {} · verzija {} · {}</div>",
            ((e.at.strftime("%d.%m.%Y %H:%M"), e.get_action_display(), e.document_id or "—", e.get_source_display()) for e in rows),
        )

    @display(description="Pristanak", label={"važeći": "success", "stara verzija": "warning", "ne": "info"})
    def consent_status(self, obj):
        if consent.is_valid(obj):
            return "važeći"
        return "stara verzija" if obj.research_consent else "ne"


@admin.register(ConsentDocument)
class ConsentDocumentAdmin(ModelAdmin):
    list_display = ["version", "title", "published_at", "is_current", "consents"]
    readonly_fields = ["consents"]

    @display(description="Važećih pristanaka")
    def consents(self, obj):
        return Profile.objects.filter(research_consent=True, research_consent_version=obj.version).count() if obj.pk else 0

    # Publishing or editing consent text changes what users agree to: superusers only.
    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and (obj is None or not obj.events.exists())

    def has_delete_permission(self, request, obj=None):
        return False
