from typing import Any

from httpx import URL, AsyncClient, Headers, Response


class BrowserClient(AsyncClient):
    async def request(self, method: str, url: URL | str, **kwargs: Any) -> Response:
        if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            token = self.cookies.get("__Host-csrf_token") or self.cookies.get("csrf_token")
            if token is None:
                bootstrap = await super().request("GET", "/api/v1/auth/csrf")
                bootstrap.raise_for_status()
                token = bootstrap.json()["csrf_token"]
            headers = Headers(kwargs.get("headers"))
            headers.setdefault("Origin", str(self.base_url.copy_with(path="")).rstrip("/"))
            headers.setdefault("X-CSRF-Token", token)
            kwargs["headers"] = headers
        return await super().request(method, url, **kwargs)
