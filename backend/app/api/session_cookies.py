from dataclasses import dataclass

from fastapi import Response

from app.containers.auth import AuthTokens

_ACCESS_COOKIE = "access_token"
_REFRESH_COOKIE = "refresh_token"
_COOKIE_PATH = "/"


@dataclass(frozen=True)
class SessionCookies:
    secure: bool

    def set(self, response: Response, tokens: AuthTokens) -> None:
        for name, token in ((_ACCESS_COOKIE, tokens.access_token), (_REFRESH_COOKIE, tokens.refresh_token)):
            response.set_cookie(
                key=name,
                value=token.value,
                max_age=token.expires_in,
                httponly=True,
                secure=self.secure,
                samesite="lax",
                path=_COOKIE_PATH,
            )

    def clear(self, response: Response) -> None:
        for name in (_ACCESS_COOKIE, _REFRESH_COOKIE):
            response.delete_cookie(key=name, path=_COOKIE_PATH, httponly=True, secure=self.secure, samesite="lax")
