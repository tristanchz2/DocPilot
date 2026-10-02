from datetime import datetime
from pydantic import BaseModel, Field, field_validator


class CollectionCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Collection title cannot be blank")
        return value.strip()


class CollectionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("Collection title cannot be blank")
        return value.strip()


class CollectionProjectRequest(BaseModel):
    project_id: int


class CollectionResponse(BaseModel):
    id: int
    title: str
    project_ids: list[int]
    created_at: datetime
    updated_at: datetime
