import uuid
import threading
import time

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
    create_admin_supabase,
    get_authenticated_user,
)
from backend.app.services.normal_chat_service import NormalChatService

router = APIRouter(prefix="/normal-chat", tags=["normal-chat"])


# 通常会話の処理中に30秒間隔で生存情報を更新する
def run_normal_chat_heartbeat(
    user_id: str,
    request_id: str,
    attempt_id: str,
    stop_event: threading.Event,
) -> None:
    try:
        admin_client = create_admin_supabase()

        while not stop_event.wait(30):
            try:
                result = admin_client.rpc(
                    "heartbeat_api_request",
                    {
                        "p_user_id": user_id,
                        "p_request_id": request_id,
                        "p_attempt_id": attempt_id,
                    },
                ).execute().data

                if not result.get("updated", False):
                    break

            except Exception as error:
                print(
                    f"ハートビート更新エラー: "
                    f"{type(error).__name__}: {error}"
                )
    except Exception as error:
        print(
            f"ハートビート初期化エラー: "
            f"{type(error).__name__}: {error}"
        )
#==========================================================

# 通常会話の失敗を実行IDと照合して記録する
def record_normal_chat_failure(
    user_id: str,
    request_id: str,
    error_message: str,
    attempt_id: str,
) -> None:
    if not request_id or not attempt_id:
        return

    try:
        admin_client = create_admin_supabase()
        result = admin_client.rpc(
            "fail_api_request",
            {
                "p_user_id": user_id,
                "p_request_id": request_id,
                "p_operation_type": "normal_chat",
                "p_error_message": error_message,
                "p_attempt_id": attempt_id,
            },
        ).execute().data

        if not result.get("failed", False):
            print(f"通常会話失敗記録対象外: request_id={request_id}")

    except Exception as error:
        print(f"通常会話失敗記録エラー: {type(error).__name__}: {error}")
#==========================================================

