"""Optional access gate for one private observatory. One workspace per deployment."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel

from app.config import settings

REQUESTS = Counter("astrax_requests", "API responses", ["method", "status"])


class Login(BaseModel):
    key: str


def install_access(app):
    windows = defaultdict(deque)

    def cookie(expiry):
        mac = hmac.new(
            settings.workspace_key.encode(), str(expiry).encode(), hashlib.sha256
        ).hexdigest()
        return f"{expiry}.{mac}"

    def valid(request):
        value = request.cookies.get("astrax", "")
        try:
            expiry = int(value.split(".")[0])
        except ValueError:
            return False
        return expiry > time.time() and hmac.compare_digest(
            value.encode(), cookie(expiry).encode()
        )

    @app.post("/api/v1/session")
    async def login(data: Login):
        if not settings.workspace_key or not secrets.compare_digest(
            data.key.encode(), settings.workspace_key.encode()
        ):
            raise HTTPException(401, "Invalid key")
        response = JSONResponse({"ok": True})
        response.set_cookie(
            "astrax",
            cookie(int(time.time()) + 28800),
            httponly=True,
            secure=settings.secure_cookie,
            samesite="strict",
            max_age=28800,
        )
        return response

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(
            generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST}
        )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if (
                origin
                and origin not in settings.cors_origins
                and origin != str(request.base_url).rstrip("/")
            ):
                return JSONResponse({"detail": "Origin not allowed"}, 403)
            now = time.monotonic()
            if len(windows) > 4096:
                for ip in list(windows):
                    if windows[ip][-1] < now - 60:
                        del windows[ip]
            window = windows[request.client.host if request.client else "unknown"]
            while window and window[0] < now - 60:
                window.popleft()
            if len(window) >= settings.writes_per_minute:
                return JSONResponse(
                    {"detail": "Write rate exceeded"},
                    429,
                    headers={"Retry-After": "60"},
                )
            window.append(now)
        if settings.workspace_key and request.url.path not in (
            "/api/v1/health",
            "/api/v1/session",
        ):
            token = request.headers.get("authorization", "")
            if not valid(request) and not secrets.compare_digest(
                token.encode(), ("Bearer " + settings.workspace_key).encode()
            ):
                return JSONResponse({"detail": "Workspace login required"}, 401)
        response = await call_next(request)
        REQUESTS.labels(request.method, str(response.status_code)).inc()
        return response
