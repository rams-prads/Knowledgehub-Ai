from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    display_name: str | None = None
    role: str
    created_at: datetime
    last_login_at: datetime | None = None


class LoginResponse(BaseModel):
    user: UserResponse
    # For scripts (Authorization: Bearer). Browsers use the cookie.
    token: str
    expires_in_hours: int


class SessionResponse(BaseModel):
    auth_enabled: bool
    user: UserResponse | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=200)
    role: Literal["admin", "viewer"] = "viewer"
    display_name: str | None = Field(default=None, max_length=120)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)
