"""管理员账号生命周期 API 的请求/响应模型。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import MAX_PASSWORD_BYTES, validate_password_bytes

AccountRole = Literal["user", "counselor", "admin"]
AccountStatus = Literal["active", "inactive"]


class AccountCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(min_length=8, max_length=MAX_PASSWORD_BYTES)
    role: AccountRole = "user"
    nickname: str | None = Field(default=None, min_length=1, max_length=50)
    license_number: str | None = Field(default=None, max_length=50)
    specialty: str | None = Field(default=None, max_length=100)

    @field_validator("password")
    @classmethod
    def check_password_bytes(cls, value: str) -> str:
        validate_password_bytes(value)
        return value


class AccountStatusUpdateRequest(BaseModel):
    status: AccountStatus


class AccountRoleUpdateRequest(BaseModel):
    role: AccountRole


class AccountPasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=MAX_PASSWORD_BYTES)

    @field_validator("new_password")
    @classmethod
    def check_password_bytes(cls, value: str) -> str:
        validate_password_bytes(value)
        return value


class AccountItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    role: str
    status: str
    tenant_id: int
    nickname: str | None = None
    has_counselor_profile: bool = False
    must_change_password: bool = False
    last_login_at: datetime | None = None
    created_at: datetime | None = None


class AccountListResponse(BaseModel):
    items: list[AccountItem]
    total: int
    page: int
    page_size: int


class AccountMutationResponse(BaseModel):
    id: int
    username: str
    role: str
    status: str
    must_change_password: bool
