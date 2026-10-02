from datetime import date
import re
from pydantic import BaseModel, EmailStr, Field, field_validator

from ..core.security import validate_password_strength


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    remember: bool = False


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    phone: str | None
    birthday: date | None


class ProfileUpdateRequest(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    phone: str | None = Field(default=None, max_length=30)
    birthday: date | None = None

    @field_validator("username")
    @classmethod
    def username_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Nickname cannot be blank")
        return value.strip()

    @field_validator("phone")
    @classmethod
    def phone_must_look_like_a_number(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not re.fullmatch(r"[0-9+()\-\s]{6,30}", cleaned):
            raise ValueError("Phone number may only contain digits, spaces and + - ( )")
        return cleaned

    @field_validator("birthday")
    @classmethod
    def birthday_must_be_a_past_date(cls, value: date | None) -> date | None:
        if value is None:
            return None
        if value > date.today():
            raise ValueError("Birthday cannot be in the future")
        if value.year < 1900:
            raise ValueError("Birthday is not a realistic date")
        return value


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class EmailRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str | None = Field(default=None)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(default="")
