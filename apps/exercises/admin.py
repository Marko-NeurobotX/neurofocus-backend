import csv

from django.contrib import admin
from django.http import StreamingHttpResponse
from unfold.admin import ModelAdmin, TabularInline
from unfold.contrib.filters.admin import (
    AutocompleteSelectFilter,
    ChoicesDropdownFilter,
    RangeDateTimeFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import action, display

from apps.accounts.admin_filters import ValidConsentFilter

from .admin_research import ResearchExportBannerMixin
from .names import name as exercise_name
from .research import consenting, participant
from .models import (
    ExerciseConfiguration,
    ExerciseDefinition,
    ExerciseResult,
    ExerciseTaskVersion,
    ExerciseTrial,
    ProgramRun,
    ValidationStatus,
)


class Echo:
    def write(self, value):
        return value


def csv_response(filename: str, header: list[str], rows, excluded: int = 0):
    """Streams a CSV. `excluded` = selected records left out because their user has no valid consent (also in the file name)."""
    writer = csv.writer(Echo())
    if excluded:
        stem, ext = filename.rsplit(".", 1)
        filename = f"{stem}-izostavljeno-{excluded}.{ext}"

    def stream():
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow(row)

    response = StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["X-Excluded-Without-Consent"] = str(excluded)
    return response


class TaskVersionInline(TabularInline):
    model = ExerciseTaskVersion
    extra = 0


@admin.register(ExerciseDefinition)
class ExerciseDefinitionAdmin(ModelAdmin):
    list_display = ["id", "category", "evidence", "minutes", "is_active", "server_scoring"]
    list_filter = ["category", "evidence", "is_active"]
    inlines = [TaskVersionInline]

    @display(description="Serversko bodovanje", boolean=True)
    def server_scoring(self, obj):
        return obj.versions.filter(server_scoring=True).exists()


@admin.register(ExerciseConfiguration)
class ExerciseConfigurationAdmin(ModelAdmin):
    list_display = ["config_key", "exercise", "variant", "level", "options", "created_at"]
    list_filter = ["exercise", "level"]
    search_fields = ["config_key"]


class TrialInline(TabularInline):
    model = ExerciseTrial
    extra = 0
    can_delete = False
    fields = ["index", "block", "condition", "stimulus", "expected", "response", "correct", "rt_ms", "outcome", "anticipation", "level", "input"]
    readonly_fields = fields
    per_page = 50

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        # Trial-level behaviour data is gated by one explicit permission, not the model's default view perm.
        return request.user.has_perm("exercises.view_trial_details")


@admin.register(ExerciseResult)
class ExerciseResultAdmin(ResearchExportBannerMixin, ModelAdmin):
    list_display = ["completed_at", "user", "exercise_title", "level", "task_version", "primary", "accuracy_pct", "median_rt_ms", "trial_count", "status_badge"]
    list_filter = [
        ("user", AutocompleteSelectFilter),
        ("exercise", RelatedDropdownFilter),
        ("level", ChoicesDropdownFilter),
        "task_version",
        ("validation_status", ChoicesDropdownFilter),
        ValidConsentFilter,
        ("completed_at", RangeDateTimeFilter),
    ]
    list_filter_submit = True
    search_fields = ["user__email", "config_key", "id", "session_id"]
    date_hierarchy = "completed_at"
    list_select_related = ["user", "exercise"]
    actions = ["export_results_csv", "export_trials_csv"]
    readonly_fields = [f.name for f in ExerciseResult._meta.fields]
    fieldsets = (
        (None, {"fields": ("id", "user", "exercise", "task_version", "configuration", "config_key", "session_id", "source")}),
        ("Postavke", {"fields": ("variant", "level", "params", "options", "seed")}),
        ("Vrijeme", {"fields": ("started_at", "completed_at", "duration_ms", "interruptions", "received_at")}),
        ("Rezultat", {"fields": ("primary_metric", "accuracy", "median_rt_ms", "trial_count", "metrics")}),
        ("Provjera", {"fields": ("validation_status", "server_metrics", "validation_notes", "payload_sha256", "schema_version")}),
        ("Kontekst", {"fields": ("context",), "classes": ["collapse"]}),
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_inlines(self, request, obj):
        return [TrialInline] if request.user.has_perm("exercises.view_trial_details") else []

    def get_fieldsets(self, request, obj=None):
        fs = super().get_fieldsets(request, obj)
        if request.user.has_perm("exercises.view_trial_details"):
            return fs
        return [f for f in fs if f[0] != "Kontekst"]

    @display(description="Vježba", ordering="exercise")
    def exercise_title(self, obj):
        return exercise_name(obj.exercise_id)

    @display(description="Primarna metrika")
    def primary(self, obj):
        v = obj.primary_value
        return f"{obj.primary_metric} = {v:g}" if v is not None else "—"

    @display(description="Tačnost", ordering="accuracy")
    def accuracy_pct(self, obj):
        return f"{obj.accuracy * 100:.1f} %"

    @display(
        description="Provjera",
        ordering="validation_status",
        label={
            ValidationStatus.VERIFIED: "success",
            ValidationStatus.MISMATCH: "danger",
            ValidationStatus.UNVERIFIED: "info",
        },
    )
    def status_badge(self, obj):
        return obj.validation_status, obj.get_validation_status_display()

    @action(description="Izvezi rezultate za istraživanje (CSV, samo uz pristanak)", permissions=["export"])
    def export_results_csv(self, request, queryset):
        rows_qs = consenting(queryset).select_related("exercise")
        header = ["participant", "result_id", "exercise", "task_version", "config_key", "level", "variant", "session_id", "started_at",
                  "completed_at", "duration_ms", "interruptions", "trial_count", "primary_metric", "primary_value", "accuracy",
                  "median_rt_ms", "validation_status"]
        rows = (
            [participant(r.user_id), r.id, r.exercise_id, r.task_version, r.config_key, r.level, r.variant, r.session_id,
             r.started_at.isoformat(), r.completed_at.isoformat(), r.duration_ms, r.interruptions, r.trial_count, r.primary_metric,
             r.primary_value, r.accuracy, r.median_rt_ms, r.validation_status]
            for r in rows_qs.iterator()
        )
        return csv_response("neurofocus-rezultati-istrazivanje.csv", header, rows, excluded=queryset.count() - rows_qs.count())

    @action(description="Izvezi pokušaje za istraživanje (CSV, samo uz pristanak)", permissions=["export_trials"])
    def export_trials_csv(self, request, queryset):
        allowed = consenting(queryset)
        trials = ExerciseTrial.objects.filter(result__in=allowed).select_related("result").order_by("result_id", "index")
        header = ["participant", "result_id", "exercise", "task_version", "config_key", "index", "block", "condition", "stimulus",
                  "response_mode", "scored", "expected", "response", "correct", "rt_ms", "outcome", "anticipation", "level", "input"]
        rows = (
            [participant(t.result.user_id), t.result_id, t.result.exercise_id, t.result.task_version, t.result.config_key, t.index,
             t.block, t.condition, t.stimulus, t.response_mode, t.scored, t.expected, t.response, t.correct, t.rt_ms, t.outcome,
             t.anticipation, t.level, t.input]
            for t in trials.iterator()
        )
        return csv_response("neurofocus-pokusaji-istrazivanje.csv", header, rows, excluded=queryset.count() - allowed.count())

    def has_export_permission(self, request):
        return request.user.has_perm("exercises.export_results")

    def has_export_trials_permission(self, request):
        return request.user.has_perm("exercises.export_results") and request.user.has_perm("exercises.view_trial_details")


@admin.register(ProgramRun)
class ProgramRunAdmin(ModelAdmin):
    list_display = ["started_at", "user", "program_id", "progress", "run_status"]
    list_filter = ["program_id", ("started_at", RangeDateTimeFilter)]
    list_filter_submit = True
    search_fields = ["user__email"]
    readonly_fields = ["id", "user", "program_id", "started_at", "steps", "completed", "completed_at", "abandoned_at", "updated_at"]

    def has_add_permission(self, request):
        return False

    @display(description="Napredak")
    def progress(self, obj):
        done = sum(1 for c in obj.completed if c)
        return f"{done}/{len(obj.steps)}"

    @display(description="Status", label={"completed": "success", "abandoned": "warning", "active": "info"})
    def run_status(self, obj):
        return obj.status
