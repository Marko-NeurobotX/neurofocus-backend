from unfold.contrib.filters.admin import RadioFilter

from .consent import consenting_profiles_filter, consenting_users_filter


class ValidConsentFilter(RadioFilter):
    """Valid research consent = given for the *current* consent version (not just the old flag)."""

    title = "Važeći pristanak (trenutna verzija)"
    parameter_name = "valid_consent"
    #: Path from the admin's model to the user ("" for User, "user__" for records owned by a user, None for Profile).
    user_path: str | None = "user__"

    def lookups(self, request, model_admin):
        return [("yes", "Da"), ("no", "Ne")]

    def queryset(self, request, queryset):
        if self.value() not in ("yes", "no"):
            return queryset
        f = consenting_profiles_filter() if self.user_path is None else consenting_users_filter(self.user_path)
        return queryset.filter(**f) if self.value() == "yes" else queryset.exclude(**f)


class UserValidConsentFilter(ValidConsentFilter):
    user_path = ""


class ProfileValidConsentFilter(ValidConsentFilter):
    user_path = None
