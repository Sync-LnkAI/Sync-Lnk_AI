import os

AI_CONFIGURATION = os.getenv("AI_CONFIGURATION", "hybrid").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY_PRO", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

def get_chat_ai_config() -> tuple[str, str]:
    if AI_CONFIGURATION == "gemini":
        return "gemini", "gemini-3.5-flash-lite"

    if AI_CONFIGURATION == "gpt":
        return "gpt", "gpt-4o-mini"

    return "gemini", "gemini-3.5-flash-lite"

def get_background_ai_config() -> tuple[str, str]:
    if AI_CONFIGURATION == "gemini":
        return "gemini", "gemini-3.1-flash-lite"

    if AI_CONFIGURATION == "gpt":
        return "gpt", "gpt-4o-mini"

    return "gpt", "gpt-4o-mini"
