"""
Research exports: only users who recorded research consent, identified by a
pseudonymous participant code (stable per user, not reversible without the
server's SECRET_KEY). No emails, names, notes or free-text goals.
"""

import hashlib
import hmac

from django.conf import settings


def participant(user_id) -> str:
    digest = hmac.new(settings.SECRET_KEY.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()
    return f"p-{digest[:12]}"


def consenting(queryset, user_field: str = "user"):
    """Restricts a queryset to rows whose user currently holds valid consent for the current consent version."""
    from apps.accounts.consent import consenting_users_filter

    return queryset.filter(**consenting_users_filter(f"{user_field}__"))
