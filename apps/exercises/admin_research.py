"""Shared admin behaviour for lists that offer consent-restricted research exports."""

from django.template.response import TemplateResponse

from apps.accounts.consent import current_document

from .research import consenting


class ResearchExportBannerMixin:
    """Shows, above the list, how many of the currently listed records a research export would include."""

    list_before_template = "admin/research/banner.html"
    research_user_field = "user"

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context)
        if isinstance(response, TemplateResponse) and "cl" in (response.context_data or {}):
            qs = response.context_data["cl"].queryset
            total = qs.count()
            eligible = consenting(qs, self.research_user_field).count()
            document = current_document()
            response.context_data["research_banner"] = {
                "version": document.version if document else None,
                "total": total,
                "eligible": eligible,
                "excluded": total - eligible,
            }
        return response
