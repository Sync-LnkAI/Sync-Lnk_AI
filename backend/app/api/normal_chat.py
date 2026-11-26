import uuid

from fastapi import APIRouter, Depends, HTTPException

from backend.app.schemas.calculations import (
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
