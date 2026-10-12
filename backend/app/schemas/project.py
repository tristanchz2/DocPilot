from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, field_validator

Expert = Literal["basic", "academic", "requirement", "enterprise"]


class ProjectCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    expert: Expert = "basic"

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Project title cannot be blank")
        return value.strip()


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    expert: Expert | None = None
    is_pinned: bool | None = None
    is_archived: bool | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("Project title cannot be blank")
        return value.strip()


class ProjectResponse(BaseModel):
    id: int
    title: str
    expert: Expert
    is_pinned: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime


