import uuid

from django.conf import settings
from django.db import models


class Category(models.TextChoices):
    ATTENTION = "attention", "Pažnja"
    MEMORY = "memory", "Radna memorija"
    CONTROL = "control", "Kontrola i fleksibilnost"
    SPEED = "speed", "Brzina obrade"


class Evidence(models.TextChoices):
    ESTABLISHED = "established", "Utemeljen postupak"
    INSPIRED = "inspired", "Inspirisan postupkom"
    EXPLORATORY = "exploratory", "Istraživački"


class Level(models.TextChoices):
    BEGINNER = "beginner", "Početni"
    INTERMEDIATE = "intermediate", "Srednji"
    ADVANCED = "advanced", "Napredni"
    ADAPTIVE = "adaptive", "Prilagodljivi"


class ExerciseDefinition(models.Model):
    """Reference data mirroring EXERCISE_META on the frontend. Seeded by migration."""

    id = models.SlugField(primary_key=True, max_length=40)
    category = models.CharField(max_length=12, choices=Category.choices)
    evidence = models.CharField(max_length=12, choices=Evidence.choices)
    minutes = models.PositiveSmallIntegerField()
    levels = models.JSONField(default=list)
    variants = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "vježba"
        verbose_name_plural = "vježbe"
        ordering = ["category", "id"]

    def __str__(self) -> str:
        return self.id


