"""Multi-user authentication & workspace quota endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Dataset, User, get_session
from app.services.access import (
    get_current_user_optional,
    hash_password,
    issue_user_token,
    verify_password,
)

router = APIRouter()


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, pattern="^[a-zA-Z0-9_.-]+$")
    password: str = Field(..., min_length=8, max_length=128)
    email: Optional[str] = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


def _set_auth_cookie(response: Response, user: User) -> str:
    token = issue_user_token(user.id, user.role)
    response.set_cookie(
        "astrax_user",
        token,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        max_age=86400,
    )
    return token


@router.post("/register", status_code=201)
async def register(
    body: RegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    existing = await session.scalar(select(User).where(User.username == body.username))
    if existing:
        raise HTTPException(409, "Username already registered")
    if body.email:
        email_taken = await session.scalar(select(User).where(User.email == body.email))
        if email_taken:
            raise HTTPException(409, "Email already registered")

    total_users = (await session.scalar(select(func.count(User.id)))) or 0
    role = "admin" if total_users == 0 else "researcher"
    user = User(
        username=body.username,
        email=body.email,
        password_hash=hash_password(body.password),
        role=role,
        storage_quota_bytes=settings.default_user_quota_bytes,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    token = _set_auth_cookie(response, user)
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "storage_quota_bytes": user.storage_quota_bytes,
        "token": token,
    }


@router.post("/login")
async def login(
    body: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    user = await session.scalar(select(User).where(User.username == body.username))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid username or password")
    if not user.is_active:
        raise HTTPException(403, "Account disabled")
    token = _set_auth_cookie(response, user)
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "token": token,
    }


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie("astrax_user")
    return {"ok": True}


@router.get("/me")
async def me(
    user: Optional[User] = Depends(get_current_user_optional),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return {
            "authenticated": False,
            "mode": "demo_workspace",
            "storage_quota_bytes": settings.default_user_quota_bytes,
        }
    used = (
        await session.scalar(
            select(func.coalesce(func.sum(Dataset.total_size_bytes), 0)).where(
                Dataset.owner_id == user.id
            )
        )
    ) or 0
    ds_count = (
        await session.scalar(
            select(func.count(Dataset.id)).where(Dataset.owner_id == user.id)
        )
    ) or 0
    return {
        "authenticated": True,
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "dataset_count": ds_count,
        "used_bytes": int(used),
        "storage_quota_bytes": int(user.storage_quota_bytes),
    }
