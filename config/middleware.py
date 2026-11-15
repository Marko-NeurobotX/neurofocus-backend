"""
Unexpected exceptions under /api/ become the same JSON error shape as every
other API error, so the frontend can tell "the server answered with an error"
(server-error) from "the server did not answer at all" (server-unavailable).
Details are logged, never sent to the client.
"""

import logging

from django.http import JsonResponse

log = logging.getLogger("apps")


class ApiErrorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if not request.path.startswith("/api/"):
            return None  # admin and other pages keep Django's normal error handling
        log.exception("Unhandled API error on %s %s", request.method, request.path)
        return JsonResponse(
            {"error": {"code": "server_error", "message": "Na serveru je došlo do neočekivane greške."}},
            status=500,
        )
