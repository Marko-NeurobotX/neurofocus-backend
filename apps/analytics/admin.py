from django.contrib import admin
from unfold.admin import ModelAdmin
from unfold.contrib.filters.admin import ChoicesDropdownFilter, RangeDateTimeFilter
from unfold.decorators import display

from .models import DistractionEvent, FocusSession


@admin.register(FocusSession)
class FocusSessionAdmin(ModelAdmin):
    list_display = ["started_at", "user", "planned_minutes", "focused_minutes", "status", "rating", "interruptions"]
    list_filter = ["status", "rating", ("started_at", RangeDateTimeFilter)]
    list_filter_submit = True
    search_fields = ["user__email"]
    list_select_related = ["user"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in FocusSession._meta.fields]

    def get_exclude(self, request, obj=None):
        # The free-text goal can be personal.
        return () if request.user.has_perm("accounts.view_sensitive_notes") else ("goal",)

    def has_add_permission(self, request):
        return False

    @display(description="Fokus (min)", ordering="focused_seconds")
    def focused_minutes(self, obj):
        return round(obj.focused_seconds / 60, 1)

    @display(description="Prekidi")
    def interruptions(self, obj):
        return obj.interruption_events.count()


@admin.register(DistractionEvent)
class DistractionEventAdmin(ModelAdmin):
    list_display = ["at", "user", "kind", "trigger", "outcome", "intensity"]
    list_filter = ["kind", ("trigger", ChoicesDropdownFilter), "outcome", ("at", RangeDateTimeFilter)]
    list_filter_submit = True
    search_fields = ["user__email"]
    list_select_related = ["user"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in DistractionEvent._meta.fields if f.name != "note" or request.user.has_perm("accounts.view_sensitive_notes")]

    def get_exclude(self, request, obj=None):
        return () if request.user.has_perm("accounts.view_sensitive_notes") else ("note",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
