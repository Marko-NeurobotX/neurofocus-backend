from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.db.models import Count
from unfold.admin import ModelAdmin, StackedInline
from unfold.contrib.filters.admin import RangeDateFilter
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from .models import Preferences, Profile, User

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
    ordering = ["-date_joined"]
    list_display = ["email", "display_name", "results", "date_joined", "last_login", "is_staff", "is_active"]
    list_filter = [("date_joined", RangeDateFilter), "is_staff", "is_active", "groups", "profile__research_consent"]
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


@admin.register(Profile)
class ProfileAdmin(ModelAdmin):
    list_display = ["user", "name", "goals", "research_consent", "onboarded_at", "timezone"]
    list_filter = ["research_consent", ("onboarded_at", RangeDateFilter)]
    list_filter_submit = True
    search_fields = ["user__email", "name"]
    readonly_fields = ["user", "updated_at"]

    def get_exclude(self, request, obj=None):
        return () if can_see_notes(request) else ("staff_note",)
