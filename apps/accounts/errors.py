"""
One error shape for every API error, matching the frontend PersistError codes:

    {"error": {"code": "validation", "message": "...", "fields": {"trials[3].outcome": ["..."]}}}
"""

from rest_framework import exceptions, status
from rest_framework.views import exception_handler as drf_handler

CODES = {
    status.HTTP_400_BAD_REQUEST: "validation",
    status.HTTP_401_UNAUTHORIZED: "unauthorized",
    status.HTTP_403_FORBIDDEN: "forbidden",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_409_CONFLICT: "conflict",
    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE: "too_large",
    status.HTTP_429_TOO_MANY_REQUESTS: "throttled",
}


class Conflict(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "A record with this id already exists with different content."
    default_code = "conflict"


def exception_handler(exc, context):
    response = drf_handler(exc, context)
    if response is None:
        return None
    # CSRF failures are 403 PermissionDenied with a CSRF message.
    detail = response.data
    code = CODES.get(response.status_code, "error")
    if isinstance(exc, exceptions.PermissionDenied) and "CSRF" in str(exc.detail):
        code = "csrf"
    if isinstance(exc, exceptions.NotAuthenticated):
        code = "unauthorized"
    body: dict = {"code": code}
    if isinstance(detail, dict) and "detail" in detail and len(detail) == 1:
        body["message"] = str(detail["detail"])
    elif isinstance(detail, (dict, list)):
        body["message"] = "Neispravni podaci." if code == "validation" else str(detail)
        body["fields"] = detail
    else:
        body["message"] = str(detail)
    response.data = {"error": body}
    return response
