from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response

from aegis_nexus.problem import problem_response
from aegis_nexus.settings import get_settings


def _harden(response: Response, correlation_id: str) -> Response:
    response.headers["X-Correlation-ID"] = correlation_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


async def request_context_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    supplied_id = request.headers.get("X-Correlation-ID", "")
    correlation_id = supplied_id if 1 <= len(supplied_id) <= 128 else str(uuid4())
    request.state.correlation_id = correlation_id

    if request.method == "POST" and request.url.path == "/api/v1/imports":
        raw_length = request.headers.get("Content-Length")
        if raw_length is None:
            return _harden(problem_response(
                status=411,
                code="import.content_length_required",
                title="Content-Length required",
                detail="Import uploads require a declared request size",
                correlation_id=correlation_id,
            ), correlation_id)
        try:
            content_length = int(raw_length)
        except ValueError:
            return _harden(problem_response(
                status=400,
                code="import.content_length_invalid",
                title="Invalid Content-Length",
                detail="Content-Length must be a non-negative integer",
                correlation_id=correlation_id,
            ), correlation_id)
        request_limit = get_settings().import_max_bytes + 1024 * 1024
        if content_length < 0 or content_length > request_limit:
            return _harden(problem_response(
                status=413,
                code="import.too_large",
                title="Import request is too large",
                detail="The maximum import batch content size is 25 MiB",
                correlation_id=correlation_id,
            ), correlation_id)

    response = await call_next(request)
    return _harden(response, correlation_id)

