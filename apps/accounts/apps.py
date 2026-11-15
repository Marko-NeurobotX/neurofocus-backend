from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    label = "accounts"
    verbose_name = "Korisnici"

    def ready(self):
        from .roles import ensure_roles

        # Run once, after the last app has migrated, so every permission exists.
        post_migrate.connect(ensure_roles, dispatch_uid="neurofocus_roles")
