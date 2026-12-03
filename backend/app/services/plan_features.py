# 会員プラン別の制限・利用可能機能を定義する
PLAN_FEATURES = {
    "free": {
        "daily_chat_limit": 8,
        "saved_chat_limit": 0,
        "plan_room": False,
        "plan_active_limit": 0,
        "plan_completed_limit": 0,
        "summary_max_chars": 250,
        "premium_personality": False,
        "response_length_edit": False,
        "ad_free_by_default": False,
        "pc_access": False,
        "memory_room_view": True,
        "memory_room_edit": False,
    },
    "light": {
        "daily_chat_limit": 20,
        "saved_chat_limit": 5,
        "plan_room": False,
        "plan_active_limit": 0,
        "plan_completed_limit": 0,
        "summary_max_chars": 500,
        "premium_personality": True,
        "response_length_edit": True,
        "ad_free_by_default": True,
        "pc_access": False,
        "memory_room_view": True,
        "memory_room_edit": True,
    },
    "standard": {
        "daily_chat_limit": 60,
        "saved_chat_limit": 10,
        "plan_room": True,
        "plan_active_limit": 5,
        "plan_completed_limit": 10,
        "summary_max_chars": 750,
        "premium_personality": True,
        "response_length_edit": True,
        "ad_free_by_default": True,
        "pc_access": True,
        "memory_room_view": True,
        "memory_room_edit": True,
    },
}

# 会員プランに対応する制限・機能設定を取得する
def get_plan_features(plan_code: str) -> dict:
    normalized_plan_code = str(
        plan_code or "free"
    ).strip().lower()

    return PLAN_FEATURES.get(
        normalized_plan_code,
        PLAN_FEATURES["free"],
    )
