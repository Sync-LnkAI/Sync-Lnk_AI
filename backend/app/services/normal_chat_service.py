import uuid
from typing import Any
from supabase import Client
from backend.app.config import AI_CONFIGURATION
from backend.app.services.ai_clients import (
    get_gemini_client,
    get_openai_client,
)
from backend.app.services.ai_service import (
    calculate_ai_cost,
    generate_ai_response,
)
from backend.app.services.normal_chat_prompts import (
    EMOJI_SETTING_PROMPTS,
    RESPONSE_LENGTH_PROMPTS,
    STYLE_PRESETS,
)
from backend.app.services.user_settings_service import UserSettingsService

class NormalChatService:
    def __init__(self, supabase: Client, user_id: str) -> None:
        self.supabase = supabase
        self.user_id = str(user_id or "").strip()

        if not self.user_id:
            raise ValueError("user_idが指定されていません")
    
    def get_recent_history(self, limit: int = 10) -> str:
        response = (
            self.supabase.table("messages")
            .select("role,content,created_at")
            .eq("user_id", self.user_id)
            .eq("chat_room", "talk")
            .order("created_at", desc=True)
            .limit(max(1, min(limit, 20)))
            .execute()
        )

        messages = list(reversed(response.data or []))
        lines = []

        for message in messages:
            role = str(message.get("role", "") or "")
            content = str(message.get("content", "") or "").strip()

            if not content:
                continue

            speaker = "ユーザー" if role == "user" else "AI"
            lines.append(f"{speaker}: {content}")

        return "\n".join(lines) if lines else "なし"
    
    def get_memory_context(self) -> tuple[str, str]:
        response = (
            self.supabase.table("user_memories")
            .select("fact,source")
            .eq("user_id", self.user_id)
            .in_("source", ["manual", "summary"])
            .order("id", desc=False)
            .execute()
        )

        manual_facts = []
        summary_facts = []

        for memory in response.data or []:
            fact = str(memory.get("fact", "") or "").strip()
            source = str(memory.get("source", "") or "").strip()

            if not fact:
                continue

            if source == "summary":
                summary_facts.append(fact)
            elif source == "manual":
                manual_facts.append(fact)

        manual_context = "\n".join(manual_facts) if manual_facts else "なし"
        summary_context = "\n".join(summary_facts) if summary_facts else "なし"
        return manual_context, summary_context

