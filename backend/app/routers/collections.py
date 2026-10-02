from fastapi import APIRouter, Depends, HTTPException, status

from ..database import (
    add_project_to_collection,
    create_collection,
    delete_collection,
    find_collection_by_id,
    list_collections,
    remove_project_from_collection,
    update_collection,
)
from ..dependencies import current_user
from ..schemas.collection import (
    CollectionCreateRequest,
    CollectionProjectRequest,
    CollectionResponse,
    CollectionUpdateRequest,
)

router = APIRouter(prefix="/api/collections", tags=["collections"])


@router.get("", response_model=list[CollectionResponse])
def get_collections(user: dict = Depends(current_user)) -> list[dict]:
    return list_collections(user["id"])


@router.post("", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
def post_collection(payload: CollectionCreateRequest, user: dict = Depends(current_user)) -> dict:
    return create_collection(user["id"], payload.title)


@router.patch("/{collection_id}", response_model=CollectionResponse)
def patch_collection(collection_id: int, payload: CollectionUpdateRequest, user: dict = Depends(current_user)) -> dict:
    collection = update_collection(collection_id, user["id"], payload.title)
    if not collection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    return collection


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_collection(collection_id: int, user: dict = Depends(current_user)) -> None:
    if not delete_collection(collection_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")


@router.post("/{collection_id}/projects", response_model=CollectionResponse)
def post_collection_project(
    collection_id: int, payload: CollectionProjectRequest, user: dict = Depends(current_user)
) -> dict:
    if not add_project_to_collection(collection_id, payload.project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection or project not found")
    return find_collection_by_id(collection_id, user["id"])


@router.delete("/{collection_id}/projects/{project_id}", response_model=CollectionResponse)
def delete_collection_project(
    collection_id: int, project_id: int, user: dict = Depends(current_user)
) -> dict:
    if not remove_project_from_collection(collection_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    return find_collection_by_id(collection_id, user["id"])
