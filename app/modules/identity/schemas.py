"""Request and response schemas for identity endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    full_name: str = Field(default="", max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EmailIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    email_verified: bool
    is_staff: bool
    roles: list[str]
    created_at: datetime

    @classmethod
    def from_user(cls, user) -> UserOut:
        return cls(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            email_verified=user.email_verified,
            is_staff=user.is_staff,
            roles=sorted(r.name for r in user.roles),
            created_at=user.created_at,
        )


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "Bearer"  # noqa: S105 - token scheme name, not a secret
    expires_at: datetime
    user: UserOut


class MessageOut(BaseModel):
    message: str


class RoleOut(BaseModel):
    name: str
    description: str
    permissions: list[str]


class SetRolesIn(BaseModel):
    roles: list[str] = Field(max_length=10)
