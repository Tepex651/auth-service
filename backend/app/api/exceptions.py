from collections.abc import Mapping
from http import HTTPStatus

import structlog
from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.api.v1.schemas.responses.user import ResetPasswordResponse
from app.exceptions.base import DomainException
from app.exceptions.rate_limit import RateLimitExceeded

logger = structlog.get_logger(__name__)


class ErrorDetail(BaseModel):
    message: str
    field: str | None = None


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: list[ErrorDetail] | None = None


def build_error_response(
    *,
    status_code: int,
    error_type: str,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error = ErrorResponse(error=error_type, message=message, details=details)
    return JSONResponse(
        status_code=status_code,
        content=error.model_dump(exclude_none=True),
        headers=headers,
    )


def http_exception_handler(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, HTTPException):
        raise exc
    if not is_body_allowed_for_status_code(exc.status_code):
        return Response(status_code=exc.status_code, headers=exc.headers)
    try:
        http_status = HTTPStatus(exc.status_code)
    except ValueError:
        error_type, message = "http_error", "Request failed"
    else:
        error_type, message = http_status.name.lower(), http_status.phrase
    return build_error_response(
        status_code=exc.status_code,
        error_type=error_type,
        message=exc.detail if isinstance(exc.detail, str) else message,
        headers=exc.headers,
    )


def request_validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    details = []
    for error in exc.errors():
        location = error["loc"][1:]
        field = ".".join(map(str, location)) if location and error["type"] != "json_invalid" else None
        details.append(ErrorDetail(field=field, message=error["msg"]))
    return build_error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        error_type="validation_error",
        message="Check the submitted values.",
        details=details,
    )


def domain_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainException):
        raise

    logger.warning(exc.message, status_code=exc.http_status, error=exc.error_type)

    return build_error_response(message=exc.get_message(), status_code=exc.http_status, error_type=exc.error_type)


def password_reset_delivery_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse(content=ResetPasswordResponse().model_dump(mode="json"))


def rate_limit_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RateLimitExceeded):
        raise exc
    return build_error_response(
        status_code=exc.http_status,
        error_type=exc.error_type,
        message=exc.get_message(),
        headers={"Retry-After": str(exc.retry_after)},
    )
