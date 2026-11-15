from drf_spectacular.utils import OpenApiExample, OpenApiResponse, inline_serializer
from rest_framework import serializers

ErrorSerializer = inline_serializer(
    "Error",
    fields={
        "error": inline_serializer(
            "ErrorBody",
            fields={
                "code": serializers.ChoiceField(
                    choices=["validation", "unauthorized", "forbidden", "csrf", "not_found", "conflict", "throttled", "too_large", "error"]
                ),
                "message": serializers.CharField(),
                "fields": serializers.DictField(required=False, help_text="Per-field messages for code=validation."),
            },
        )
    },
)


def _err(desc, code, message, fields=None):
    body = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    return OpenApiResponse(ErrorSerializer, description=desc, examples=[OpenApiExample(code, value={"error": body})])


ERROR_RESPONSES = {
    400: _err("Neispravni podaci", "validation", "Neispravni podaci.", {"trials": ["trials[3].outcome: expected 'timeout'"]}),
    403: _err("Nije prijavljen, nema dozvolu ili nedostaje CSRF token", "unauthorized", "Authentication credentials were not provided."),
    404: _err("Ne postoji ili ne pripada korisniku", "not_found", "No ExerciseResult matches the given query."),
    409: _err("Isti id, drugačiji sadržaj", "conflict", "A record with this id already exists with different content."),
    429: _err("Previše zahtjeva", "throttled", "Request was throttled. Expected available in 42 seconds."),
}
