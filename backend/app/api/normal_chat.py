import uuid

from fastapi import APIRouter, Depends, HTTPException

from backend.app.schemas.calculations import (
    NormalChatDetailRequest,
    NormalChatDetailResponse,
    NormalChatHistoryResponse,
    NormalChatRequest,
    NormalChatResponse,
)
from backend.app.services.auth_service import (
    AuthenticatedUser,
    get_authenticated_user,
)
from backend.app.services.normal_chat_service import NormalChatService


router = APIRouter(prefix="/normal-chat", tags=["normal-chat"])

@router.post("", response_model=NormalChatResponse)
def normal_chat(
    request: NormalChatRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    user_input = str(request.user_input or "").strip()

    if not user_input:
        raise HTTPException(
            status_code=400,
            detail="メッセージを入力してください",
        )

    service = NormalChatService(
        user.supabase,
        user.legacy_user_id,
    )

    message_id = str(uuid.uuid4())
    service.save_message(
        role="user",
        content=user_input,
        message_id=message_id,
    )

    result = service.generate_reply(
        user_input,
        excluded_message_ids=[message_id],
    )

    reply = str(result.get("reply", "") or "").strip()
    response_mode = str(
        result.get("response_mode", "conversation") or "conversation"
    )
    processing_type = str(
        result.get("processing_type", "normal_chat") or "normal_chat"
    )

    if not reply:
        raise HTTPException(
            status_code=503,
            detail="AIから回答を取得できませんでした",
        )

    service.update_message_processing_metadata(
        message_id=message_id,
        response_mode=response_mode,
        processing_type=processing_type,
    )

    service.save_message(
        role="assistant",
        content=reply,
        message_id=message_id,
        response_mode=response_mode,
        processing_type=processing_type,
    )

    return {
        "status": "success",
        "reply": reply,
        "message_id": message_id,
        "in_tokens": int(result.get("in_tokens", 0) or 0),
        "out_tokens": int(result.get("out_tokens", 0) or 0),
        "cost": float(result.get("cost", 0.0) or 0.0),
        "provider": str(result.get("provider", "") or ""),
        "model_name": str(result.get("model_name", "") or ""),
        "response_mode": response_mode,
        "processing_type": processing_type,
        "need_search": bool(result.get("need_search", False)),
    }
#==========================================================

# 元の簡易回答を指定された詳細処理で再生成する
@router.post(
    "/detail",
    response_model=NormalChatDetailResponse,
)
def normal_chat_detail(
    request: NormalChatDetailRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    original_message_id = str(
        request.original_message_id or ""
    ).strip()
    detail_type = str(request.detail_type or "").strip()

    if not original_message_id:
        raise HTTPException(
            status_code=400,
            detail="元のメッセージIDを確認できませんでした",
        )

    service = NormalChatService(
        user.supabase,
        user.legacy_user_id,
    )
    result = service.process_detail_request(
        original_message_id=original_message_id,
        detail_type=detail_type,
    )

    return result
#==========================================================

# 通常会話ルームの直近メッセージを古い順で取得する
@router.get(
    "/messages",
    response_model=NormalChatHistoryResponse,
)
def get_normal_chat_messages(
    limit: int = 100,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = NormalChatService(
        user.supabase,
        user.legacy_user_id,
    )
    messages = service.get_messages(limit=limit)

    return {
        "status": "success",
        "messages": messages,
    }
#==========================================================
