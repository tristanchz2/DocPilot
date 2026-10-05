from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_user_settings, set_preprocessor_choice
from ..dependencies import current_user
from ..schemas.preprocessing import (
    PreprocessorChoiceRequest,
    PreprocessorChoiceResponse,
    PreprocessorSettingsResponse,
)
from ..services.preprocessing import get_file_type, get_tool, preprocessor_catalog

router = APIRouter(prefix="/api/settings/preprocessors", tags=["settings"])


@router.get("", response_model=PreprocessorSettingsResponse)
def get_preprocessors(user: dict = Depends(current_user)) -> dict:
    return {"file_types": preprocessor_catalog(user["id"], get_user_settings(user["id"]))}


@router.patch("/{file_type}", response_model=PreprocessorChoiceResponse)
def choose_preprocessor(
    file_type: str,
    payload: PreprocessorChoiceRequest,
    user: dict = Depends(current_user),
) -> dict:
    target = get_file_type(file_type)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown file type")
    tool = get_tool(payload.tool)
    if tool is None or target.id not in tool.file_types:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"'{payload.tool}' can't process {target.label} files.",
        )
    set_preprocessor_choice(user["id"], target.id, tool.id)
    return {"file_type": target.id, "selected_tool": tool.id}