class ExerciseTaskVersion(models.Model):
    """One version of an exercise's generation + scoring code (TASK_VERSIONS)."""

    exercise = models.ForeignKey(ExerciseDefinition, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveSmallIntegerField()
    server_scoring = models.BooleanField(
        default=False, help_text="Server ima port bodovanja za ovu verziju i nezavisno provjerava metrike."
    )
    notes = models.TextField(blank=True)
    released_at = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "verzija zadatka"
        verbose_name_plural = "verzije zadataka"
        constraints = [models.UniqueConstraint(fields=["exercise", "version"], name="uniq_task_version")]
        ordering = ["exercise", "version"]

    def __str__(self) -> str:
        return f"{self.exercise_id} v{self.version}"


class ExerciseConfiguration(models.Model):
    """A distinct (exercise, variant, level, options) combination. Results compare only within one."""

    config_key = models.CharField(max_length=200, unique=True)
    exercise = models.ForeignKey(ExerciseDefinition, on_delete=models.PROTECT, related_name="configurations")
    variant = models.CharField(max_length=40, default="default")
    level = models.CharField(max_length=12, choices=Level.choices)
    options = models.CharField(max_length=120, default="-", help_text="Kanonski zapis opcija iz configKey.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "konfiguracija"
        verbose_name_plural = "konfiguracije"
        ordering = ["config_key"]

    def __str__(self) -> str:
        return self.config_key


class ValidationStatus(models.TextChoices):
    VERIFIED = "verified", "Provjereno na serveru"
    MISMATCH = "mismatch", "Neslaganje s klijentom"
    UNVERIFIED = "unverified", "Nije nezavisno provjereno"


class Source(models.TextChoices):
    USER = "user", "Korisnik"


class ExerciseResult(models.Model):
    """
    Schema-3 ExerciseResult. The client-generated UUID is the primary key and the
    idempotency key. `metrics` is what the client computed; `server_metrics` is
    the server's independent re-score (only for exercises with a ported scorer).
    """

    id = models.UUIDField(primary_key=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exercise_results")
    exercise = models.ForeignKey(ExerciseDefinition, on_delete=models.PROTECT, related_name="results")
    task_version = models.PositiveSmallIntegerField()
    configuration = models.ForeignKey(ExerciseConfiguration, on_delete=models.PROTECT, related_name="results")
    config_key = models.CharField(max_length=200, db_index=True)
    schema_version = models.PositiveSmallIntegerField(default=3)
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.USER)
    session_id = models.UUIDField(db_index=True)
    variant = models.CharField(max_length=40, blank=True)
    level = models.CharField(max_length=12, choices=Level.choices)
    params = models.JSONField(default=dict)
    options = models.JSONField(default=dict)
    seed = models.BigIntegerField()
    started_at = models.DateTimeField()
    completed_at = models.DateTimeField()
    duration_ms = models.PositiveIntegerField()
    interruptions = models.PositiveSmallIntegerField(default=0)
    trial_count = models.PositiveIntegerField(default=0)
    metrics = models.JSONField(default=dict)
    primary_metric = models.CharField(max_length=40)
    accuracy = models.FloatField()
    median_rt_ms = models.PositiveIntegerField(null=True, blank=True)
    context = models.JSONField(null=True, blank=True)
    server_metrics = models.JSONField(null=True, blank=True)
    validation_status = models.CharField(max_length=12, choices=ValidationStatus.choices, db_index=True)
    validation_notes = models.JSONField(default=list, blank=True)
    payload_sha256 = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "rezultat vježbe"
        verbose_name_plural = "rezultati vježbi"
        ordering = ["-completed_at"]
        indexes = [
            models.Index(fields=["user", "exercise", "-completed_at"], name="result_user_ex_time"),
            models.Index(fields=["user", "config_key", "task_version", "completed_at"], name="result_user_cfg"),
            models.Index(fields=["exercise", "level", "task_version"], name="result_ex_level_ver"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(accuracy__gte=0, accuracy__lte=1), name="result_accuracy_0_1"),
            models.CheckConstraint(condition=models.Q(completed_at__gte=models.F("started_at")), name="result_time_order"),
        ]
        permissions = [
            ("view_trial_details", "Može vidjeti pojedinačne pokušaje (detaljni podaci o ponašanju)"),
            ("export_results", "Može izvesti rezultate u CSV"),
        ]

    def __str__(self) -> str:
        return f"{self.exercise_id} {self.completed_at:%Y-%m-%d %H:%M}"

    @property
    def primary_value(self) -> float | None:
        v = self.metrics.get(self.primary_metric)
        return v if isinstance(v, (int, float)) else None


class ResponseMode(models.TextChoices):
    CHOICE = "choice"
    DETECTION = "detection"
    RECALL = "recall"


class ExerciseTrial(models.Model):
    """One TrialRecord. Stored relationally so research queries don't parse JSON blobs."""

    result = models.ForeignKey(ExerciseResult, on_delete=models.CASCADE, related_name="trials")
    index = models.PositiveIntegerField()
    block = models.PositiveSmallIntegerField(default=0)
    condition = models.CharField(max_length=40)
    stimulus = models.CharField(max_length=200)
    stimulus_data = models.JSONField(null=True, blank=True)
    response_mode = models.CharField(max_length=10, choices=ResponseMode.choices)
    scored = models.BooleanField(default=True)
    expected = models.CharField(max_length=80, null=True, blank=True)
    response = models.CharField(max_length=80, null=True, blank=True)
    correct = models.BooleanField()
    rt_ms = models.PositiveIntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=20)
    anticipation = models.BooleanField(default=False)
    level = models.SmallIntegerField(null=True, blank=True)
    input = models.CharField(max_length=10, blank=True)

    class Meta:
        verbose_name = "pokušaj"
        verbose_name_plural = "pokušaji"
        ordering = ["result", "index"]
        constraints = [models.UniqueConstraint(fields=["result", "index"], name="uniq_trial_index")]

    def __str__(self) -> str:
        return f"#{self.index} {self.condition}"


class ProgramId(models.TextChoices):
    DAILY_FOCUS = "daily-focus"
    MEMORY_CONTROL = "memory-control"
    DEEP_WORK_PREP = "deep-work-prep"
    BALANCED = "balanced"


class ProgramRun(models.Model):
    id = models.UUIDField(primary_key=True, editable=False, default=uuid.uuid4)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="program_runs")
    program_id = models.CharField(max_length=20, choices=ProgramId.choices, db_index=True)
    started_at = models.DateTimeField()
    steps = models.JSONField(default=list)
    completed = models.JSONField(default=list, help_text="Id rezultata ili sesije po koraku; null dok korak nije završen.")
    completed_at = models.DateTimeField(null=True, blank=True)
    abandoned_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "program"
        verbose_name_plural = "programi"
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["user", "-started_at"], name="program_user_time")]

    def __str__(self) -> str:
        return f"{self.program_id} {self.started_at:%Y-%m-%d}"

    @property
    def status(self) -> str:
        if self.completed_at:
            return "completed"
        if self.abandoned_at:
            return "abandoned"
        return "active"