@router.post("", response_model=NormalChatResponse)
def normal_chat(
    request: NormalChatRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    user_input = str(request.user_input or "").strip()

    # 通常会話のリクエストIDを取得する
    request_id = str(request.request_id or "").strip()
    if request_id:
        try:
            request_id = str(uuid.UUID(request_id))
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="リクエストIDの形式が正しくありません",
            )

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
    attempt_id = ""
    retry_user_saved = False
    retry_started = False
    # リクエストIDが指定された場合は重複登録を確認する
    if request_id:
        # 処理開始時にmessage_idも登録する
        operation = user.supabase.rpc(
            "begin_api_request",
            {
                "p_request_id": request_id,
                "p_operation_type": "normal_chat",
                "p_message_id": message_id,
            },
        ).execute().data
        # 今回の処理実行IDを取得する
        attempt_id = str(operation.get("attempt_id") or "").strip()

        if not operation.get("created", False):
            # 再送時は既存のmessage_idを保持する
            existing_message_id = str(operation.get("message_id") or "").strip()
            if existing_message_id:
                message_id = existing_message_id

            admin_client = create_admin_supabase()
            existing = (
                admin_client.table("api_request_operations")
                .select("status,response_data,message_id,updated_at")
                .eq("user_id", user.legacy_user_id)
                .eq("request_id", request_id)
                .eq("operation_type", "normal_chat")
                .single()
                .execute()
            ).data

            # 完了済み回答、または完了記録が未確定の保存済み回答を返す
            if existing.get("status") in {"completed", "processing"}:
                saved_response = existing.get("response_data")

                if isinstance(saved_response, dict):
                    if existing.get("status") == "processing":
                        recovery = admin_client.rpc(
                            "recover_api_request",
                            {
                                "p_user_id": user.legacy_user_id,
                                "p_request_id": request_id,
                            },
                        ).execute().data

                        if not recovery.get("recovered", False):
                            raise HTTPException(
                                status_code=409,
                                detail="保存済み回答の完了状態を確認できませんでした。",
                            )

                    return saved_response
            
            # 回答未保存のprocessingが期限切れなら、DB側で安全にfailedへ移す
            if (
                existing.get("status") == "processing"
                and existing.get("response_data") is None
            ):
                expiration = admin_client.rpc(
                    "expire_stale_api_request",
                    {
                        "p_user_id": user.legacy_user_id,
                        "p_request_id": request_id,
                        "p_attempt_id": attempt_id,
                    },
                ).execute().data

                if expiration.get("expired", False):
                    existing["status"] = "failed"

            # 失敗したリクエストの保存状態を確認する
            if existing.get("status") == "failed":
                existing_message_id = str(existing.get("message_id") or "").strip()

                if not existing_message_id:
                    raise HTTPException(
                        status_code=409,
                        detail="再試行に必要なメッセージIDがありません。",
                    )

                saved_messages = (
                    admin_client.table("messages")
                    .select("role,content,processing_type,response_mode")
                    .eq("user_id", user.legacy_user_id)
                    .eq("message_id", existing_message_id)
                    .execute()
                ).data or []

                saved_roles = {m.get("role") for m in saved_messages}

                # AI回答が保存済みなら再生成しない
                if "assistant" in saved_roles:
                    raise HTTPException(
                        status_code=409,
                        detail="AI回答は保存済みですが、完了記録が未確定です。",
                    )

                # ユーザー発言が保存済みなら内容を照合する
                saved_user_messages = [
                    m for m in saved_messages if m.get("role") == "user"
                ]

                if saved_user_messages:
                    if (
                        len(saved_user_messages) != 1
                        or saved_user_messages[0].get("content") != user_input
                    ):
                        raise HTTPException(
                            status_code=409,
                            detail="保存済みの質問と再送内容が一致しません。",
                        )

                # DB側で再試行の可否を判定し、新しい実行IDを発行する
                retry_result = user.supabase.rpc(
                    "retry_api_request",
                    {
                        "p_request_id": request_id,
                        "p_operation_type": "normal_chat",
                    },
                ).execute().data

                if not retry_result.get("retry_allowed", False):
                    raise HTTPException(
                        status_code=409,
                        detail="このリクエストは再試行できません。",
                    )

                message_id = str(retry_result["message_id"])
                attempt_id = str(retry_result["attempt_id"])

                retry_user_saved = len(saved_user_messages) == 1
                retry_started = True

            # 再試行が許可されていなければ処理を停止する
            if not retry_started:
                raise HTTPException(
                    status_code=409,
                    detail="同じリクエストを処理中、または再実行できない状態です",
                )

        # 保存済みのユーザー発言は再登録しない
        if not retry_user_saved:
            try:
                service.save_message(
                    role="user",
                    content=user_input,
                    message_id=message_id,
                    request_id=request_id,
                    attempt_id=attempt_id,
                )
            except Exception as error:
                record_normal_chat_failure(
                    user_id=user.legacy_user_id,
                    request_id=request_id,
                    attempt_id=attempt_id,
                    error_message=f"ユーザー発言保存エラー: {type(error).__name__}",
                )
                raise

    # AI回答生成中だけハートビートを実行する
    heartbeat_stop = threading.Event()
    heartbeat_thread = None

    if request_id and attempt_id:
        heartbeat_thread = threading.Thread(
            target=run_normal_chat_heartbeat,
            args=(
                user.legacy_user_id,
                request_id,
                attempt_id,
                heartbeat_stop,
            ),
            daemon=True,
        )
        heartbeat_thread.start()

    # AI回答生成中の例外を記録する
    try:
        result = service.generate_reply(
            user_input,
            excluded_message_ids=[message_id],
        )
    except Exception as error:
        record_normal_chat_failure(
            user_id=user.legacy_user_id,
            request_id=request_id,
            attempt_id=attempt_id,
            error_message=f"{type(error).__name__}: {error}",
        )
        raise
    finally:
        heartbeat_stop.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=1)

    reply = str(result.get("reply", "") or "").strip()
    response_mode = str(
        result.get("response_mode", "conversation") or "conversation"
    )
    processing_type = str(
        result.get("processing_type", "normal_chat") or "normal_chat"
    )

    if not reply:
        record_normal_chat_failure(
            user_id=user.legacy_user_id,
            request_id=request_id,
            attempt_id=attempt_id,
            error_message="AIからの回答が空でした",
        )
        raise HTTPException(
            status_code=503,
            detail="AIから回答を取得できませんでした",
        )

    service.update_message_processing_metadata(
        message_id=message_id,
        response_mode=response_mode,
        processing_type=processing_type,
    )

    # AI回答の保存失敗を記録する
    try:
        service.save_message(
            role="assistant",
            content=reply,
            message_id=message_id,
            response_mode=response_mode,
            processing_type=processing_type,
            request_id=request_id,
            attempt_id=attempt_id,
        )
    except Exception as error:
        record_normal_chat_failure(
            user_id=user.legacy_user_id,
            request_id=request_id,
            attempt_id=attempt_id,
            error_message=f"AI回答保存エラー: {type(error).__name__}",
        )
        raise

    response_data = {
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
    
    # 通常会話の成功結果を冪等性管理テーブルへ保存する
    if request_id:
        admin_client = create_admin_supabase()
        
        # 完了処理前にAPI応答を保存する
        admin_client.rpc(
            "stage_api_response",
            {
                "p_user_id": user.legacy_user_id,
                "p_request_id": request_id,
                "p_message_id": message_id,
                "p_response_data": response_data,
                "p_attempt_id": attempt_id,
            },
        ).execute()

        # 保存済み回答の完了記録を実行する
        try:
            admin_client.rpc(
                "complete_api_request",
                {
                    "p_user_id": user.legacy_user_id,
                    "p_request_id": request_id,
                    "p_operation_type": "normal_chat",
                    "p_message_id": message_id,
                    "p_response_data": response_data,
                    "p_attempt_id": attempt_id,
                },
            ).execute()
        except Exception as error:
            print(
                f"通常会話完了記録エラー: "
                f"{type(error).__name__}: {error}"
            )
            raise

    return response_data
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
        user_message=request.user_message,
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
