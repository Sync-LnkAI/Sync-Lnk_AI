from datetime import datetime
from supabase import Client
from backend.app.services.plan_features import get_plan_features

class MemoryService:
    def __init__(self, supabase: Client, user_id: str) -> None:
        self.supabase = supabase
        self.user_id = str(user_id)

    # 指定された取得元の記憶をID昇順で取得する
    def get_memories(self, source: str = "summary") -> list[dict]:
        try:
            response = (
                self.supabase.table("user_memories")
                .select("id,fact,source,category,updated_at")
                .eq("user_id", self.user_id)
                .eq("source", str(source))
                .order("id", desc=False)
                .execute()
            )

            return response.data or []

        except Exception as error:
            print(
                f"記憶データ取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return []
    #===============================================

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
                    expiration = datetime.fromisoformat(
                        str(expires_at).replace("Z", "+00:00")
                    )

                    if expiration <= datetime.now(expiration.tzinfo):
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
    #===============================================

    # 長期記憶と閲覧・編集権限を取得する
    def get_memory_room(self) -> dict:
        plan_code = self.get_current_plan_code()
        plan_features = get_plan_features(plan_code)

        return {
            "plan_code": plan_code,
            "can_view": bool(
                plan_features.get("memory_room_view", False)
            ),
            "can_edit": bool(
                plan_features.get("memory_room_edit", False)
            ),
            "memories": self.get_memories(source="summary"),
        }
    #===============================================

    # 長期記憶の要約全体を更新する
    def update_summary_memory(self, memory_id: int, fact: str) -> dict:
        plan_code = self.get_current_plan_code()
        plan_features = get_plan_features(plan_code)

        if not plan_features.get("memory_room_edit", False):
            return {
                "result_status": "feature_unavailable",
                "plan_code": plan_code,
            }

        fact = str(fact or "").strip()

        if not fact:
            return {
                "result_status": "invalid_fact",
                "plan_code": plan_code,
            }

        try:
            response = (
                self.supabase.table("user_memories")
                .update({
                    "fact": fact,
                    "updated_at": datetime.now().astimezone().isoformat(),
                })
                .eq("id", int(memory_id))
                .eq("user_id", self.user_id)
                .eq("source", "summary")
                .execute()
            )

            if not response.data:
                return {
                    "result_status": "not_found",
                    "plan_code": plan_code,
                }

            return {
                "result_status": "updated",
                "plan_code": plan_code,
            }

        except Exception as error:
            print(
                f"記憶更新エラー: "
                f"{type(error).__name__}: {error}"
            )
            return {
                "result_status": "error",
                "plan_code": plan_code,
            }
    #===============================================
