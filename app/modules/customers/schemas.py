from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination import PageQuery


class ProfileOut(BaseModel):
    email: str
    full_name: str
    phone: str
    marketing_opt_in: bool


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=32, pattern=r"^[0-9+()\- ]*$")
    marketing_opt_in: bool | None = None


class AddressIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    line1: str = Field(min_length=1, max_length=200)
    line2: str = Field(default="", max_length=200)
    city: str = Field(min_length=1, max_length=100)
    region: str = Field(default="", max_length=100)
    postal_code: str = Field(default="", max_length=20)
    country: str = Field(min_length=2, max_length=2)
    phone: str = Field(default="", max_length=32, pattern=r"^[0-9+()\- ]*$")
    is_default: bool = False

    @field_validator("country")
    @classmethod
    def upper_country(cls, v: str) -> str:
        if not v.isalpha():
            raise ValueError("country must be an ISO 3166-1 alpha-2 code")
        return v.upper()


class AddressUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    line1: str | None = Field(default=None, min_length=1, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    phone: str | None = Field(default=None, max_length=32, pattern=r"^[0-9+()\- ]*$")
    is_default: bool | None = None

    @field_validator("country")
    @classmethod
    def upper_country(cls, v: str | None) -> str | None:
        if v is not None and not v.isalpha():
            raise ValueError("country must be an ISO 3166-1 alpha-2 code")
        return v.upper() if v else v


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    line1: str
    line2: str
    city: str
    region: str
    postal_code: str
    country: str
    phone: str
    is_default: bool


class CustomerQuery(PageQuery):
    q: str | None = Field(default=None, max_length=100)


class CustomerAdminOut(BaseModel):
    id: int
    email: str
    full_name: str
    is_active: bool
    email_verified: bool
    created_at: datetime
    last_login_at: datetime | None
    order_count: int = 0
