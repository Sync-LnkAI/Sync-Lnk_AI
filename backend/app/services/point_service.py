from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo


DETAIL_FEATURES = {
    "detailed_search": {
        "points": 5,
        "reason_code": "detailed_search",
        "description": "詳細検索",
    },
    "detailed_analysis": {
        "points": 5,
        "reason_code": "detailed_analysis",
        "description": "検索なし詳細Analysis",
    },
    "detailed_search_analysis": {
        "points": 10,
        "reason_code": "detailed_search_analysis",
        "description": "検索付き詳細分析",
    },
}


class PointService:
    def __init__(self, supabase: Any, user_id: str):
        self.supabase = supabase
        self.user_id = str(user_id)

    # ユーザーのポイント残高と累計情報を取得する
    def get_user_point_balance(self) -> dict[str, int]:
        default_balance = {
            "available_points": 0,
            "lifetime_earned_points": 0,
            "lifetime_used_points": 0,
            "lifetime_expired_points": 0,
        }

        try:
            response = (
                self.supabase
                .table("user_point_balances")
                .select(
                    "available_points,"
                    "lifetime_earned_points,"
                    "lifetime_used_points,"
                    "lifetime_expired_points"
                )
                .eq("user_id", self.user_id)
                .limit(1)
                .execute()
            )

            if not response.data:
                return default_balance

            balance_data = response.data[0]

            return {
                "available_points": int(balance_data.get("available_points", 0) or 0),
                "lifetime_earned_points": int(
                    balance_data.get("lifetime_earned_points", 0) or 0
                ),
                "lifetime_used_points": int(
                    balance_data.get("lifetime_used_points", 0) or 0
                ),
                "lifetime_expired_points": int(
                    balance_data.get("lifetime_expired_points", 0) or 0
                ),
            }
        except Exception as error:
            print(f"ポイント残高取得エラー: {type(error).__name__}: {error}")
            return default_balance
    #================================================

    # ユーザーのポイント履歴を新しい順に取得する
    def get_point_transactions(self, limit: int = 50) -> list[dict[str, Any]]:
        try:
            safe_limit = max(1, min(int(limit), 100))
            response = (
                self.supabase
                .table("point_transactions")
                .select(
                    "id,"
                    "transaction_type,"
                    "points,"
                    "balance_after,"
                    "reason_code,"
                    "description,"
                    "reference_id,"
                    "operation_id,"
                    "expires_at,"
                    "created_at"
                )
                .eq("user_id", self.user_id)
                .order("created_at", desc=True)
                .limit(safe_limit)
                .execute()
            )
            return response.data or []
        except Exception as error:
            print(f"ポイント履歴取得エラー: {type(error).__name__}: {error}")
            return []
    #================================================

    # ユーザーが現在利用できる購入済み権利を取得する
    def get_active_entitlements(self) -> list[dict[str, Any]]:
        try:
            response = (
                self.supabase
                .table("user_entitlements")
                .select(
                    "entitlement_code,"
                    "quantity,"
                    "starts_at,"
                    "expires_at,"
                    "status,"
                    "source_product_code,"
                    "updated_at"
                )
                .eq("user_id", self.user_id)
                .eq("status", "active")
                .gt("expires_at", datetime.now(ZoneInfo("Asia/Tokyo")).isoformat())
                .order("expires_at", desc=False)
                .execute()
            )
            return response.data or []
        except Exception as error:
            print(f"購入済み権利一覧取得エラー: {type(error).__name__}: {error}")
            return []
    #================================================

    # ユーザーが現在利用できる購入単位の追加権利を取得する
    def get_active_entitlement_grants(self) -> list[dict[str, Any]]:
        try:
            response = (
                self.supabase
                .table("user_entitlement_grants")
                .select(
                    "id,"
                    "entitlement_code,"
                    "quantity,"
                    "starts_at,"
                    "expires_at,"
                    "status,"
                    "source_product_code,"
                    "source_transaction_id,"
                    "created_at"
                )
                .eq("user_id", self.user_id)
                .eq("status", "active")
                .order("expires_at", desc=False)
                .execute()
            )

            active_grants = []
            now_jst = datetime.now(ZoneInfo("Asia/Tokyo"))

            for grant in response.data or []:
                starts_at = grant.get("starts_at")
                expires_at = grant.get("expires_at")

                if not starts_at or not expires_at:
                    continue

                try:
                    starts_datetime = datetime.fromisoformat(
                        str(starts_at).replace("Z", "+00:00")
                    ).astimezone(ZoneInfo("Asia/Tokyo"))
                    expires_datetime = datetime.fromisoformat(
                        str(expires_at).replace("Z", "+00:00")
                    ).astimezone(ZoneInfo("Asia/Tokyo"))

                    if starts_datetime <= now_jst < expires_datetime:
                        active_grants.append(grant)
                except Exception as date_error:
                    print(
                        "追加権利日時解析エラー: "
                        f"{type(date_error).__name__}: {date_error}"
                    )

            return active_grants
        except Exception as error:
            print(f"追加権利一覧取得エラー: {type(error).__name__}: {error}")
            return []
    #================================================

    # 有効な追加権利の数量合計を取得する
    def get_active_entitlement_grant_total(
        self,
        entitlement_code: str,
    ) -> int:
        try:
            response = self.supabase.rpc(
                "get_active_entitlement_grant_total",
                {
                    "p_user_id": self.user_id,
                    "p_entitlement_code": str(entitlement_code),
                },
            ).execute()

            return int(response.data or 0)
        except Exception as error:
            print(
                "追加権利数量取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return 0
    #================================================

    # 購入可能なポイント商品を表示順で取得する
    def get_point_products(
        self,
        product_category: str = "",
    ) -> list[dict[str, Any]]:
        try:
            query = (
                self.supabase
                .table("point_products")
                .select(
                    "product_code,"
                    "product_name,"
                    "product_description,"
                    "product_category,"
                    "point_cost,"
                    "entitlement_code,"
                    "duration_days,"
                    "quantity,"
                    "display_order"
                )
                .eq("is_enabled", True)
                .eq("is_visible", True)
            )

            if product_category:
                query = query.eq("product_category", product_category)

            response = query.order("display_order").execute()
            return response.data or []
        except Exception as error:
            print(f"ポイント商品取得エラー: {type(error).__name__}: {error}")
            return []
    #================================================
    
    # ポイントを消費して商品を購入する
    def purchase_point_product(
        self,
        product_code: str,
        operation_id: str,
    ) -> dict[str, Any]:
        default_result = {
            "result_status": "error",
            "current_balance": 0,
            "transaction_id": None,
            "entitlement_code": "",
            "entitlement_expires_at": None,
        }

        try:
            response = self.supabase.rpc(
                "purchase_point_product",
                {
                    "p_user_id": self.user_id,
                    "p_product_code": str(product_code),
                    "p_operation_id": str(operation_id),
                },
            ).execute()

            if not response.data:
                return default_result

            result = response.data[0]

            return {
                "result_status": str(
                    result.get("result_status", "error") or "error"
                ),
                "current_balance": int(
                    result.get("current_balance", 0) or 0
                ),
                "transaction_id": (
                    int(result["transaction_id"])
                    if result.get("transaction_id") is not None
                    else None
                ),
                "entitlement_code": str(
                    result.get("entitlement_code", "") or ""
                ),
                "entitlement_expires_at": result.get(
                    "entitlement_expires_at"
                ),
            }
        except Exception as error:
            print(f"ポイント商品購入エラー: {type(error).__name__}: {error}")
            return default_result
    #================================================

    # リワード広告の視聴可否と利用状況を確認する
    def check_reward_ad_eligibility(
        self,
        placement_code: str,
    ) -> dict[str, Any]:
        default_result = {
            "is_allowed": False,
            "result_status": "error",
            "placement_rewarded_count": 0,
            "total_rewarded_count": 0,
            "cooldown_remaining_seconds": 0,
            "placement_daily_limit": 10,
            "total_daily_limit": 20,
        }

        try:
            response = self.supabase.rpc(
                "check_reward_ad_eligibility",
                {
                    "p_user_id": self.user_id,
                    "p_placement_code": str(placement_code),
                },
            ).execute()

            if not response.data:
                return default_result

            result = response.data[0]

            return {
                "is_allowed": bool(result.get("is_allowed", False)),
                "result_status": str(
                    result.get("result_status", "error") or "error"
                ),
                "placement_rewarded_count": int(
                    result.get("placement_rewarded_count", 0) or 0
                ),
                "total_rewarded_count": int(
                    result.get("total_rewarded_count", 0) or 0
                ),
                "cooldown_remaining_seconds": int(
                    result.get("cooldown_remaining_seconds", 0) or 0
                ),
                "placement_daily_limit": int(
                    result.get("placement_daily_limit", 10) or 10
                ),
                "total_daily_limit": int(
                    result.get("total_daily_limit", 20) or 20
                ),
            }
        except Exception as error:
            print(
                "リワード広告視聴可否確認エラー: "
                f"{type(error).__name__}: {error}"
            )
            return default_result
    #================================================

    # ユーザーのポイントを冪等に消費する
    def use_points(
        self,
        points: int,
        reason_code: str,
        operation_id: str,
        description: str = "",
        reference_id: str = "",
    ) -> dict[str, Any]:
        default_result = {
            "result_status": "error",
            "current_balance": 0,
            "transaction_id": None,
        }

        try:
            response = self.supabase.rpc(
                "use_user_points",
                {
                    "p_user_id": self.user_id,
                    "p_points": int(points),
                    "p_reason_code": str(reason_code),
                    "p_operation_id": str(operation_id),
                    "p_description": str(description) if description else None,
                    "p_reference_id": str(reference_id) if reference_id else None,
                },
            ).execute()

            if not response.data:
                return default_result

            result = response.data[0]

            return {
                "result_status": str(
                    result.get("result_status", "error") or "error"
                ),
                "current_balance": int(
                    result.get("current_balance", 0) or 0
                ),
                "transaction_id": (
                    int(result["transaction_id"])
                    if result.get("transaction_id") is not None
                    else None
                ),
            }
        except Exception as error:
            print(f"ポイント消費エラー: {type(error).__name__}: {error}")
            return default_result
    #================================================

    # 詳細機能の固定設定に従ってポイントを消費する
    def use_detail_feature_points(
        self,
        detail_type: str,
        operation_id: str,
        reference_id: str,
    ) -> dict[str, Any]:
        detail_config = DETAIL_FEATURES.get(detail_type)

        if detail_config is None:
            return {
                "result_status": "invalid_detail_type",
                "current_balance": 0,
                "transaction_id": None,
            }

        return self.use_points(
            points=int(detail_config["points"]),
            reason_code=str(detail_config["reason_code"]),
            operation_id=operation_id,
            description=str(detail_config["description"]),
            reference_id=reference_id,
        )
    #================================================
