"""
Research consent, versioned.

- Consent is valid only for the current ConsentDocument. Publishing a new
  version invalidates older consents until each user confirms again.
- Every decision is recorded as a ConsentEvent; Profile.research_consent /
  research_consent_version only mirror the latest valid state for fast queries.
- Using NeuroFocus never depends on research participation.
"""

from django.db import transaction
from django.utils import timezone

from .models import ConsentDocument, ConsentEvent, Profile


# Never a real version: filters on it match nobody (PostgreSQL text cannot hold NUL, so no sentinel tricks).
NO_VERSION = "__no-current-consent-version__"


class ConsentError(Exception):
    pass


def current_document() -> ConsentDocument | None:
    return ConsentDocument.objects.filter(is_current=True).first()


def is_valid(profile: Profile, document: ConsentDocument | None = None) -> bool:
    document = document if document is not None else current_document()
    return bool(document and profile.research_consent and profile.research_consent_version == document.version)


@transaction.atomic
def grant(user, version: str, source: str = "app") -> ConsentEvent:
    """Explicit opt-in to one specific version, which must be the current one."""
    document = current_document()
    if document is None or document.version != version:
        raise ConsentError("Ova verzija pristanka više nije važeća. Pročitajte trenutnu verziju i potvrdite je.")
    now = timezone.now()
    event = ConsentEvent.objects.create(user=user, document=document, action=ConsentEvent.GRANTED, at=now, source=source)
    Profile.objects.filter(user=user).update(research_consent=True, research_consent_at=now, research_consent_version=document.version)
    return event


@transaction.atomic
def withdraw(user, source: str = "app") -> ConsentEvent:
    """Withdrawal is always possible and takes effect for every later export."""
    profile = Profile.objects.select_for_update().get(user=user)
    event = ConsentEvent.objects.create(
        user=user, document_id=profile.research_consent_version or None, action=ConsentEvent.WITHDRAWN, source=source
    )
    Profile.objects.filter(user=user).update(research_consent=False, research_consent_at=None, research_consent_version="")
    return event


def status(user) -> dict:
    document = current_document()
    profile = Profile.objects.get(user=user)  # fresh: a decision may have just been recorded
    valid = is_valid(profile, document)
    latest = user.consent_events.order_by("-at", "-id").first()
    # Ask again (never assume) when consent exists only for an older text, or only as a pre-versioning flag.
    needs_reconfirmation = not valid and bool(profile.research_consent or (latest and latest.action == ConsentEvent.LEGACY))
    return {
        "valid": valid,
        "version": profile.research_consent_version or None,
        "grantedAt": profile.research_consent_at.isoformat().replace("+00:00", "Z") if valid and profile.research_consent_at else None,
        "needsReconfirmation": needs_reconfirmation,
    }


def consenting_users_filter(prefix: str = "") -> dict:
    """ORM filter for users whose consent is valid for the current version (empty result if none is published)."""
    document = current_document()
    version = document.version if document else NO_VERSION
    return {f"{prefix}profile__research_consent": True, f"{prefix}profile__research_consent_version": version}


def consenting_profiles_filter() -> dict:
    document = current_document()
    return {"research_consent": True, "research_consent_version": document.version if document else NO_VERSION}
