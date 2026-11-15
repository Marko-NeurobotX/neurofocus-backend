import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email: str, password: str | None, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        Profile.objects.create(user=user)
        Preferences.objects.create(user=user)
        return user

    def create_user(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self._create(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Email login, UUID primary key (never exposes sequential ids)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("email", unique=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField("pristup administraciji", default=False)
    date_joined = models.DateTimeField(default=timezone.now, db_index=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        verbose_name = "korisnik"
        verbose_name_plural = "korisnici"
        ordering = ["-date_joined"]

    def __str__(self) -> str:
        return self.email


class Profile(models.Model):
    """Mirrors the frontend Profile (src/domain/types.ts)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile", primary_key=True)
    name = models.CharField(max_length=40, blank=True)
    goals = models.JSONField(default=list, blank=True)
    onboarded_at = models.DateTimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default="Europe/Podgorica", help_text="IANA zona za grupisanje po danima.")
    research_consent = models.BooleanField(
        "saglasnost za istraživanje", default=False, help_text="Korisnik je pristao da se njegovi anonimizovani rezultati koriste u istraživanju."
    )
    research_consent_at = models.DateTimeField(null=True, blank=True)
    staff_note = models.TextField(
        "interna bilješka", blank=True, help_text="Vidljivo samo osoblju s dozvolom 'view_sensitive_notes'. Nikad se ne vraća kroz API."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "profil"
        verbose_name_plural = "profili"
        permissions = [("view_sensitive_notes", "Može vidjeti osjetljive bilješke (profil, ometanja)")]

    def __str__(self) -> str:
        return self.name or self.user.email


class Preferences(models.Model):
    """Mirrors the frontend Preferences (src/domain/types.ts)."""

    THEMES = [("light", "light"), ("dark", "dark"), ("system", "system")]
    MOTION = [("system", "system"), ("reduce", "reduce"), ("full", "full")]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="preferences", primary_key=True)
    theme = models.CharField(max_length=8, choices=THEMES, default="light")
    motion = models.CharField(max_length=8, choices=MOTION, default="system")
    text_size = models.CharField(max_length=8, choices=[("default", "default"), ("large", "large")], default="default")
    high_contrast = models.BooleanField(default=False)
    locale = models.CharField(max_length=4, choices=[("me", "me"), ("en", "en")], default="me")
    show_demo_data = models.BooleanField(default=True)
    default_focus_minutes = models.PositiveSmallIntegerField(default=25)
    stimulus_patterns = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "podešavanja"
        verbose_name_plural = "podešavanja"
