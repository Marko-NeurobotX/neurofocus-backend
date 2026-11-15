from django.contrib import admin
from unfold.admin import ModelAdmin
from unfold.contrib.filters.admin import AutocompleteSelectFilter, ChoicesDropdownFilter, RangeDateTimeFilter
from unfold.decorators import action, display

from apps.exercises.admin import csv_response
from apps.exercises.admin_research import ResearchExportBannerMixin
from apps.exercises.research import consenting, participant

from .models import DistractionEvent, FocusSession


@admin.register(FocusSession)
class FocusSessionAdmin(ResearchExportBannerMixin, ModelAdmin):
    list_display = ["started_at", "user", "planned_minutes", "focused_minutes", "status", "rating", "interruptions"]
    list_filter = [("user", AutocompleteSelectFilter), "status", "rating", ("started_at", RangeDateTimeFilter)]
    actions = ["export_research_csv"]

    @action(description="Izvezi fokus sesije za istraživanje (CSV, samo uz pristanak, bez ciljeva)", permissions=["export"])
    def export_research_csv(self, request, queryset):
        allowed = consenting(queryset)
        header = ["participant", "session_id", "started_at", "ended_at", "planned_minutes", "focused_seconds", "status", "rating", "interruptions"]
        rows = (
            [participant(s.user_id), s.id, s.started_at.isoformat(), s.ended_at.isoformat(), s.planned_minutes, s.focused_seconds,
             s.status, s.rating, s.interruption_events.count()]
            for s in allowed.iterator()
        )
        return csv_response("neurofocus-fokus-istrazivanje.csv", header, rows, excluded=queryset.count() - allowed.count())

    def has_export_permission(self, request):
        return request.user.has_perm("exercises.export_results")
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
class DistractionEventAdmin(ResearchExportBannerMixin, ModelAdmin):
    list_display = ["at", "user", "kind", "trigger", "outcome", "intensity"]
    list_filter = [("user", AutocompleteSelectFilter), "kind", ("trigger", ChoicesDropdownFilter), "outcome", ("at", RangeDateTimeFilter)]
    actions = ["export_research_csv"]

    @action(description="Izvezi ometanja za istraživanje (CSV, samo uz pristanak, bez bilješki)", permissions=["export"])
    def export_research_csv(self, request, queryset):
        allowed = consenting(queryset)
        header = ["participant", "event_id", "at", "kind", "trigger", "outcome", "intensity", "session_id", "offset_seconds"]
        rows = ([participant(e.user_id), e.id, e.at.isoformat(), e.kind, e.trigger, e.outcome, e.intensity, e.session_id, e.offset_seconds] for e in allowed.iterator())
        return csv_response("neurofocus-ometanja-istrazivanje.csv", header, rows, excluded=queryset.count() - allowed.count())

    def has_export_permission(self, request):
        return request.user.has_perm("exercises.export_results")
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
