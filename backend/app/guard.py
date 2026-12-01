from typing import Iterable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

DEV_HOSTS = ("127.0.0.1:8000", "localhost:8000", "127.0.0.1:5173", "localhost:5173")

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
_BAD_ADDRESS = "허용되지 않은 주소입니다."
_BAD_TYPE = "허용되지 않은 요청 형식입니다."


def local_hosts(port: int) -> tuple[str, str]:
    return (f"127.0.0.1:{port}", f"localhost:{port}")


class LocalGuardMiddleware:
    """Rejects foreign Host headers (DNS rebinding) and cross-origin or non-JSON writes."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self.hosts = frozenset(h.lower() for h in allowed_hosts)
        self.origins = frozenset(f"http://{h}" for h in self.hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host")
        if host is None or host.lower() not in self.hosts:
            await self._reject(scope, receive, send, 403, _BAD_ADDRESS)
            return
        if scope["method"] not in _SAFE_METHODS:
            origin = headers.get("origin")
            if origin is None or origin.lower() not in self.origins:
                await self._reject(scope, receive, send, 403, _BAD_ADDRESS)
                return
            media = headers.get("content-type", "").split(";")[0].strip().lower()
            if media != "application/json":
                await self._reject(scope, receive, send, 415, _BAD_TYPE)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, status: int, detail: str) -> None:
        await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)
