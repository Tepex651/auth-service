import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.exceptions import build_error_response
from app.exceptions.base import DomainException

logger = logging.getLogger(__name__)


class ErrorHandlingMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def wrapped_send(message: Message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except DomainException as exc:
            if response_started:
                raise
            logger.warning("%s | path=%s", exc.error_type, scope.get("path", ""))
            response = build_error_response(
                status_code=exc.http_status, error_type=exc.error_type, message=exc.get_message()
            )
        except ValueError:
            if response_started:
                raise
            logger.warning("Invalid request data", exc_info=True)
            response = build_error_response(
                status_code=400, error_type="validation_error", message="Invalid request data"
            )
        except Exception:
            if response_started:
                raise
            logger.exception("Unhandled request error")
            response = build_error_response(
                status_code=500, error_type="internal_error", message="An unexpected error occurred"
            )
        else:
            return
        await response(scope, receive, send)
