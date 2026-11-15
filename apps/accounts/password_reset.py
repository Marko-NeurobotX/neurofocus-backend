"""
Password reset on Django's own token generator (django.contrib.auth.tokens):

- A token is bound to the user's current password hash and last login, so it
  stops working as soon as it is used (the password changes) — single use.
- It expires after settings.PASSWORD_RESET_TIMEOUT seconds.
- Requests always get the same answer, whether or not the address has an
  account, so the endpoint cannot be used to discover accounts.
- Tokens and links are never logged; they only travel in the email.
"""

import hashlib
import logging

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

log = logging.getLogger("apps.accounts")

SUBJECT = "NeuroFocus: promjena lozinke"
BODY = """Zdravo,

primili smo zahtjev za promjenu lozinke za vaš NeuroFocus nalog.

Novu lozinku možete postaviti ovdje (link važi {minutes} minuta i može se iskoristiti samo jednom):
{link}

Ako niste vi tražili promjenu, zanemarite ovu poruku. Vaša lozinka ostaje ista.

NeuroFocus
"""


def _email_key(email: str) -> str:
    return "pwreset:" + hashlib.sha256(email.lower().encode()).hexdigest()


def request_reset(email: str) -> None:
    """Sends a reset link if, and only if, an active account with a usable password exists. Returns nothing either way."""
    email = email.strip().lower()
    key = _email_key(email)
    sent = cache.get(key, 0)
    if sent >= settings.PASSWORD_RESET_PER_EMAIL_PER_HOUR:
        log.info("Password reset request over the per-address limit")  # no address, no token
        return
    cache.set(key, sent + 1, 60 * 60)
    user = get_user_model().objects.filter(email__iexact=email, is_active=True).first()
    if user is None or not user.has_usable_password():
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = f"{settings.FRONTEND_URL}/account/reset?uid={uid}&token={token}"
    send_mail(SUBJECT, BODY.format(link=link, minutes=settings.PASSWORD_RESET_TIMEOUT // 60), None, [user.email], fail_silently=False)
    log.info("Password reset email sent")


class InvalidLink(Exception):
    pass


def confirm_reset(uid: str, token: str, new_password: str):
    """Sets the new password if the link is valid. Raises InvalidLink or Django's ValidationError (weak password)."""
    try:
        pk = force_str(urlsafe_base64_decode(uid))
        user = get_user_model().objects.get(pk=pk, is_active=True)
    except Exception as e:  # bad base64, bad UUID, unknown user: all look the same
        raise InvalidLink() from e
    if not default_token_generator.check_token(user, token):
        raise InvalidLink()
    password_validation.validate_password(new_password, user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    # Every existing session of this user is now invalid (Django checks the password hash per request).
    return user


__all__ = ["request_reset", "confirm_reset", "InvalidLink", "DjangoValidationError"]
