import re
from dataclasses import dataclass
from secrets import compare_digest, token_hex

from fastapi import Request, Response

from app.exceptions.auth import InvalidCSRFToken, UntrustedOrigin

CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_CSRF_TOKEN = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class BrowserSecurity:
    allowed_origins: frozenset[str]
    secure: bool

    @property
    def cookie_name(self) -> str:
        return "__Host-csrf_token" if self.secure else "csrf_token"

    def protect(self, request: Request) -> None:
        if request.method in _SAFE_METHODS:
            return
        origins = request.headers.getlist("origin")
        if len(origins) != 1 or origins[0] not in self.allowed_origins:
            raise UntrustedOrigin()

        cookie = request.cookies.get(self.cookie_name, "")
        header = request.headers.get(CSRF_HEADER, "")
        if not _CSRF_TOKEN.fullmatch(cookie) or not _CSRF_TOKEN.fullmatch(header) or not compare_digest(cookie, header):
            raise InvalidCSRFToken()

    def issue_token(self, request: Request, response: Response) -> dict[str, str]:
        origin = request.headers.get("origin")
        if origin is not None and origin not in self.allowed_origins:
            raise UntrustedOrigin()

        token = request.cookies.get(self.cookie_name, "")
        if not _CSRF_TOKEN.fullmatch(token):
            token = token_hex(32)
            response.set_cookie(self.cookie_name, token, httponly=True, secure=self.secure, samesite="lax", path="/")
        response.headers["Cache-Control"] = "no-store"
        return {"csrf_token": token}
