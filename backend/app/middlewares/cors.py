from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response

from app.api.exceptions import build_error_response


class APICORSMiddleware(CORSMiddleware):
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code < 400:
            return response

        return build_error_response(
            status_code=response.status_code,
            error_type="cors_preflight_rejected",
            message=bytes(response.body).decode(),
            headers={
                name: value
                for name, value in response.headers.items()
                if name not in {"content-length", "content-type"}
            },
        )
