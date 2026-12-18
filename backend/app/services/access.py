"""Access control: optional workspace key gate, multi-user session tokens, and write rate limiting."""

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import User, get_session

REQUESTS = Counter("astrax_requests", "API responses", ["method", "status"])


class Login(BaseModel):
    key: str


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1)
        return hmac.compare_digest(expected.hex(), digest_hex)
    except Exception:
        return False


def issue_user_token(user_id: int, role: str, ttl_seconds: int = 86400) -> str:
    expiry = int(time.time()) + ttl_seconds
    payload = f"{user_id}.{role}.{expiry}"
    sig = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_user_token(token: str) -> Optional[tuple[int, str]]:
    if not token:
        return None
    try:
        uid_s, role, exp_s, sig = token.split(".", 3)
        expiry = int(exp_s)
        if expiry <= time.time():
            return None
        payload = f"{uid_s}.{role}.{exp_s}"
        expected = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        return int(uid_s), role
    except Exception:
        return None


async def get_current_user_optional(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Optional[User]:
    token = request.cookies.get("astrax_user", "")
    if not token:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    parsed = verify_user_token(token)
    if not parsed:
        return None
    uid, _ = parsed
    user = await session.get(User, uid)
    if not user or not user.is_active:
        return None
    return user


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
        open_paths = (
            "/api/v1/health",
            "/api/v1/session",
            "/api/v1/auth/login",
            "/api/v1/auth/register",
        )
        if settings.workspace_key and request.url.path not in open_paths:
            token = request.headers.get("authorization", "")
            user_cookie = request.cookies.get("astrax_user", "")
            has_user = bool(verify_user_token(user_cookie)) or (
                token.lower().startswith("bearer ") and bool(verify_user_token(token[7:].strip()))
            )
            if not has_user and not valid(request) and not secrets.compare_digest(
                token.encode(), ("Bearer " + settings.workspace_key).encode()
            ):
                return JSONResponse({"detail": "Workspace login required"}, 401)
        elif settings.require_user_auth and request.url.path not in open_paths:
            token = request.headers.get("authorization", "")
            user_cookie = request.cookies.get("astrax_user", "")
            has_user = bool(verify_user_token(user_cookie)) or (
                token.lower().startswith("bearer ") and bool(verify_user_token(token[7:].strip()))
            )
            if not has_user:
                return JSONResponse({"detail": "Authentication required"}, 401)
        response = await call_next(request)
        REQUESTS.labels(request.method, str(response.status_code)).inc()
        return response
