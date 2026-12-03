from datetime import datetime

from supabase import Client

from backend.app.services.plan_features import get_plan_features
from backend.app.services.point_service import PointService


class SavedChatService:
    def __init__(self, supabase: Client, user_id: str) -> None:
        self.supabase = supabase
        self.user_id = str(user_id)

    # 現在有効な契約プランを取得する
    def get_current_plan_code(self) -> str:
        try:
            response = (
                self.supabase.table("user_subscriptions")
                .select("plan_code,subscription_status,expires_at")
                .eq("user_id", self.user_id)
                .limit(1)
                .execute()
            )

            if not response.data:
                return "free"

            subscription = response.data[0]
            plan_code = str(
                subscription.get("plan_code", "free") or "free"
            ).strip().lower()

            if plan_code not in {"free", "light", "standard"}:
                return "free"

            subscription_status = str(
                subscription.get("subscription_status", "active") or "active"
            ).strip().lower()

            if subscription_status not in {"active", "trial"}:
                return "free"

            expires_at = subscription.get("expires_at")

            if expires_at:
                try:
                    expiration_datetime = datetime.fromisoformat(
                        str(expires_at).replace("Z", "+00:00")
                    )

                    if expiration_datetime <= datetime.now(
                        expiration_datetime.tzinfo
                    ):
                        return "free"
                except (TypeError, ValueError):
                    return "free"

            return plan_code

        except Exception as error:
            print(
                f"契約プラン取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return "free"
    #===================================================

    # 基本保存枠と追加保存枠を合計する
    def get_effective_saved_chat_limit(self) -> int:
        plan_features = get_plan_features(
            self.get_current_plan_code()
        )
        base_limit = int(
            plan_features.get("saved_chat_limit", 0) or 0
        )
        point_service = PointService(
            self.supabase,
            self.user_id,
        )
        additional_limit = (
            point_service.get_active_entitlement_grant_total(
                "saved_chat_plus"
            )
        )

        return max(0, base_limit + additional_limit)
    #===================================================

    # 現在の保存会話件数を取得する
    def get_saved_chat_count(self) -> int:
        try:
            response = (
                self.supabase.table("saved_chats")
                .select("id", count="exact")
                .eq("user_id", self.user_id)
                .limit(1)
                .execute()
            )

            return int(response.count or 0)

        except Exception as error:
            print(
                f"保存会話件数取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return 0
    #===================================================

    # 元の会話ターンを取得する
    def get_original_message_pair(
        self,
        original_message_id: str,
    ) -> dict | None:
        try:
            response = (
                self.supabase.table("messages")
                .select("role,content,message_id")
                .eq("user_id", self.user_id)
                .eq("message_id", original_message_id)
                .in_("role", ["user", "assistant"])
                .execute()
            )

            user_message = ""
            assistant_message = ""

            for message in response.data or []:
                role = str(message.get("role", "") or "")
                content = str(message.get("content", "") or "").strip()

                if role == "user":
                    user_message = content
                elif role == "assistant":
                    assistant_message = content

            if not user_message or not assistant_message:
                return None

            return {
                "user_message": user_message,
                "assistant_message": assistant_message,
            }

        except Exception as error:
            print(
                f"元会話取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return None
    #===================================================

    # ユーザーメッセージから保存タイトルを作成する
    def create_saved_chat_title(self, user_message: str) -> str:
        text = str(user_message or "").strip()
        return text[:20] if text else "保存した会話"
    #===================================================

    # 元の会話ターンを保存する
    def save_chat(
        self,
        original_message_id: str,
    ) -> dict:
        default_result = {
            "result_status": "error",
            "saved_chat_id": None,
            "saved_count": 0,
            "save_limit": 0,
        }

        original_message_id = str(
            original_message_id or ""
        ).strip()

        if not original_message_id:
            return {
                **default_result,
                "result_status": "invalid_message_id",
            }

        message_pair = self.get_original_message_pair(
            original_message_id
        )

        if message_pair is None:
            return {
                **default_result,
                "result_status": "message_not_found",
            }

        try:
            response = self.supabase.rpc(
                "save_own_chat",
                {
                    "p_original_message_id": original_message_id,
                    "p_title": self.create_saved_chat_title(
                        message_pair["user_message"]
                    ),
                    "p_user_message": message_pair["user_message"],
                    "p_assistant_message": (
                        message_pair["assistant_message"]
                    ),
                },
            ).execute()

            if not response.data:
                return default_result

            result = response.data[0]

            return {
                "result_status": str(
                    result.get("result_status", "error") or "error"
                ),
                "saved_chat_id": (
                    int(result["saved_chat_id"])
                    if result.get("saved_chat_id") is not None
                    else None
                ),
                "saved_count": int(
                    result.get("saved_count", 0) or 0
                ),
                "save_limit": int(
                    result.get("save_limit", 0) or 0
                ),
            }

        except Exception as error:
            print(
                f"会話保存エラー: "
                f"{type(error).__name__}: {error}"
            )
            return default_result
    #===================================================

    # 保存上限・現在数・保存可能件数を取得する
    def get_status(self) -> dict:
        save_limit = self.get_effective_saved_chat_limit()
        saved_count = self.get_saved_chat_count()

        return {
            "plan_code": self.get_current_plan_code(),
            "saved_count": saved_count,
            "save_limit": save_limit,
            "remaining_count": max(0, save_limit - saved_count),
            "is_available": save_limit > 0,
            "is_limit_reached": (
                save_limit > 0
                and saved_count >= save_limit
            ),
        }
    #===================================================

    # 保存済みの会話を新しい順で取得する
    def get_saved_chats(self) -> list[dict]:
        try:
            response = (
                self.supabase.table("saved_chats")
                .select(
                    "id,title,summary,message_id,"
                    "user_message,assistant_message,"
                    "original_message_id,created_at,updated_at"
                )
                .eq("user_id", self.user_id)
                .order("created_at", desc=True)
                .execute()
            )

            return response.data or []

        except Exception as error:
            print(
                f"保存会話取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return []
    #===================================================

    # 指定された保存会話を削除する
    def delete_saved_chat(self, chat_id: int) -> bool:
        try:
            response = (
                self.supabase.table("saved_chats")
                .delete()
                .eq("id", int(chat_id))
                .eq("user_id", self.user_id)
                .execute()
            )

            return bool(response.data)

        except Exception as error:
            print(
                f"保存会話削除エラー: "
                f"{type(error).__name__}: {error}"
            )
            return False
    #===================================================
