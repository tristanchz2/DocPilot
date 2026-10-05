from pydantic import BaseModel, Field


class PreprocessorToolResponse(BaseModel):
    id: str
    label: str
    description: str
    available: bool
    status_message: str = ""


class PreprocessorFileTypeResponse(BaseModel):
    id: str
    label: str
    extensions: list[str]
    default_tool: str
    selected_tool: str
    tools: list[PreprocessorToolResponse]


class PreprocessorSettingsResponse(BaseModel):
    file_types: list[PreprocessorFileTypeResponse]


class PreprocessorChoiceRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=50)


class PreprocessorChoiceResponse(BaseModel):
    file_type: str
    selected_tool: str
