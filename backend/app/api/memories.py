from fastapi import APIRouter, Depends

from backend.app.schemas.calculations import (
    MemoryRoomResponse,
    MemoryUpdateRequest,
    MemoryUpdateResponse,
)
from backend.app.services.auth_service import (
    AuthenticatedUser,
    get_authenticated_user,
)
from backend.app.services.memory_service import MemoryService


router = APIRouter(prefix="/memories", tags=["memories"])


# 長期記憶と閲覧・編集権限を取得する
@router.get(
    "/room",
    response_model=MemoryRoomResponse,
)
def get_memory_room(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = MemoryService(
        user.supabase,
        user.legacy_user_id,
    )
    return service.get_memory_room()


# 長期記憶の要約全体を更新する
@router.patch(
    "/{memory_id}",
    response_model=MemoryUpdateResponse,
)
def update_summary_memory(
    memory_id: int,
    request: MemoryUpdateRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = MemoryService(
        user.supabase,
        user.legacy_user_id,
    )
    return service.update_summary_memory(
        memory_id,
        request.fact,
    )
