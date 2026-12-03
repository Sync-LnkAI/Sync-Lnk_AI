from fastapi import APIRouter, Depends

from backend.app.schemas.calculations import (
    SavedChatCreateRequest,
    SavedChatCreateResponse,
    SavedChatDeleteResponse,
    SavedChatListResponse,
    SavedChatStatusResponse,
)
from backend.app.services.auth_service import (
    AuthenticatedUser,
    get_authenticated_user,
)
from backend.app.services.saved_chat_service import SavedChatService


router = APIRouter(prefix="/saved-chats", tags=["saved-chats"])


# 会話保存の上限・現在数・残数を取得する
@router.get(
    "/status",
    response_model=SavedChatStatusResponse,
)
def get_saved_chat_status(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = SavedChatService(
        user.supabase,
        user.legacy_user_id,
    )
    return service.get_status()
#================================================

# 保存済みの会話を新しい順で取得する
@router.get(
    "",
    response_model=SavedChatListResponse,
)
def get_saved_chats(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = SavedChatService(
        user.supabase,
        user.legacy_user_id,
    )
    return {
        "saved_chats": service.get_saved_chats(),
    }
#================================================

# 元の会話ターンを保存する
@router.post(
    "",
    response_model=SavedChatCreateResponse,
)
def save_chat(
    request: SavedChatCreateRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = SavedChatService(
        user.supabase,
        user.legacy_user_id,
    )
    return service.save_chat(
        request.original_message_id,
    )
#================================================

# 指定された保存会話を削除する
@router.delete(
    "/{chat_id}",
    response_model=SavedChatDeleteResponse,
)
def delete_saved_chat(
    chat_id: int,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = SavedChatService(
        user.supabase,
        user.legacy_user_id,
    )
    deleted = service.delete_saved_chat(chat_id)

    return {
        "result_status": (
            "deleted"
            if deleted
            else "not_found"
        ),
    }
#================================================
