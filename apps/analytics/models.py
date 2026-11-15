from django.conf import settings
from django.db import models


class FocusSession(models.Model):
    """Mirrors the frontend FocusSession. Interruptions are DistractionEvents with kind=interruption."""

    STATUS = [("completed", "Završena"), ("ended-early", "Završena ranije")]
    RATING = [("hard", "Teško"), ("okay", "U redu"), ("good", "Dobro")]

    id = models.UUIDField(primary_key=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="focus_sessions")
    goal = models.CharField(max_length=200, blank=True)
    planned_minutes = models.PositiveSmallIntegerField()
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField()
    focused_seconds = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=STATUS)
    rating = models.CharField(max_length=6, choices=RATING, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "fokus sesija"
        verbose_name_plural = "fokus sesije"
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["user", "-started_at"], name="focus_user_time")]
        constraints = [models.CheckConstraint(condition=models.Q(ended_at__gte=models.F("started_at")), name="focus_time_order")]

    def __str__(self) -> str:
        return f"{self.started_at:%Y-%m-%d %H:%M} · {self.focused_seconds // 60} min"


TRIGGERS = [
    ("notification", "Obavještenje"),
    ("phone-urge", "Poriv za telefonom"),
    ("social", "Društvene mreže"),
    ("thought", "Misao"),
    ("person", "Osoba"),
    ("noise", "Buka"),
    ("boredom", "Dosada"),
    ("fatigue", "Umor"),
    ("stress", "Stres"),
    ("avoidance", "Izbjegavanje"),
]
TRIGGER_ORIGIN = {
    "notification": "external",
    "person": "external",
    "noise": "external",
}


class DistractionEvent(models.Model):
    KIND = [("interruption", "Prekid u fokusu"), ("urge", "Poriv")]
    OUTCOME = [("resisted", "Odoljeno"), ("gave-in", "Popušteno")]

    id = models.UUIDField(primary_key=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="distractions")
    at = models.DateTimeField()
    trigger = models.CharField(max_length=16, choices=TRIGGERS)
    kind = models.CharField(max_length=12, choices=KIND)
    session = models.ForeignKey(FocusSession, null=True, blank=True, on_delete=models.CASCADE, related_name="interruption_events")
    offset_seconds = models.PositiveIntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=8, choices=OUTCOME, blank=True)
    intensity = models.PositiveSmallIntegerField(null=True, blank=True)
    note = models.TextField(blank=True, help_text="Lična bilješka korisnika. Osjetljivo.")
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "ometanje"
        verbose_name_plural = "ometanja"
        ordering = ["-at"]
        indexes = [models.Index(fields=["user", "-at"], name="distraction_user_time")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(intensity__isnull=True) | models.Q(intensity__gte=1, intensity__lte=5), name="distraction_intensity_1_5"
            )
        ]

    def __str__(self) -> str:
        return f"{self.trigger} {self.at:%Y-%m-%d %H:%M}"
