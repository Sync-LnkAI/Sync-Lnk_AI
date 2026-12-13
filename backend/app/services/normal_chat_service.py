import json
import re
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any
from zoneinfo import ZoneInfo

from google.genai import types
from janome.tokenizer import Tokenizer
from supabase import Client

from backend.app.config import (
    get_background_ai_config,
    get_chat_ai_config,
)
from backend.app.services.ai_clients import (
    get_gemini_client,
    get_openai_client,
)
from backend.app.services.ai_service import (
    calculate_ai_cost,
    generate_ai_response,
    generate_gemini_embedding,
)
from backend.app.services.normal_chat_prompts import (
    DETAILED_ANALYSIS_PROMPT,
    DETAILED_SEARCH_ANALYSIS_DIRECT_PROMPT,
    DETAILED_SEARCH_DIRECT_PROMPT,
    EMOJI_SETTING_PROMPTS,
    LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT,
    LIGHTWEIGHT_STYLE_PRESETS,
    MODE_PROMPTS,
    PYTHON_DETAILED_RESULT_PROMPT,
    REAL_ESTATE_DETAILED_RESULT_PROMPT,
    RESPONSE_LENGTH_PROMPTS,
    SIMPLE_ANALYSIS_PROMPT,
    SIMPLE_SEARCH_ANALYSIS_DIRECT_PROMPT,
    SIMPLE_SEARCH_DIRECT_PROMPT,
    STYLE_PRESETS,
)
from backend.app.services.user_settings_service import UserSettingsService
from backend.app.services.point_service import PointService
from backend.app.calculations.display import build_detailed_calculation_context
from backend.app.services.auth_service import create_admin_supabase

tokenizer = Tokenizer()
JST = ZoneInfo("Asia/Tokyo")

# Google Search Groundingで使用するモデル
GOOGLE_MODEL_NAME = "gemini-3.1-flash-lite"
GROUNDED_RESPONSE_MODEL_NAME = "gemini-3.5-flash-lite"

MEMORY_SEARCH_STOP_WORDS = {
    "前",
    "以前",
    "話",
    "こと",
    "内容",
    "やつ",
    "もの",
    "記憶",
    "会話",
}

PAST_LOG_CANDIDATE_COUNT = 12
PAST_LOG_FINAL_COUNT = 3
PAST_LOG_DUPLICATE_THRESHOLD = 0.76
PAST_LOG_REPEAT_BONUS_PER_DAY = 0.03
PAST_LOG_REPEAT_BONUS_MAX = 0.12

RESPONSE_MODES = {
    "short_chat",
    "conversation",
    "support",
    "analysis",
    "factual",
    "default",
}

# 詳細検索で参照する現在の日本日時を生成する
def get_current_datetime_prompt() -> str:
    current_datetime = datetime.now(JST)

    return (
        "【現在の日本日時】\n"
        f"{current_datetime.strftime('%Y年%m月%d日 %H:%M:%S')}\n"
        "・「現在」「今日」「最新」「今後」などは、"
        "この日時を基準に判断してください。\n"
        "・現在適用中の情報と、将来開始予定の情報を明確に区別してください。\n"
        "・将来の変更予定を現在の条件として扱わないでください。\n"
        "・日付によって内容が変わる場合は、基準日と適用開始日を明記してください。"
    )
#================================================

# 検索なし詳細Analysis用の指示生成関数
def build_detailed_analysis_instruction(
    style_preset: str,
    original_user_message: str,
    simple_answer: str,
    calc_prompt: str = "",
    general_calculation_context: str = "",
    calculation_type: str = "",
) -> str:

    style_prompt = LIGHTWEIGHT_STYLE_PRESETS.get(
        style_preset,
        LIGHTWEIGHT_STYLE_PRESETS[
            "🧠 設定なし ➔ 【特定のキャラクターを設定しない（標準）】"
        ]
    )
    normalized_type = str(calculation_type or "").strip().lower()

    if normalized_type == "real_estate_sale":
        selected_detail_prompt = (REAL_ESTATE_DETAILED_RESULT_PROMPT)
        verification_prompt = """
        【確定結果の検証ルール】
        ・簡易回答を独立して再計算しないでください。
        ・Python確定結果を唯一の数値根拠としてください。
        ・簡易回答とPython確定結果に差がある場合は、Python確定結果を使用してください。
        ・数値、項目名、計算区分を独自に補正しないでください。
        """.strip()

    elif general_calculation_context:
        selected_detail_prompt = PYTHON_DETAILED_RESULT_PROMPT
        verification_prompt = """
        【確定結果の検証ルール】
        ・簡易回答を独立して再計算しないでください。
        ・Python確定結果を唯一の数値根拠としてください。
        ・簡易回答とPython確定結果に差がある場合は、Python確定結果を使用してください。
        """.strip()

    else:
        selected_detail_prompt = DETAILED_ANALYSIS_PROMPT
        verification_prompt = """
        【簡易回答の検証ルール】
        ・簡易回答は参考情報として扱い、正しい前提で引き継がないでください。
        ・元の質問を基準に、簡易回答の不足、矛盾、見落としを独立して再検討してください。
        ・訂正が必要な場合は、訂正箇所と正しい内容を明確にしてください。
        ・訂正が不要な場合は、無理に「訂正なし」などの項目を作らないでください。
        ・詳細版で追加された判断材料を中心に回答してください。
        """.strip()

    return f"""
        {selected_detail_prompt}
        {calc_prompt}
        {general_calculation_context}

        【今回の話し方】
        {style_prompt}
        ・現在の人格は口調や語尾へ自然に反映してください。
        ・人格を示すためだけの挨拶、決まり文句、不自然な言い回しを追加しないでください。
        ・人格表現より、内容の正確さと分かりやすさを優先してください。

        {verification_prompt}

        【元のユーザー質問】
        {original_user_message}

        【直前の簡易回答】
        {simple_answer}

        {LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT}
        """.strip()
#================================================

# 詳細検索用プロンプト生成関数
def build_detailed_search_instruction(
    style_preset: str,
    original_user_message: str,
    simple_answer: str,
    calc_prompt: str = "",
    general_calculation_context: str = "",
) -> str:
    current_datetime_prompt = get_current_datetime_prompt()

    style_prompt = LIGHTWEIGHT_STYLE_PRESETS.get(
        style_preset,
        LIGHTWEIGHT_STYLE_PRESETS[
            "🧠 設定なし ➔ 【特定のキャラクターを設定しない（標準）】"
        ]
    )

    return f"""
    {DETAILED_SEARCH_DIRECT_PROMPT}
    {calc_prompt}
    {general_calculation_context}
    {current_datetime_prompt}

    【今回の話し方】
    {style_prompt}
    ・現在の人格は口調や語尾へ自然に反映してください。人格を示すためだけの挨拶、決まり文句、不自然な言い回しを追加しないでください。
    ・人格表現より、調査内容の正確さと分かりやすさを優先してください。

    【簡易回答の再調査ルール】
    ・簡易回答は参考情報として扱い、正しい前提で引き継がないでください。
    ・元の質問を基準に、最新の公式情報や一次情報をあらためて検索してください。
    ・簡易回答の内容に誤り、古い情報、条件不足があれば、正しい内容を明確に示してください。
    ・訂正が不要な場合は、無理に「訂正なし」などの項目を作らないでください。
    ・簡易回答で省略された条件、例外、対象期間、注意点を重点的に確認してください。
    ・簡易回答と同じ内容を必要以上に繰り返さず、詳細検索で追加確認できた情報を中心に回答してください。

    【元のユーザー質問】
    {original_user_message}

    【直前の簡易回答】
    {simple_answer}

    {LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT}
    """.strip()
#================================================

# 検索付き詳細Analysis用プロンプト生成関数
def build_detailed_search_analysis_instruction(
    style_preset: str,
    original_user_message: str,
    simple_answer: str,
    calc_prompt: str = "",
    general_calculation_context: str = "",
) -> str:
    current_datetime_prompt = get_current_datetime_prompt()

    style_prompt = LIGHTWEIGHT_STYLE_PRESETS.get(
        style_preset,
        LIGHTWEIGHT_STYLE_PRESETS[
            "🧠 設定なし ➔ 【特定のキャラクターを設定しない（標準）】"
        ]
    )

    return f"""
    {DETAILED_SEARCH_ANALYSIS_DIRECT_PROMPT}
    {calc_prompt}
    {general_calculation_context}
    {current_datetime_prompt}

    【今回の話し方】
    {style_prompt}
    ・現在の人格は口調や語尾へ自然に反映してください。人格を示すためだけの挨拶、決まり文句、不自然な言い回しを追加しないでください。
    ・人格表現より、調査と分析の正確さ、分かりやすさを優先してください。

    【簡易回答の再調査・再分析ルール】
    ・簡易回答は参考情報として扱い、正しい前提で引き継がないでください。
    ・元の質問を基準に、最新の公式情報や一次情報をあらためて検索してください。
    ・簡易回答に誤り、古い情報、条件不足、分析上の見落としがあれば、正しい内容を明確に示してください。
    ・訂正が不要な場合は、無理に「訂正なし」などの項目を作らないでください。
    ・簡易回答で省略された条件、例外、対象期間、注意点を重点的に確認してください。
    ・検索で確認できた事実と、分析上の見立てを区別してください。
    ・簡易回答と同じ内容を必要以上に繰り返さず、詳細版で追加確認・追加分析できた内容を中心に回答してください。

    【分析軸の選択】
    ・質問の目的に応じて、必要な分析軸だけを選んでください。
    ・比較の場合：判断基準、メリット、デメリット、リスク、向いているケース、推奨案
    ・原因分析の場合：主な原因、背景、影響、優先度、改善策
    ・企画評価の場合：目的、期待効果、実現性、課題、必要条件、次の行動
    ・業務改善の場合：現在の問題、ボトルネック、改善案、優先順位、実行手順
    ・意思決定の場合：選択肢、判断基準、トレードオフ、条件別の結論、推奨案
    ・複数の分析タイプに該当する場合は、質問への回答に重要な項目だけを組み合わせてください。
    ・質問に不要な分析軸を機械的に追加しないでください。

    【元のユーザー質問】
    {original_user_message}

    【直前の簡易回答】
    {simple_answer}

    {LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT}
    """.strip()
#================================================


class NormalChatService:
    def __init__(self, supabase: Client, user_id: str) -> None:
        self.supabase = supabase
        self.user_id = str(user_id or "").strip()

        if not self.user_id:
            raise ValueError("user_idが指定されていません")
    #=====================================

    # Google Search Groundingを使用して検索回答を生成する
    def google_search(self, query: str, model_name: str) -> dict[str, Any]:
        client = get_gemini_client()
        grounding_tool = types.Tool(google_search=types.GoogleSearch())

        response = client.models.generate_content(
            model=model_name,
            contents=query,
            config=types.GenerateContentConfig(
                tools=[grounding_tool]
            )
        )

        search_in_tokens = 0
        search_out_tokens = 0

        if hasattr(response, "usage_metadata") and response.usage_metadata:
            search_in_tokens = int(
                response.usage_metadata.prompt_token_count or 0
            )
            search_out_tokens = int(
                response.usage_metadata.candidates_token_count or 0
            )

        return {
            "text": str(response.text or ""),
            "in_tokens": search_in_tokens,
            "out_tokens": search_out_tokens,
        }
    #=====================================

    # Google検索を使用して詳細検索の回答を生成する
    def generate_detailed_search_response(
        self,
        *,
        style_preset: str,
        original_user_message: str,
        simple_answer: str,
        calc_prompt: str = "",
        general_calculation_context: str = "",
    ) -> dict[str, Any]:
        detailed_search_prompt = build_detailed_search_instruction(
            style_preset=style_preset,
            original_user_message=original_user_message,
            simple_answer=simple_answer,
            calc_prompt=calc_prompt,
            general_calculation_context=general_calculation_context,
        )

        search_start_time = time.time()

        try:
            search_result = self.google_search(
                detailed_search_prompt,
                model_name=GROUNDED_RESPONSE_MODEL_NAME,
            )
        except Exception as error:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": time.time() - search_start_time,
                "provider": "gemini",
                "model_name": GROUNDED_RESPONSE_MODEL_NAME,
                "error_message": (
                    "詳細検索を実行できませんでした。"
                    f"{type(error).__name__}: {error}"
                ),
            }

        search_elapsed = time.time() - search_start_time
        detail_answer = str(search_result.get("text", "") or "").strip()

        if not detail_answer:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": search_elapsed,
                "provider": "gemini",
                "model_name": GROUNDED_RESPONSE_MODEL_NAME,
                "error_message": "詳細検索の回答が空でした。",
            }

        detail_in_tokens = int(search_result.get("in_tokens", 0) or 0)
        detail_out_tokens = int(search_result.get("out_tokens", 0) or 0)
        detail_api_cost = calculate_ai_cost(
            provider="gemini",
            in_tokens=detail_in_tokens,
            out_tokens=detail_out_tokens,
            is_chat=True,
        )

        return {
            "success": True,
            "answer": detail_answer,
            "in_tokens": detail_in_tokens,
            "out_tokens": detail_out_tokens,
            "api_cost": detail_api_cost,
            "processing_time": search_elapsed,
            "provider": "gemini",
            "model_name": GROUNDED_RESPONSE_MODEL_NAME,
            "error_message": "",
        }
    #=====================================

    # 検索を使用せず詳細Analysisの回答を生成する
    def generate_detailed_analysis_response(
        self,
        *,
        style_preset: str,
        original_user_message: str,
        simple_answer: str,
        calc_prompt: str = "",
        general_calculation_context: str = "",
        calculation_type: str = "",
    ) -> dict[str, Any]:
        detailed_instruction = build_detailed_analysis_instruction(
            style_preset=style_preset,
            original_user_message=original_user_message,
            simple_answer=simple_answer,
            calc_prompt=calc_prompt,
            general_calculation_context=general_calculation_context,
            calculation_type=calculation_type,
        )

        if calculation_type == "real_estate_sale":
            detail_user_prompt = (
                "Pythonで確定済みの不動産売却計算結果を変更せず、"
                "指定された必須説明項目をすべて含めて、"
                "利用者向けの詳しい回答を作成してください。"
            )
        elif general_calculation_context:
            detail_user_prompt = (
                "Pythonで確定済みの計算結果を変更せず、"
                "条件、計算方法、結果の意味を詳しく説明して"
                "ください。"
            )
        else:
            detail_user_prompt = (
                "元の質問について、簡易回答を独立して再検討し、"
                "質問の目的に合う分析軸を選んで詳しく分析して"
                "ください。"
                "結論の根拠、重要な判断材料、リスクや注意点を"
                "明確にしてください。"
            )

        provider, model_name = get_chat_ai_config()
        detail_start_time = time.time()

        try:
            detail_result = generate_ai_response(
                provider=provider,
                system_instruction=detailed_instruction,
                user_prompt=detail_user_prompt,
                model_name=model_name,
                openai_client=(
                    get_openai_client()
                    if provider == "gpt"
                    else None
                ),
                gemini_client=(
                    get_gemini_client()
                    if provider == "gemini"
                    else None
                ),
            )
        except Exception as error:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": time.time() - detail_start_time,
                "provider": provider,
                "model_name": model_name,
                "error_message": (
                    "詳細Analysisを実行できませんでした。"
                    f"{type(error).__name__}: {error}"
                ),
            }

        detail_elapsed = time.time() - detail_start_time
        detail_answer = str(detail_result.get("text", "") or "").strip()

        if not detail_answer:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": detail_elapsed,
                "provider": provider,
                "model_name": model_name,
                "error_message": "詳細Analysisの回答が空でした。",
            }

        detail_in_tokens = int(detail_result.get("in_tokens", 0) or 0)
        detail_out_tokens = int(detail_result.get("out_tokens", 0) or 0)
        detail_api_cost = calculate_ai_cost(
            provider=provider,
            in_tokens=detail_in_tokens,
            out_tokens=detail_out_tokens,
            is_chat=True,
        )

        return {
            "success": True,
            "answer": detail_answer,
            "in_tokens": detail_in_tokens,
            "out_tokens": detail_out_tokens,
            "api_cost": detail_api_cost,
            "processing_time": detail_elapsed,
            "provider": provider,
            "model_name": model_name,
            "error_message": "",
        }
    #=====================================

    # Google検索を使用して検索付き詳細Analysisの回答を生成する
    def generate_detailed_search_analysis_response(
        self,
        *,
        style_preset: str,
        original_user_message: str,
        simple_answer: str,
        calc_prompt: str = "",
        general_calculation_context: str = "",
    ) -> dict[str, Any]:
        detailed_prompt = build_detailed_search_analysis_instruction(
            style_preset=style_preset,
            original_user_message=original_user_message,
            simple_answer=simple_answer,
            calc_prompt=calc_prompt,
            general_calculation_context=general_calculation_context,
        )

        search_start_time = time.time()

        try:
            search_result = self.google_search(
                detailed_prompt,
                model_name=GROUNDED_RESPONSE_MODEL_NAME,
            )
        except Exception as error:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": time.time() - search_start_time,
                "provider": "gemini",
                "model_name": GROUNDED_RESPONSE_MODEL_NAME,
                "error_message": (
                    "検索付き詳細Analysisを実行できませんでした。"
                    f"{type(error).__name__}: {error}"
                ),
            }

        search_elapsed = time.time() - search_start_time
        detail_answer = str(search_result.get("text", "") or "").strip()

        if not detail_answer:
            return {
                "success": False,
                "answer": "",
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "processing_time": search_elapsed,
                "provider": "gemini",
                "model_name": GROUNDED_RESPONSE_MODEL_NAME,
                "error_message": "検索付き詳細Analysisの回答が空でした。",
            }

        detail_in_tokens = int(search_result.get("in_tokens", 0) or 0)
        detail_out_tokens = int(search_result.get("out_tokens", 0) or 0)
        detail_api_cost = calculate_ai_cost(
            provider="gemini",
            in_tokens=detail_in_tokens,
            out_tokens=detail_out_tokens,
            is_chat=True,
        )

        return {
            "success": True,
            "answer": detail_answer,
            "in_tokens": detail_in_tokens,
            "out_tokens": detail_out_tokens,
            "api_cost": detail_api_cost,
            "processing_time": search_elapsed,
            "provider": "gemini",
            "model_name": GROUNDED_RESPONSE_MODEL_NAME,
            "error_message": "",
        }
    #=====================================

    # 現在の日本日時を検索・回答用プロンプトとして返す
    def get_current_datetime_prompt(self) -> str:
        current_datetime = datetime.now(JST)

        return (
            "【現在の日本日時】\n"
            f"{current_datetime.strftime('%Y年%m月%d日 %H:%M:%S')}\n"
            "・「現在」「今日」「最新」「今後」などは、"
            "この日時を基準に判断してください。\n"
            "・現在適用中の情報と、将来開始予定の情報を明確に区別してください。\n"
            "・将来の変更予定を現在の条件として扱わないでください。\n"
            "・日付によって内容が変わる場合は、基準日と適用開始日を明記してください。"
        )
    #=====================================

    # Google Search Grounding用のプロンプトとモデル設定を作成する
    def build_grounded_response_config(
        self,
        processing_type: str,
        style_preset: str,
        recent_history: str,
        user_input: str,
        calc_prompt: str = "",
        general_calculation_context: str = "",
        emoji_setting_prompt: str = "",
    ) -> dict[str, Any]:
        current_datetime_prompt = self.get_current_datetime_prompt()

        search_rules_prompt = """
        【検索ルール】
        ・ユーザーが指定した確認項目や比較項目を漏れなく確認してください。
        ・製品、サービス、制度、価格、仕様などは、可能な限り公式サイトや一次情報を優先してください。
        ・金額、日付、場所、対象、単位、適用条件がある情報は、確認できた範囲で明確にしてください。
        ・複数の対象を比較する質問では、対象ごとに同じ比較項目を揃えてください。
        ・確認できなかった項目は推測で補わず、確認できないことを明記してください。
        ・現在の条件と将来予定の変更を比較する質問では、回答内に現在の基準日を明記してください。
        ・結論、補足説明、箇条書きの間には適切な空行を入れてください。
        ・箇条書きを使用する場合は、箇条書きの直前に空行を入れ、1項目につき1行で表示してください。
        ・複数の情報を1行に詰め込まず、項目ごとに改行してください。
        ・日本語の項目名と内容を区切る場合は、半角コロン「:」ではなく全角コロン「：」を使用してください。
        ・長い説明文の後ろへ結果をコロンで接続せず、説明文を句点で終えてから、結果を改行または箇条書きで示してください。
        """.strip()

        direct_processing_types = {
            "simple_search",
            "simple_search_analysis",
        }
        use_direct_response = processing_type in direct_processing_types

        if processing_type == "simple_search":
            response_prompt = SIMPLE_SEARCH_DIRECT_PROMPT
        elif processing_type == "simple_search_analysis":
            response_prompt = SIMPLE_SEARCH_ANALYSIS_DIRECT_PROMPT
        else:
            response_prompt = """
            直近の会話を踏まえて、最新ユーザー発言への回答に必要な情報を検索してください。
            """.strip()

        if use_direct_response:
            style_prompt = LIGHTWEIGHT_STYLE_PRESETS.get(
                style_preset,
                LIGHTWEIGHT_STYLE_PRESETS[
                    "🧠 設定なし ➔ 【特定のキャラクターを設定しない（標準）】"
                ],
            )

            prompt = f"""
            {response_prompt}
            {calc_prompt}
            {general_calculation_context}
            {current_datetime_prompt}

            {search_rules_prompt}

            【今回の話し方】
            {style_prompt}
            ・現在の人格は口調や語尾へ自然に反映してください。人格を示すためだけの挨拶、決まり文句、不自然な言い回しを追加しないでください。

            【絵文字の使用方針】
            {emoji_setting_prompt}

            【直近の会話】
            {recent_history}

            【最新ユーザー発言】
            {user_input}

            {LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT}
            """.strip()

            model_name = GROUNDED_RESPONSE_MODEL_NAME
        else:
            prompt = f"""
            {response_prompt}
            {calc_prompt}

            {search_rules_prompt}

            【直近の会話】
            {recent_history}

            【最新ユーザー発言】
            {user_input}

            {LIGHTWEIGHT_OUTPUT_FORMAT_PROMPT}
            """.strip()

            model_name = GOOGLE_MODEL_NAME

        return {
            "prompt": prompt,
            "model_name": model_name,
            "use_direct_response": use_direct_response,
            "response_route": (
                "grounded_direct_response"
                if use_direct_response
                else "grounded_search_context"
            ),
        }

    #=====================================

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
            plan_code = str(subscription.get("plan_code", "free") or "free").strip().lower()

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
                    if expiration_datetime <= datetime.now(expiration_datetime.tzinfo):
                        return "free"
                except (TypeError, ValueError):
                    return "free"

            return plan_code

        except Exception as error:
            print(f"契約プラン取得エラー: {type(error).__name__}: {error}")
            return "free"
    #=====================================

    # 機能別の累計入出力トークンを保存する
    def add_permanent_tokens(
        self,
        feature_type: str,
        in_tokens: int,
        out_tokens: int,
    ) -> bool:
        try:
            result = (
                self.supabase
                .table("user_token_stats")
                .select("*")
                .eq("user_id", self.user_id)
                .eq("feature_type", feature_type)
                .execute()
            )

            if result.data:
                current_row = result.data[0]

                current_in = int(
                    current_row.get("in_tokens", 0) or 0
                )
                current_out = int(
                    current_row.get("out_tokens", 0) or 0
                )

                (
                    self.supabase
                    .table("user_token_stats")
                    .update({
                        "in_tokens": current_in + int(in_tokens),
                        "out_tokens": current_out + int(out_tokens),
                    })
                    .eq("id", current_row["id"])
                    .execute()
                )
            else:
                (
                    self.supabase
                    .table("user_token_stats")
                    .insert({
                        "user_id": self.user_id,
                        "feature_type": feature_type,
                        "in_tokens": int(in_tokens),
                        "out_tokens": int(out_tokens),
                    })
                    .execute()
                )

            return True

        except Exception as error:
            print(
                "永続トークン保存エラー: "
                f"{type(error).__name__}: {error}"
            )
            return False

    #=====================================

    # 契約プランに応じた過去会話検索の開始日時を返す
    def get_past_log_created_after(self) -> str | None:
        plan_code = self.get_current_plan_code()

        if plan_code == "standard":
            return None

        search_days = 365 if plan_code == "light" else 90

        return (
            datetime.now(ZoneInfo("Asia/Tokyo"))
            - timedelta(days=search_days)
        ).isoformat()
    #=====================================

    # 通常会話ルームの直近メッセージを古い順で取得する
    def get_messages(
        self,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))

        response = (
            self.supabase
            .table("messages")
            .select(
                "id,"
                "role,"
                "content,"
                "message_id,"
                "response_mode,"
                "processing_type,"
                "requires_estimation,"
                "general_calculation_result,"
                "parent_message_id,"
                "chat_room,"
                "plan_project_id,"
                "created_at"
            )
            .eq("user_id", self.user_id)
            .eq("chat_room", "talk")
            .order("created_at", desc=True)
            .limit(safe_limit)
            .execute()
        )

        messages = response.data or []
        messages.reverse()
        return messages
    #=====================================

    # 元のユーザー質問と簡易回答を取得する
    def get_original_message_pair(
        self,
        original_message_id: str,
    ) -> dict[str, Any] | None:
        response = (
            self.supabase.table("messages")
            .select(
                "role,content,message_id,response_mode,"
                "processing_type,general_calculation_result"
            )
            .eq("user_id", self.user_id)
            .eq("message_id", original_message_id)
            .in_("role", ["user", "assistant"])
            .execute()
        )

        user_message = ""
        assistant_message = ""
        response_mode = ""
        processing_type = ""
        general_calculation_result = None

        for message in response.data or []:
            role = str(message.get("role", "") or "")
            content = str(message.get("content", "") or "").strip()

            if role == "user":
                user_message = content
            elif role == "assistant":
                assistant_message = content
                response_mode = str(
                    message.get("response_mode", "") or ""
                )
                processing_type = str(
                    message.get("processing_type", "") or ""
                )
                calculation_result = message.get(
                    "general_calculation_result"
                )

                if isinstance(calculation_result, dict):
                    general_calculation_result = calculation_result

        if not user_message or not assistant_message:
            return None

        return {
            "original_user_message": user_message,
            "simple_answer": assistant_message,
            "response_mode": response_mode,
            "processing_type": processing_type,
            "general_calculation_result": general_calculation_result,
        }
    #=====================================

    # 同じ詳細回答がすでに保存されているか確認する
    def get_existing_detail_response(
        self,
        detail_message_id: str,
    ) -> dict[str, Any] | None:
        response = (
            self.supabase
            .table("messages")
            .select(
                "id,"
                "content,"
                "message_id,"
                "response_mode,"
                "processing_type"
            )
            .eq("user_id", self.user_id)
            .eq("message_id", detail_message_id)
            .eq("role", "assistant")
            .limit(1)
            .execute()
        )

        if not response.data:
            return None

        return dict(response.data[0])
    #=====================================

    # 元の簡易回答を詳細化し、保存後に固定ポイントを消費する
    def process_detail_request(
        self,
        *,
        original_message_id: str,
        detail_type: str,
        user_message: str = "",
    ) -> dict[str, Any]:
        detail_settings = {
            "detailed_search": {
                "simple_type": "simple_search",
                "response_mode": "factual",
                "user_message": (
                    "この質問について、公式情報や適用条件、"
                    "例外、注意点を含めて詳しく調べて。"
                ),
                "feature_type": "search_execution",
            },
            "detailed_analysis": {
                "simple_type": "simple_analysis",
                "response_mode": "analysis",
                "user_message": (
                    "この質問について、重要な判断材料、"
                    "リスク、結論の根拠を含めて詳しく分析して。"
                ),
                "feature_type": "chat",
            },
            "detailed_search_analysis": {
                "simple_type": "simple_search_analysis",
                "response_mode": "analysis",
                "user_message": (
                    "この質問について、最新情報を確認し、"
                    "重要な判断材料やリスク、結論の根拠を含めて"
                    "詳しく分析して。"
                ),
                "feature_type": "search_execution",
            },
        }

        start_time = time.perf_counter()
        detail_config = detail_settings.get(detail_type)

        if detail_config is None:
            return {
                "status": "invalid_detail_type",
                "detail_type": detail_type,
                "answer": "",
                "point_status": "not_processed",
            }

        message_pair = self.get_original_message_pair(
            original_message_id,
        )

        if message_pair is None:
            return {
                "status": "original_message_not_found",
                "detail_type": detail_type,
                "answer": "",
                "point_status": "not_processed",
            }

        original_processing_type = str(
            message_pair.get("processing_type", "") or ""
        )

        allowed_processing_types = {
            str(detail_config["simple_type"]),
        }

        if detail_type == "detailed_analysis":
            allowed_processing_types.add("real_estate_calculation")

        if original_processing_type not in allowed_processing_types:
            return {
                "status": "processing_type_mismatch",
                "detail_type": detail_type,
                "answer": "",
                "point_status": "not_processed",
            }

        detail_message_id = (
            f"detail_{original_message_id}_{detail_type}"
        )
        detail_operation_id = (
            f"detail_points:{self.user_id}:"
            f"{original_message_id}:{detail_type}"
        )

        existing_detail = self.get_existing_detail_response(
            detail_message_id,
        )

        if existing_detail is not None:
            return {
                "status": "already_exists",
                "detail_type": detail_type,
                "answer": str(
                    existing_detail.get("content", "") or ""
                ),
                "message_id": detail_message_id,
                "point_status": "already_processed",
            }

        settings = UserSettingsService(
            self.supabase,
            self.user_id,
        ).get_settings()
        style_preset = str(
            settings.get("style_preset", "") or ""
        )
        original_user_message = message_pair["original_user_message"]
        simple_answer = message_pair["simple_answer"]
        general_calculation_result = message_pair.get(
            "general_calculation_result"
        )
        general_calculation_context = ""
        calculation_type = ""

        if isinstance(general_calculation_result, dict):
            general_calculation_context, calculation_type = (
                build_detailed_calculation_context(
                    general_calculation_result,
                    user_input=original_user_message,
                )
            )
        
        detail_user_message = str(detail_config["user_message"])
        if calculation_type == "real_estate_sale":
            detail_user_message = "この不動産売却計算を詳しく分析して。"
        elif general_calculation_context:
            detail_user_message = "この計算の条件、計算方法、結果の意味を詳しく説明して。"
        if user_message.strip():
            detail_user_message = user_message.strip()
        
        if detail_type == "detailed_search":
            detail_result = self.generate_detailed_search_response(
                style_preset=style_preset,
                original_user_message=original_user_message,
                simple_answer=simple_answer,
            )
        elif detail_type == "detailed_analysis":
            detail_result = self.generate_detailed_analysis_response(
                style_preset=style_preset,
                original_user_message=original_user_message,
                simple_answer=simple_answer,
                general_calculation_context=general_calculation_context,
                calculation_type=calculation_type,
            )
        else:
            detail_result = (
                self.generate_detailed_search_analysis_response(
                    style_preset=style_preset,
                    original_user_message=original_user_message,
                    simple_answer=simple_answer,
                )
            )

        if not detail_result.get("success", False):
            return {
                "status": "generation_error",
                "detail_type": detail_type,
                "answer": "",
                "point_status": "not_processed",
                "error_message": str(
                    detail_result.get(
                        "error_message",
                        "詳細回答を作成できませんでした。",
                    ) or "詳細回答を作成できませんでした。"
                ),
            }

        detail_answer = str(
            detail_result.get("answer", "") or ""
        ).strip()

        if not detail_answer:
            return {
                "status": "generation_error",
                "detail_type": detail_type,
                "answer": "",
                "point_status": "not_processed",
                "error_message": "詳細回答が空でした。",
            }

        self.save_message(
            role="user",
            content=detail_user_message,
            message_id=detail_message_id,
            response_mode=str(detail_config["response_mode"]),
            processing_type=detail_type,
            parent_message_id=original_message_id,
        )
        self.save_message(
            role="assistant",
            content=detail_answer,
            message_id=detail_message_id,
            response_mode=str(detail_config["response_mode"]),
            processing_type=detail_type,
            parent_message_id=original_message_id,
        )

        point_service = PointService(
            self.supabase,
            self.user_id,
        )
        point_result = point_service.use_detail_feature_points(
            detail_type=detail_type,
            operation_id=detail_operation_id,
            reference_id=detail_message_id,
        )
        point_status = str(
            point_result.get("result_status", "error") or "error"
        )
        point_consumed = point_status in {
            "used",
            "already_processed",
        }

        detail_in_tokens = int(
            detail_result.get("in_tokens", 0) or 0
        )
        detail_out_tokens = int(
            detail_result.get("out_tokens", 0) or 0
        )

        self.add_permanent_tokens(
            str(detail_config["feature_type"]),
            detail_in_tokens,
            detail_out_tokens,
        )

        if detail_type in {
            "detailed_search",
            "detailed_search_analysis",
        }:
            try:
                self.supabase.table("search_logs").insert({
                    "user_id": self.user_id,
                    "search_query": original_user_message,
                }).execute()
            except Exception as error:
                print(
                    "詳細検索ログ保存エラー: "
                    f"{type(error).__name__}: {error}"
                )

        # 詳細回答の処理結果を既存の監査ログへ保存する
        self.save_detail_success_audit_log(
            processing_time=time.perf_counter() - start_time,
            in_tokens=detail_in_tokens,
            out_tokens=detail_out_tokens,
            api_cost=float(detail_result.get("api_cost", 0.0) or 0.0),
            provider=str(detail_result.get("provider", "") or ""),
            model_name=str(detail_result.get("model_name", "") or ""),
            detail_type=detail_type,
            point_cost={
                "detailed_search": 5,
                "detailed_analysis": 5,
                "detailed_search_analysis": 10,
            }.get(detail_type, 0),
            point_status=point_status,
            audit_message_id=detail_message_id,
            original_message_id=original_message_id,
        )

        return {
            "status": (
                "success"
                if point_consumed
                else "point_processing_error"
            ),
            "detail_type": detail_type,
            "answer": detail_answer,
            "message_id": detail_message_id,
            "point_status": point_status,
            "current_balance": int(
                point_result.get("current_balance", 0) or 0
            ),
            "transaction_id": point_result.get("transaction_id"),
            "in_tokens": detail_in_tokens,
            "out_tokens": detail_out_tokens,
            "cost": float(
                detail_result.get("api_cost", 0.0) or 0.0
            ),
            "provider": str(
                detail_result.get("provider", "") or ""
            ),
            "model_name": str(
                detail_result.get("model_name", "") or ""
            ),
        }
    #=====================================

    # 会話メッセージを保存し、実行IDがある場合はDB側で正当性を検証する
    def save_message(
        self,
        *,
        role: str,
        content: str,
        message_id: str,
        response_mode: str = "conversation",
        processing_type: str = "normal_chat",
        parent_message_id: str | None = None,
        requires_estimation: bool = False,
        general_calculation_result: dict[str, Any] | None = None,
        request_id: str | None = None,
        attempt_id: str | None = None,
    ) -> None:
        message_data = {
            "user_id": self.user_id,
            "role": role,
            "content": content,
            "message_id": message_id,
            "request_id": request_id or None,
            "response_mode": response_mode,
            "processing_type": processing_type,
            "chat_room": "talk",
            "parent_message_id": parent_message_id,
            "requires_estimation": requires_estimation,
            "general_calculation_result": general_calculation_result,
        }

        # 通常会話の実行IDがある場合は専用RPCで保存する
        if request_id and attempt_id:
            admin_client = create_admin_supabase()
            result = admin_client.rpc(
                "save_normal_chat_message",
                {
                    "p_user_id": self.user_id,
                    "p_request_id": request_id,
                    "p_attempt_id": attempt_id,
                    "p_message_data": message_data,
                },
            ).execute().data

            if not isinstance(result, dict) or not result.get("saved", False):
                raise RuntimeError("通常会話の保存を確認できませんでした")

            return

        # 既存の保存処理は維持する
        self.supabase.table("messages").insert(message_data).execute()
    #=====================================

    # 回答生成後に同一会話ターンのモード・処理種別を更新する
    def update_message_processing_metadata(
        self,
        *,
        message_id: str,
        response_mode: str,
        processing_type: str,
    ) -> None:
        (
            self.supabase.table("messages")
            .update({
                "response_mode": response_mode,
                "processing_type": processing_type,
            })
            .eq("user_id", self.user_id)
            .eq("message_id", message_id)
            .execute()
        )
    #=====================================

    # 過去検索用のキーワード抜き出し関数
    def build_memory_search_query(self, user_input: str) -> str:
        text = str(user_input or "").strip()
        keywords = []

        for token in tokenizer.tokenize(text):
            part_of_speech = token.part_of_speech.split(",")[0]
            surface = token.surface.strip()

            if part_of_speech != "名詞":
                continue

            if len(surface) <= 1:
                continue

            if surface in MEMORY_SEARCH_STOP_WORDS:
                continue

            keywords.append(surface)

        return " ".join(dict.fromkeys(keywords))
    #=====================================

    # 検索キーワードから要約記憶に含まれるものだけを抽出する
    @staticmethod
    def filter_keywords_by_memory(
        keywords: list[str],
        summary_memory_context: str,
    ) -> list[str]:
        memory_text = str(summary_memory_context or "")
        matched_keywords = [
            keyword for keyword in keywords
            if keyword and keyword in memory_text
        ]
        return list(dict.fromkeys(matched_keywords))
    #=====================================

    # キーワードを含む要約記憶の文節を抽出する
    @staticmethod
    def extract_related_memory_lines(
        keywords: list[str],
        summary_memory_context: str,
    ) -> list[str]:
        lines = [
            line.strip()
            for line in str(summary_memory_context or "").split("\n")
            if line.strip()
        ]
        matched_lines = []

        for line in lines:
            parts = [part.strip() for part in line.split("、") if part.strip()]

            for part in parts:
                if any(keyword in part for keyword in keywords):
                    matched_lines.append(part)

        return list(dict.fromkeys(matched_lines))
    #=====================================

    # 元キーワードと関連する要約記憶から過去会話検索用の検索語を作る
    @staticmethod
    def build_past_log_search_queries(
        original_keywords: str,
        related_memory_lines: list[str],
        max_queries: int = 3,
    ) -> list[str]:
        queries = []
        original_text = str(original_keywords or "").strip()

        if original_text:
            queries.append(original_text)

        for memory_line in related_memory_lines or []:
            query_text = str(memory_line or "").strip()

            if query_text:
                queries.append(query_text)

        return list(dict.fromkeys(queries))[:max_queries]
    #=====================================

    # 複数の検索語で過去会話検索を最大3並列で実行する
    def search_past_logs_parallel(
        self,
        search_queries: list[str],
        excluded_message_ids: list[str] | None = None,
        created_after: str | None = None,
    ) -> list[dict[str, Any]]:
        queries = list(dict.fromkeys(
            str(query or "").strip()
            for query in search_queries or []
            if str(query or "").strip()
        ))

        if not queries:
            return []

        if len(queries) == 1:
            return [{
                "query": queries[0],
                "results": self.search_past_log_candidates(
                    queries[0],
                    excluded_message_ids=excluded_message_ids,
                    created_after=created_after,
                ),
            }]

        search_results_by_query: dict[str, list] = {}
        worker_count = min(3, len(queries))

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            future_to_query = {
                executor.submit(
                    self.search_past_log_candidates,
                    query,
                    excluded_message_ids,
                    created_after,
                ): query
                for query in queries
            }

            for future in as_completed(future_to_query):
                query = future_to_query[future]

                try:
                    search_results_by_query[query] = future.result()
                except Exception as error:
                    print(
                        "過去会話並列検索エラー: "
                        f"query={query} | {type(error).__name__}: {error}"
                    )
                    search_results_by_query[query] = []

        return [
            {
                "query": query,
                "results": search_results_by_query.get(query, []),
            }
            for query in queries
        ]
    #=====================================

    # 複数検索結果を会話単位で統合し、各検索語から均等に採用する
    @staticmethod
    def merge_parallel_past_log_results(
        parallel_results: list[dict[str, Any]],
        final_conversation_count: int = 3,
    ) -> list[dict[str, Any]]:
        query_conversations = []

        for search_item in parallel_results or []:
            raw_results = search_item.get("results", []) or []
            conversations = []
            conversation_by_key = {}

            for item in raw_results:
                message_id = str(
                    item.get("message_id", "") or ""
                ).strip()

                if message_id:
                    conversation_key = message_id
                else:
                    conversation_key = (
                        f"{item.get('role', '')}:"
                        f"{item.get('content', '')}"
                    )

                if conversation_key not in conversation_by_key:
                    conversation_by_key[conversation_key] = []
                    conversations.append(
                        conversation_by_key[conversation_key]
                    )

                conversation_by_key[conversation_key].append(item)

            query_conversations.append(conversations)

        merged_results = []
        used_conversation_keys = set()
        selected_conversation_count = 0
        result_index = 0

        while selected_conversation_count < final_conversation_count:
            found_new_conversation = False

            for conversations in query_conversations:
                if result_index >= len(conversations):
                    continue

                conversation = conversations[result_index]

                if not conversation:
                    continue

                first_item = conversation[0]
                message_id = str(
                    first_item.get("message_id", "") or ""
                ).strip()

                if message_id:
                    conversation_key = message_id
                else:
                    conversation_key = (
                        f"{first_item.get('role', '')}:"
                        f"{first_item.get('content', '')}"
                    )

                if conversation_key in used_conversation_keys:
                    continue

                used_conversation_keys.add(conversation_key)
                merged_results.extend(conversation)
                selected_conversation_count += 1
                found_new_conversation = True

                if (
                    selected_conversation_count
                    >= final_conversation_count
                ):
                    break

            if not found_new_conversation:
                break

            result_index += 1

        return merged_results
    #=====================================

    # 複数検索結果をまとめて再質問除外し、検索語ごとの結果へ戻す
    def filter_parallel_past_recall_questions_with_ai(
        self,
        parallel_results: list[dict[str, Any]],
        audit_message_id: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        all_results = [
            item
            for query_group in parallel_results or []
            for item in query_group.get("results", []) or []
            if isinstance(item, dict)
        ]
        filtered_results, metrics = self.filter_past_recall_questions_with_ai(
            all_results,
            audit_message_id=audit_message_id,
        )
        remaining_keys = {
            (
                str(item.get("message_id", "") or "").strip()
                or f"legacy_{item.get('id', '')}"
            )
            for item in filtered_results
        }
        filtered_parallel_results = []

        for query_group in parallel_results or []:
            group_results = []

            for item in query_group.get("results", []) or []:
                if not isinstance(item, dict):
                    continue

                item_key = (
                    str(item.get("message_id", "") or "").strip()
                    or f"legacy_{item.get('id', '')}"
                )

                if item_key in remaining_keys:
                    group_results.append(item)

            filtered_parallel_results.append({
                "query": query_group.get("query", ""),
                "results": group_results,
            })

        return filtered_parallel_results, metrics
    #=====================================

    # 出来事検索を優先し、不足分を全文検索と対象語検索から補充する
    def build_past_conversation_question_results(
        self,
        parallel_results: list[dict[str, Any]],
        max_items: int = PAST_LOG_FINAL_COUNT,
    ) -> list[dict[str, Any]]:
        selected_results = []
        used_keys = set()

        for query_group in parallel_results or []:
            for item in query_group.get("results", []) or []:
                role = str(item.get("role", "") or "").strip()
                content = str(item.get("content", "") or "").strip()

                if role != "user" or not content:
                    continue

                if self.is_past_recall_question(content):
                    continue

                item_id = str(item.get("id", "") or "").strip()
                unique_key = item_id or self.normalize_past_log_text(content)

                if not unique_key or unique_key in used_keys:
                    continue

                used_keys.add(unique_key)
                selected_results.append(item)

                if len(selected_results) >= max_items:
                    return selected_results

        return selected_results
    #=====================================

    # 以前の会話内容や過去の出来事を参照する発言か判定する
    @staticmethod
    def has_past_conversation_reference(user_input: str) -> bool:
        text = re.sub(r"\s+", " ", str(user_input or "")).strip().lower()

        if not text:
            return False

        patterns = (
            r"(前に|以前に|この前|前回|昔|前の会話|過去の会話).*(話|言|聞|相談|覚え|記憶)",
            r"(覚えてる|覚えている|覚えてます|記憶にある|思い出せる)",
            r"(話した|言った|聞いた|相談した).*(っけ|？|\?)$",
            r"^(何|なん|どれ|どこ|いつ|誰).*(だった|だっけ|話した|言った|聞いた).*(？|\?)?$",
            r"^(前に|以前に|この前|前回).*(何|なん|どれ|どう).*(？|\?)?$",
            r"^(この話|その話|あの話|前の話|以前の話|前回の話).*(覚え|教えて|出して)",
        )
        return any(re.search(pattern, text) for pattern in patterns)
    #=====================================

    # 過去会話の質問から対象と主要な行動を抽出して検索語を作る
    @staticmethod
    def build_past_event_search_query(user_input: str) -> str:
        nouns = []
        verbs = []
        excluded_verbs = {
            "話す",
            "言う",
            "聞く",
            "相談する",
            "覚える",
            "思い出す",
        }

        for token in tokenizer.tokenize(
            unicodedata.normalize("NFKC", str(user_input or ""))
        ):
            part_of_speech = token.part_of_speech.split(",")[0]
            surface = token.surface.strip()
            base_form = str(token.base_form or surface).strip()

            if part_of_speech == "名詞":
                if len(surface) <= 1 or surface in MEMORY_SEARCH_STOP_WORDS:
                    continue
                nouns.append(surface)
            elif part_of_speech == "動詞":
                if base_form == "*" or base_form in excluded_verbs:
                    continue
                verbs.append(base_form)

        return " ".join(dict.fromkeys(nouns + verbs))
    #=====================================

    # 対象名詞を含む候補を残し、主要動詞の一致数で出来事候補を再順位付けする
    @staticmethod
    def filter_past_event_candidates(
        event_search_query: str,
        candidates: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        required_nouns = []
        event_verbs = []

        for token in tokenizer.tokenize(event_search_query):
            part_of_speech = token.part_of_speech.split(",")[0]
            surface = token.surface.strip()
            base_form = str(token.base_form or surface).strip()

            if (
                part_of_speech == "名詞"
                and len(surface) > 1
                and surface not in MEMORY_SEARCH_STOP_WORDS
            ):
                required_nouns.append(surface)
            elif part_of_speech == "動詞" and base_form != "*":
                event_verbs.append(base_form)

        required_nouns = list(dict.fromkeys(required_nouns))
        event_verbs = list(dict.fromkeys(event_verbs))
        filtered_candidates = []

        for item in candidates:
            content = str(item.get("content", "") or "")

            if required_nouns and not all(
                noun in content for noun in required_nouns
            ):
                continue

            candidate_verbs = {
                str(token.base_form or token.surface).strip()
                for token in tokenizer.tokenize(content)
                if token.part_of_speech.split(",")[0] == "動詞"
            }
            matched_event_verbs = [
                verb for verb in event_verbs
                if verb in candidate_verbs
            ]
            event_verb_bonus = min(
                len(matched_event_verbs) * 0.05,
                0.10,
            )

            item["matched_event_verbs"] = matched_event_verbs
            item["event_verb_bonus"] = event_verb_bonus
            item["final_score"] = (
                float(item.get("final_score", 0.0) or 0.0)
                + event_verb_bonus
            )
            filtered_candidates.append(item)

        filtered_candidates.sort(
            key=lambda item: item.get("final_score", 0.0),
            reverse=True,
        )
        return filtered_candidates
    #=====================================

    # 新しい事実を含まない可能性がある短い過去会話の再質問を一次判定する
    @staticmethod
    def is_past_recall_question(content: str) -> bool:
        text = re.sub(r"\s+", " ", str(content or "")).strip().lower()

        if not text or len(text) > 60:
            return False

        past_reference_pattern = (
            r"(前に|以前に|この前|前回|前の|以前の|過去に|"
            r"話した|話してた|話していた|話ってしてた|"
            r"言った|言ってた|言っていた|聞いた|聞いてた|聞いていた|"
            r"覚えてる|覚えている|覚えてます|記憶にある|思い出せる)"
        )
        recall_question_pattern = (
            r"(何|なん|何の|なんの|何を|なんて|どれ|どこ|いつ|誰|だれ|どう|"
            r"どんな|どの|他に|ほかに|だったっけ|だっけ|したっけ|"
            r"してたっけ|していたっけ|覚えてる|覚えている|覚えてます|"
            r"記憶にある|思い出せる)"
        )
        conversation_target_pattern = r"(話|内容|こと|会話|発言|質問|回答)"

        if (
            re.search(past_reference_pattern, text)
            and re.search(recall_question_pattern, text)
            and re.search(conversation_target_pattern, text)
        ):
            return True

        if re.search(
            r"(何|なん|どんな|どの|他に|ほかに).*(話|内容|こと|会話).*(っけ|覚えてる|覚えている|[？?])$",
            text,
        ):
            return True

        return bool(re.search(
            r".*(話|内容|こと|会話).*(したっけ|してたっけ|していたっけ|覚えてる|覚えている|[？?])$",
            text,
        ))
    #=====================================

    # 最大5件の再質問候補をAIで分類する
    def classify_past_recall_batch(
        self,
        batch_index: int,
        classification_batch: list[dict[str, str]],
    ) -> dict[str, Any]:
        batch_start_time = time.time()
        provider, model_name = get_background_ai_config()

        system_instruction = """
        候補を互いに独立したユーザー発言として、1件ずつ分類してください。

        【分類】
        recall_question:
        過去のユーザーとAIの会話で、何を話したか、何を伝えたか、どのような回答を受けたかを確認する発言。
        現在の回答に利用できる新しい事実、経験、意見、条件、訂正、追加情報を含まないものに限る。

        factual_statement:
        ユーザー自身に関する事実、経験、行動、好み、状況、意見、予定などを含む発言。
        または、過去のユーザーとAIの会話ではなく、作品、人物、出来事、予定、方法、一般知識など、会話外の対象について尋ねる通常の質問。

        mixed:
        過去のユーザーとAIの会話内容を確認している一方で、現在の回答に利用できる新しい事実、経験、意見、条件、訂正、追加情報も含む発言。

        【判定ルール】
        ・各候補は他候補に影響されず、独立して判定する。
        ・単語、文末表現、疑問形だけを根拠に分類しない。
        ・過去会話の確認だけならrecall_question、contains_new_fact=falseとする。
        ・過去会話の確認と新しい情報が共存する場合はmixed、contains_new_fact=trueとする。
        ・過去会話を確認する必要がない質問はfactual_statementとする。
        ・判断に迷う場合は、必要な情報を誤って除外しないようmixedとする。
        ・入力のidを変更しない。
        ・すべての候補を出力する。
        ・classificationはrecall_question、factual_statement、mixedのいずれかにする。
        ・JSON以外の説明やMarkdownは出力しない。
        """.strip()

        user_prompt = f"""
        【候補】
        {json.dumps(classification_batch, ensure_ascii=False)}

        【出力形式】
        {{
        "results": [
            {{
            "id": "入力と同じid",
            "classification": "recall_question | factual_statement | mixed",
            "contains_new_fact": false,
            "confidence": 0.95
            }}
        ]
        }}
        """.strip()

        try:
            ai_result = generate_ai_response(
                provider=provider,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                response_format_json=True,
                model_name=model_name,
                openai_client=get_openai_client() if provider == "gpt" else None,
                gemini_client=get_gemini_client() if provider == "gemini" else None,
            )

            raw_text = str(ai_result.get("text", "") or "").strip()
            clean_text = (
                raw_text.replace("```json", "")
                .replace("```JSON", "")
                .replace("```", "")
                .strip()
            )
            parsed_data = json.loads(clean_text)

            if not isinstance(parsed_data, dict):
                raise ValueError("再質問判定結果がobject形式ではありません")

            batch_results = parsed_data.get("results", [])

            if not isinstance(batch_results, list):
                raise ValueError("再質問判定結果のresultsが配列ではありません")

            valid_batch_ids = {
                str(item.get("id", "") or "").strip()
                for item in classification_batch
            }
            valid_results = [
                result
                for result in batch_results
                if isinstance(result, dict)
                and str(result.get("id", "") or "").strip() in valid_batch_ids
            ]

            return {
                "batch_index": batch_index,
                "candidate_count": len(classification_batch),
                "status": "success",
                "processing_time": time.time() - batch_start_time,
                "in_tokens": int(ai_result.get("in_tokens", 0) or 0),
                "out_tokens": int(ai_result.get("out_tokens", 0) or 0),
                "provider": str(ai_result.get("provider", provider) or provider),
                "model_name": str(ai_result.get("model_name", model_name) or model_name),
                "results": valid_results,
            }

        except Exception as error:
            error_text = (
                f"過去会話再質問判定バッチエラー: batch={batch_index} | "
                f"{type(error).__name__}: {error}"
            )
            print(error_text)

            return {
                "batch_index": batch_index,
                "candidate_count": len(classification_batch),
                "status": "error",
                "processing_time": time.time() - batch_start_time,
                "in_tokens": 0,
                "out_tokens": 0,
                "provider": provider,
                "model_name": model_name,
                "results": [],
                "error": error_text,
            }
    #=====================================

    # 過去会話候補を分類し、新しい事実を含まない再質問を会話単位で除外する
    def filter_past_recall_questions_with_ai(
        self,
        results: list[dict[str, Any]],
        audit_message_id: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        start_time = time.time()
        candidate_by_id: dict[str, dict[str, Any]] = {}

        for item in results or []:
            if not isinstance(item, dict):
                continue

            role = str(item.get("role", "") or "").strip()
            content = str(item.get("content", "") or "").strip()

            if role != "user" or not content:
                continue

            message_id = str(item.get("message_id", "") or "").strip()
            candidate_id = message_id or f"legacy_{item.get('id', '')}"

            if candidate_id not in candidate_by_id:
                candidate_by_id[candidate_id] = {
                    "id": candidate_id,
                    "content": content,
                }

        before_count = len(candidate_by_id)
        default_metrics = {
            "processing_time": 0.0,
            "in_tokens": 0,
            "out_tokens": 0,
            "api_cost": 0.0,
            "before_count": before_count,
            "ai_candidate_count": 0,
            "unique_content_count": 0,
            "duplicate_content_count": 0,
            "after_count": before_count,
            "excluded_count": 0,
            "excluded_items": [],
            "batch_count": 0,
            "failed_batch_count": 0,
            "status": "skipped",
        }

        if not candidate_by_id:
            default_metrics["processing_time"] = time.time() - start_time
            return results or [], default_metrics

        ai_candidate_by_id = {
            candidate_id: candidate
            for candidate_id, candidate in candidate_by_id.items()
            if self.is_past_recall_question(
                str(candidate.get("content", "") or "")
            )
        }

        if not ai_candidate_by_id:
            processing_time = time.time() - start_time
            metrics = {
                **default_metrics,
                "processing_time": processing_time,
                "status": "skipped_no_recall_candidates",
            }
            self.save_past_recall_audit_log(
                metrics=metrics,
                analysis_data={
                    "version": 1,
                    "before_count": before_count,
                    "ai_candidate_count": 0,
                    "after_count": before_count,
                    "excluded_count": 0,
                    "candidates": [],
                    "excluded_items": [],
                },
                audit_message_id=audit_message_id,
            )
            return results or [], metrics

        content_groups: dict[str, dict[str, Any]] = {}

        for candidate_id, candidate in ai_candidate_by_id.items():
            content = str(candidate.get("content", "") or "").strip()
            normalized_content = unicodedata.normalize("NFKC", content)
            normalized_content = re.sub(
                r"\s+",
                " ",
                normalized_content,
            ).strip().lower()

            if not normalized_content:
                normalized_content = f"__empty__{candidate_id}"

            if normalized_content not in content_groups:
                content_groups[normalized_content] = {
                    "representative_id": candidate_id,
                    "content": content,
                    "candidate_ids": [],
                }

            content_groups[normalized_content]["candidate_ids"].append(
                candidate_id
            )

        classification_items = [
            {
                "id": group["representative_id"],
                "content": group["content"],
            }
            for group in content_groups.values()
        ]
        representative_to_candidate_ids = {
            group["representative_id"]: list(group["candidate_ids"])
            for group in content_groups.values()
        }
        unique_content_count = len(classification_items)
        duplicate_content_count = max(
            0,
            len(ai_candidate_by_id) - unique_content_count,
        )
        classification_batches = [
            classification_items[index:index + 5]
            for index in range(0, len(classification_items), 5)
        ]

        batch_execution_results = []

        if classification_batches:
            worker_count = min(3, len(classification_batches))

            with ThreadPoolExecutor(
                max_workers=worker_count
            ) as executor:
                future_to_batch_index = {
                    executor.submit(
                        self.classify_past_recall_batch,
                        batch_index,
                        classification_batch,
                    ): batch_index
                    for batch_index, classification_batch
                    in enumerate(classification_batches, start=1)
                }

                for future in as_completed(future_to_batch_index):
                    batch_index = future_to_batch_index[future]

                    try:
                        batch_execution_results.append(
                            future.result()
                        )
                    except Exception as error:
                        error_text = (
                            "過去会話再質問判定並列実行エラー: "
                            f"batch={batch_index} | "
                            f"{type(error).__name__}: {error}"
                        )
                        print(error_text)
                        batch_execution_results.append({
                            "batch_index": batch_index,
                            "candidate_count": 0,
                            "status": "error",
                            "processing_time": 0.0,
                            "in_tokens": 0,
                            "out_tokens": 0,
                            "results": [],
                            "error": error_text,
                        })

        batch_execution_results.sort(
            key=lambda item: item.get("batch_index", 0)
        )

        classification_by_id: dict[str, dict[str, Any]] = {}
        total_in_tokens = 0
        total_out_tokens = 0
        failed_batch_count = 0
        provider_name, model_name = get_background_ai_config()

        for batch_result in batch_execution_results:
            total_in_tokens += int(
                batch_result.get("in_tokens", 0) or 0
            )
            total_out_tokens += int(
                batch_result.get("out_tokens", 0) or 0
            )

            if batch_result.get("status") != "success":
                failed_batch_count += 1
                continue

            provider_name = str(
                batch_result.get("provider", provider_name)
                or provider_name
            )
            model_name = str(
                batch_result.get("model_name", model_name)
                or model_name
            )

            for classification in (
                batch_result.get("results", []) or []
            ):
                representative_id = str(
                    classification.get("id", "") or ""
                ).strip()

                if not representative_id:
                    continue

                related_candidate_ids = (
                    representative_to_candidate_ids.get(
                        representative_id,
                        [representative_id],
                    )
                )

                for candidate_id in related_candidate_ids:
                    classification_by_id[candidate_id] = dict(
                        classification
                    )

        excluded_ids: set[str] = set()
        excluded_items = []

        for candidate_id, candidate in candidate_by_id.items():
            classification = classification_by_id.get(candidate_id)

            if not isinstance(classification, dict):
                continue

            classification_name = str(
                classification.get("classification", "") or ""
            ).strip().lower()
            contains_new_fact = classification.get(
                "contains_new_fact",
                True,
            )

            if classification_name not in {
                "recall_question",
                "factual_statement",
                "mixed",
            }:
                classification_name = "mixed"

            if not isinstance(contains_new_fact, bool):
                contains_new_fact = True

            try:
                confidence = float(
                    classification.get("confidence", 0.0) or 0.0
                )
            except (TypeError, ValueError):
                confidence = 0.0

            confidence = max(0.0, min(confidence, 1.0))

            if (
                classification_name == "recall_question"
                and contains_new_fact is False
                and confidence >= 0.85
            ):
                excluded_ids.add(candidate_id)
                excluded_items.append({
                    "id": candidate_id,
                    "content": candidate.get("content", ""),
                    "classification": classification_name,
                    "contains_new_fact": contains_new_fact,
                    "confidence": confidence,
                })

        filtered_results = []

        for item in results or []:
            if not isinstance(item, dict):
                continue

            message_id = str(
                item.get("message_id", "") or ""
            ).strip()
            conversation_id = (
                message_id
                if message_id
                else f"legacy_{item.get('id', '')}"
            )

            if conversation_id not in excluded_ids:
                filtered_results.append(item)

        processing_time = time.time() - start_time
        after_count = max(0, before_count - len(excluded_ids))
        analysis_candidates = []

        for item in results or []:
            if not isinstance(item, dict) or item.get("role") != "user":
                continue

            message_id = str(
                item.get("message_id", "") or ""
            ).strip()
            candidate_id = message_id or f"legacy_{item.get('id', '')}"
            classification = classification_by_id.get(
                candidate_id,
                {},
            )

            try:
                confidence = (
                    float(
                        classification.get("confidence", 0.0)
                        or 0.0
                    )
                    if classification
                    else None
                )
            except (TypeError, ValueError):
                confidence = None

            analysis_candidates.append({
                "id": candidate_id,
                "message_id": message_id or None,
                "content": str(item.get("content", "") or ""),
                "created_at": item.get("created_at"),
                "similarity": float(
                    item.get("similarity", 0.0) or 0.0
                ),
                "final_score": float(
                    item.get("final_score", 0.0) or 0.0
                ),
                "aggregated_score": float(
                    item.get(
                        "aggregated_score",
                        item.get("final_score", 0.0),
                    )
                    or 0.0
                ),
                "sent_to_ai": candidate_id in ai_candidate_by_id,
                "classification": (
                    str(
                        classification.get(
                            "classification",
                            "",
                        )
                        or ""
                    )
                    or None
                ),
                "contains_new_fact": classification.get(
                    "contains_new_fact"
                ),
                "confidence": confidence,
                "excluded": candidate_id in excluded_ids,
            })

        analysis_data = {
            "version": 1,
            "before_count": before_count,
            "ai_candidate_count": len(ai_candidate_by_id),
            "unique_content_count": unique_content_count,
            "duplicate_content_count": duplicate_content_count,
            "after_count": after_count,
            "excluded_count": len(excluded_ids),
            "batch_count": len(classification_batches),
            "failed_batch_count": failed_batch_count,
            "candidates": analysis_candidates,
            "excluded_items": excluded_items,
        }
        api_cost = calculate_ai_cost(
            provider=provider_name,
            in_tokens=total_in_tokens,
            out_tokens=total_out_tokens,
        )

        if failed_batch_count == 0:
            status = "success"
        elif failed_batch_count < len(classification_batches):
            status = "partial_success"
        else:
            status = "error"

        metrics = {
            "processing_time": processing_time,
            "in_tokens": total_in_tokens,
            "out_tokens": total_out_tokens,
            "api_cost": api_cost,
            "before_count": before_count,
            "ai_candidate_count": len(ai_candidate_by_id),
            "unique_content_count": unique_content_count,
            "duplicate_content_count": duplicate_content_count,
            "after_count": after_count,
            "excluded_count": len(excluded_ids),
            "excluded_items": excluded_items,
            "provider": provider_name,
            "model_name": model_name,
            "batch_count": len(classification_batches),
            "failed_batch_count": failed_batch_count,
            "status": status,
        }
        self.save_past_recall_audit_log(
            metrics=metrics,
            analysis_data=analysis_data,
            audit_message_id=audit_message_id,
        )
        return filtered_results, metrics
    #=====================================

    # 過去会話の再質問除外結果を監査ログへ保存する
    def save_past_recall_audit_log(
        self,
        metrics: dict[str, Any],
        analysis_data: dict[str, Any],
        audit_message_id: str = "",
    ) -> None:
        try:
            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "past_recall_classification",
                "processing_time": float(metrics.get("processing_time", 0.0) or 0.0),
                "in_tokens": int(metrics.get("in_tokens", 0) or 0),
                "out_tokens": int(metrics.get("out_tokens", 0) or 0),
                "api_cost": float(metrics.get("api_cost", 0.0) or 0.0),
                "details": (
                    f"provider={metrics.get('provider', 'none')} | "
                    f"model={metrics.get('model_name', 'none')} | "
                    f"before={metrics.get('before_count', 0)} | "
                    f"ai_candidates={metrics.get('ai_candidate_count', 0)} | "
                    f"unique={metrics.get('unique_content_count', 0)} | "
                    f"duplicates={metrics.get('duplicate_content_count', 0)} | "
                    f"batches={metrics.get('batch_count', 0)} | "
                    f"failed_batches={metrics.get('failed_batch_count', 0)} | "
                    f"after={metrics.get('after_count', 0)} | "
                    f"excluded={metrics.get('excluded_count', 0)} | "
                    f"status={metrics.get('status', 'unknown')}"
                ),
                "analysis_data": analysis_data,
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as error:
            print(
                "過去会話再質問判定ログ保存エラー: "
                f"{type(error).__name__}: {error}"
            )
    #=====================================

    # Google Search Groundingの実行結果を監査ログへ保存する
    def save_search_execution_audit_log(
        self,
        *,
        processing_time: float,
        in_tokens: int,
        out_tokens: int,
        api_cost: float,
        model_name: str,
        processing_type: str,
        response_mode: str,
        audit_message_id: str = "",
    ) -> None:
        try:
            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "SEARCH_EXECUTION",
                "processing_time": float(processing_time or 0.0),
                "in_tokens": int(in_tokens or 0),
                "out_tokens": int(out_tokens or 0),
                "api_cost": float(api_cost or 0.0),
                "details": (
                    "provider=gemini"
                    f" | model={model_name}"
                    " | Google Search Grounding"
                    f" | 処理区分:{processing_type}"
                    f" | 回答モード:{response_mode}"
                ),
                "analysis_data": {
                    "provider": "gemini",
                    "model_name": model_name,
                    "processing_type": processing_type,
                    "response_mode": response_mode,
                },
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as error:
            print(
                "検索実行監査ログ保存エラー: "
                f"{type(error).__name__}: {error}"
            )

    #=====================================

    # Google Search Groundingの実行エラーを監査ログへ保存する
    def save_search_execution_error_audit_log(
        self,
        *,
        processing_time: float,
        model_name: str,
        processing_type: str,
        response_mode: str,
        error: Exception,
        audit_message_id: str = "",
    ) -> None:
        try:
            error_type = type(error).__name__
            error_message = str(error or "").strip()

            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "SEARCH_EXECUTION_ERROR",
                "processing_time": float(processing_time or 0.0),
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "details": (
                    "provider=gemini"
                    f" | model={model_name}"
                    " | Google Search Grounding"
                    f" | 処理区分:{processing_type}"
                    f" | 回答モード:{response_mode}"
                    " | status=error"
                    f" | error_type={error_type}"
                    f" | error_message={error_message}"
                ),
                "analysis_data": {
                    "provider": "gemini",
                    "model_name": model_name,
                    "processing_type": processing_type,
                    "response_mode": response_mode,
                    "status": "error",
                    "error_type": error_type,
                    "error_message": error_message,
                },
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as audit_error:
            print(
                "検索実行エラー監査ログ保存エラー: "
                f"{type(audit_error).__name__}: {audit_error}"
            )

    #=====================================

    # 詳細回答の成功結果を監査ログへ保存する
    def save_detail_success_audit_log(
        self,
        *,
        processing_time: float,
        in_tokens: int,
        out_tokens: int,
        api_cost: float,
        provider: str,
        model_name: str,
        detail_type: str,
        point_cost: int,
        point_status: str,
        audit_message_id: str,
        original_message_id: str = "",
    ) -> None:
        try:
            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "CHAT_SUCCESS" if point_status in {"used", "already_processed"} else "DETAIL_POINT_PROCESSING_ERROR",
                "processing_time": float(processing_time or 0.0),
                "in_tokens": int(in_tokens or 0),
                "out_tokens": int(out_tokens or 0),
                "api_cost": float(api_cost or 0.0),
                "details": (
                    f"provider={provider}"
                    f" | model={model_name}"
                    f" | response_route={detail_type}_direct"
                    f" | 処理区分={detail_type}"
                    f" | 回答モード={'factual' if detail_type == 'detailed_search' else 'analysis'}"
                    f" | point_cost={point_cost}"
                    f" | point_status={point_status}"
                    f" | original_message_id={original_message_id}"
                ),
                "analysis_data": {
                    "provider": provider,
                    "model_name": model_name,
                    "response_route": f"{detail_type}_direct",
                    "processing_type": detail_type,
                    "response_mode": "factual" if detail_type == "detailed_search" else "analysis",
                    "point_cost": point_cost,
                    "point_status": point_status,
                    "original_message_id": original_message_id,
                },
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as error:
            print(
                "詳細回答監査ログ保存エラー: "
                f"{type(error).__name__}: {error}"
            )
    #=====================================

    # 検索語ごとの候補一覧とスコア内訳を監査ログへ保存する
    def save_past_log_candidates_audit(
        self,
        stage: str,
        parallel_results: list[dict[str, Any]],
        audit_message_id: str = "",
    ) -> None:
        query_results = []

        for query_group in parallel_results or []:
            query = str(query_group.get("query", "") or "")
            candidates = []

            for rank, item in enumerate(
                query_group.get("results", []) or [],
                start=1,
            ):
                if not isinstance(item, dict):
                    continue

                candidates.append({
                    "rank": rank,
                    "id": item.get("id"),
                    "message_id": str(item.get("message_id", "") or "") or None,
                    "role": item.get("role"),
                    "content": str(item.get("content", "") or ""),
                    "created_at": item.get("created_at"),
                    "similarity": float(item.get("similarity", 0.0) or 0.0),
                    "matched_keywords": list(item.get("matched_keywords", []) or []),
                    "keyword_bonus": float(item.get("keyword_bonus", 0.0) or 0.0),
                    "matched_event_verbs": list(
                        item.get("matched_event_verbs", []) or []
                    ),
                    "event_verb_bonus": float(
                        item.get("event_verb_bonus", 0.0) or 0.0
                    ),
                    "final_score": float(item.get("final_score", 0.0) or 0.0),
                    "aggregated_score": float(
                        item.get("aggregated_score", item.get("final_score", 0.0))
                        or 0.0
                    ),
                })

            query_results.append({
                "query": query,
                "candidate_count": len(candidates),
                "candidates": candidates,
            })

        try:
            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "past_log_candidates",
                "processing_time": 0.0,
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "details": (
                    f"stage={stage} | "
                    f"query_count={len(query_results)} | "
                    f"candidate_count={sum(item['candidate_count'] for item in query_results)}"
                ),
                "analysis_data": {
                    "version": 1,
                    "stage": stage,
                    "query_results": query_results,
                },
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as error:
            print(
                "過去会話候補ログ保存エラー: "
                f"{type(error).__name__}: {error}"
            )
    #=====================================

    # 回答生成へ渡す過去会話の最終採用結果を監査ログへ保存する
    def save_past_log_final_selection(
        self,
        search_queries: list[str],
        selected_results: list[dict[str, Any]],
        audit_message_id: str = "",
    ) -> None:
        selected_items = [
            {
                "id": item.get("id"),
                "message_id": str(item.get("message_id", "") or "") or None,
                "role": item.get("role"),
                "content": str(item.get("content", "") or ""),
                "created_at": item.get("created_at"),
                "similarity": float(item.get("similarity", 0.0) or 0.0),
                "final_score": float(item.get("final_score", 0.0) or 0.0),
                "aggregated_score": float(
                    item.get("aggregated_score", item.get("final_score", 0.0))
                    or 0.0
                ),
            }
            for item in selected_results
            if isinstance(item, dict) and item.get("role") == "user"
        ]

        try:
            self.supabase.table("system_audit_logs").insert({
                "user_id": self.user_id,
                "user_plan": self.get_current_plan_code(),
                "event_type": "past_log_final_selection",
                "processing_time": 0.0,
                "in_tokens": 0,
                "out_tokens": 0,
                "api_cost": 0.0,
                "details": (
                    f"search_query_count={len(search_queries)} | "
                    f"selected_count={len(selected_items)} | "
                    f"final_limit={PAST_LOG_FINAL_COUNT}"
                ),
                "analysis_data": {
                    "version": 1,
                    "search_queries": list(search_queries),
                    "final_selected_count": len(selected_items),
                    "final_limit": PAST_LOG_FINAL_COUNT,
                    "selected_items": selected_items,
                },
                "message_id": str(audit_message_id or ""),
            }).execute()
        except Exception as error:
            print(
                "過去会話最終採用ログ保存エラー: "
                f"{type(error).__name__}: {error}"
            )
    #=====================================

    # 1つの検索語から過去会話の初期候補を取得してキーワード加点する
    def search_past_log_candidates(
        self,
        query_text: str,
        excluded_message_ids: list[str] | None = None,
        created_after: str | None = None,
    ) -> list[dict[str, Any]]:
        query_text = str(query_text or "").strip()

        if not query_text:
            return []

        excluded_message_ids = [
            str(message_id).strip()
            for message_id in excluded_message_ids or []
            if str(message_id).strip()
        ]

        try:
            query_embedding = generate_gemini_embedding(
                client=get_gemini_client(),
                text=query_text,
                task_type="RETRIEVAL_QUERY",
            )

            if not query_embedding:
                return []

            response = self.supabase.rpc(
                "match_messages_all_scoped",
                {
                    "query_embedding": query_embedding,
                    "match_threshold": 0.60,
                    "match_count": PAST_LOG_CANDIDATE_COUNT,
                    "filter_user_id": self.user_id,
                    "p_excluded_message_ids": excluded_message_ids,
                    "p_created_after": created_after,
                },
            ).execute()
            results = response.data or []
            keywords = [
                match.group()
                for match in re.finditer(
                    r"[一-龠々𠮷〆]+|[ぁ-ん]{2,}|[ァ-ヶー]{2,}",
                    query_text,
                )
                if len(match.group()) >= 2
            ]

            for item in results:
                similarity = float(item.get("similarity", 0) or 0)
                content = str(item.get("content", "") or "")
                matched_keywords = [
                    keyword
                    for keyword in keywords
                    if len(keyword) >= 4 and keyword in content
                ]
                keyword_bonus = 0.10 if matched_keywords else 0.0

                item["search_query"] = query_text
                item["similarity"] = similarity
                item["matched_keywords"] = matched_keywords
                item["keyword_bonus"] = keyword_bonus
                item["final_score"] = similarity + keyword_bonus

            results.sort(
                key=lambda item: item.get("final_score", 0.0),
                reverse=True,
            )
            return results

        except Exception as error:
            print(
                "過去会話候補取得エラー: "
                f"{type(error).__name__}: {error}"
            )
            return []
    #=====================================

    # 過去検索のRPC検索処理関数
    # Embedding → Supabase RPC → 類似度＋文字一致ボーナス → 並べ替え
    def search_past_logs_hybrid(
        self,
        query_text: str,
        excluded_message_ids: list | None = None,
        created_after: str | None = None,
    ) -> list:
        query_text = str(query_text or "").strip()

        if not query_text:
            return []

        excluded_message_ids = [
            str(message_id).strip()
            for message_id in (excluded_message_ids or [])
            if str(message_id).strip()
        ]

        try:
            query_embedding = generate_gemini_embedding(
                client=get_gemini_client(),
                text=query_text,
                task_type="RETRIEVAL_QUERY",
            )

            if not query_embedding:
                return []

            response = self.supabase.rpc(
                "match_messages_all_scoped",
                {
                    "query_embedding": query_embedding,
                    "match_threshold": 0.60,
                    "match_count": PAST_LOG_CANDIDATE_COUNT,
                    "filter_user_id": self.user_id,
                    "p_excluded_message_ids": excluded_message_ids,
                    "p_created_after": created_after,
                },
            ).execute()

            results = response.data or []

            keywords = [
                match.group()
                for match in re.finditer(
                    r"[一-龠々𠮷〆]+|[ぁ-ん]{2,}|[ァ-ヶー]{2,}",
                    query_text,
                )
                if len(match.group()) >= 2
            ]

            for item in results:
                score = float(item.get("similarity", 0) or 0)
                content = str(item.get("content", "") or "")
                bonus = 0.0

                for keyword in keywords:
                    if len(keyword) >= 4 and keyword in content:
                        bonus += 0.10
                        break

                item["final_score"] = score + bonus

            results.sort(
                key=lambda item: item.get("final_score", 0.0),
                reverse=True,
            )

            enriched_results = self.attach_assistant_responses_to_candidates(results)

            # 新しい事実を含まない過去会話の再質問をグループ化前に除外する
            filtered_results, _ = self.filter_past_recall_questions_with_ai(
                enriched_results
            )

            grouped_results = self.select_grouped_past_logs(
                candidate_results=filtered_results,
                final_count=PAST_LOG_FINAL_COUNT,
                duplicate_threshold=PAST_LOG_DUPLICATE_THRESHOLD,
            )

            return self.combine_past_log_results(grouped_results)

        except Exception as error:
            print(
                "過去会話検索エラー: "
                f"{type(error).__name__}: {error}"
            )
            return []
    #=====================================

    # 候補のmessage_idと同じ会話ターンのassistant回答をまとめて取得
    def attach_assistant_responses_to_candidates(
        self,
        candidate_results: list,
    ) -> list:
        if not candidate_results:
            return []

        message_ids = list(
            dict.fromkeys(
                str(item.get("message_id", "") or "")
                for item in candidate_results
                if item.get("message_id")
            )
        )

        assistant_by_message_id = {}

        if message_ids:
            try:
                response = (
                    self.supabase
                    .table("messages")
                    .select(
                        "id,role,content,message_id,created_at"
                    )
                    .eq("user_id", self.user_id)
                    .eq("role", "assistant")
                    .in_("message_id", message_ids)
                    .order("created_at", desc=False)
                    .execute()
                )

                for message in response.data or []:
                    message_id = str(
                        message.get("message_id", "") or ""
                    )

                    if not message_id:
                        continue

                    assistant_by_message_id.setdefault(
                        message_id,
                        [],
                    ).append(message)

            except Exception as error:
                print(
                    "過去AI返答取得エラー: "
                    f"{type(error).__name__}: {error}"
                )

        enriched_results = []

        for candidate in candidate_results:
            enriched_candidate = dict(candidate)
            message_id = str(
                candidate.get("message_id", "") or ""
            )

            assistant_messages = assistant_by_message_id.get(
                message_id,
                [],
            )

            assistant_contents = [
                str(message.get("content", "") or "").strip()
                for message in assistant_messages
                if str(message.get("content", "") or "").strip()
            ]

            enriched_candidate["assistant_messages"] = assistant_messages
            enriched_candidate["assistant_content"] = "\n".join(
                assistant_contents
            )

            enriched_results.append(enriched_candidate)

        return enriched_results
    #=====================================

    # 過去会話の比較用の3関数
    def normalize_past_log_text(self, value: str) -> str:
        text = unicodedata.normalize("NFKC", str(value or "")).lower()
        text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
        return re.sub(
            r"[\s、。！？!?,.:：；;「」『』（）()\【】]+",
            "",
            text,
        )

    def calculate_past_log_similarity(
        self,
        text_a: str,
        text_b: str,
    ) -> float:
        normalized_a = self.normalize_past_log_text(text_a)
        normalized_b = self.normalize_past_log_text(text_b)

        if not normalized_a or not normalized_b:
            return 0.0

        if normalized_a == normalized_b:
            return 1.0

        return SequenceMatcher(
            None,
            normalized_a,
            normalized_b,
        ).ratio()

    def build_past_log_comparison_text(self, item: dict) -> str:
        user_content = str(item.get("content", "") or "").strip()
        assistant_content = str(
            item.get("assistant_content", "") or ""
        ).strip()

        if assistant_content:
            return (
                f"ユーザー発言:\n{user_content}\n\n"
                f"AI回答:\n{assistant_content}"
            )

        return user_content
    #=====================================

    # 日付取得関数
    def get_past_log_date(self, item: dict) -> str:
        created_at = str(item.get("created_at", "") or "").strip()

        if not created_at:
            return ""

        try:
            parsed_datetime = datetime.fromisoformat(
                created_at.replace("Z", "+00:00")
            )
            return parsed_datetime.date().isoformat()
        except Exception:
            return created_at[:10]
    #=====================================

    # 類似する過去会話を同じグループへまとめる関数
    def group_similar_past_logs(
        self,
        candidate_results: list,
        duplicate_threshold: float = 0.82,
    ) -> list:
        groups = []

        for candidate in candidate_results:
            candidate_content = self.build_past_log_comparison_text(candidate)

            if not candidate_content.strip():
                continue

            candidate_score = float(
                candidate.get("final_score", 0.0) or 0.0
            )
            candidate_date = self.get_past_log_date(candidate)

            matched_group = None
            matched_similarity = 0.0

            for group in groups:
                representative_content = (
                    self.build_past_log_comparison_text(
                        group["representative"]
                    )
                )
                similarity = self.calculate_past_log_similarity(
                    candidate_content,
                    representative_content,
                )

                if (
                    similarity >= duplicate_threshold
                    and similarity > matched_similarity
                ):
                    matched_group = group
                    matched_similarity = similarity

            if matched_group is None:
                dates = set()

                if candidate_date:
                    dates.add(candidate_date)

                groups.append({
                    "representative": candidate,
                    "members": [candidate],
                    "dates": dates,
                    "highest_score": candidate_score,
                })
                continue

            matched_group["members"].append(candidate)

            if candidate_date:
                matched_group["dates"].add(candidate_date)

            if candidate_score > matched_group["highest_score"]:
                matched_group["representative"] = candidate
                matched_group["highest_score"] = candidate_score

        return groups
    #=====================================

    # 類似会話グループへ別日に繰り返された回数のボーナスを付ける関数
    def score_past_log_groups(self, groups: list) -> list:
        scored_groups = []

        for group in groups:
            representative = dict(group["representative"])

            date_count = len({
                date_value
                for date_value in group["dates"]
                if date_value
            })

            additional_date_count = max(0, date_count - 1)

            repeat_bonus = min(
                additional_date_count * PAST_LOG_REPEAT_BONUS_PER_DAY,
                PAST_LOG_REPEAT_BONUS_MAX,
            )

            original_score = float(
                group.get("highest_score", 0.0) or 0.0
            )
            aggregated_score = original_score + repeat_bonus

            representative["original_final_score"] = original_score
            representative["repeat_date_count"] = date_count
            representative["repeat_message_count"] = len(group["members"])
            representative["repeat_bonus"] = repeat_bonus
            representative["aggregated_score"] = aggregated_score

            scored_groups.append(representative)

        scored_groups.sort(
            key=lambda item: item.get("aggregated_score", 0.0),
            reverse=True,
        )

        return scored_groups
    #=====================================

    # 過去会話候補をグループ化し、スコア上位の代表会話を選ぶ関数
    def select_grouped_past_logs(
        self,
        candidate_results: list,
        final_count: int = 3,
        duplicate_threshold: float = 0.82,
    ) -> list:
        groups = self.group_similar_past_logs(
            candidate_results,
            duplicate_threshold,
        )

        scored_groups = self.score_past_log_groups(groups)

        return scored_groups[:final_count]
    #=====================================

    # 代表として選ばれた過去会話をユーザー発言とAI回答の順に並べる関数
    def combine_past_log_results(
        self,
        grouped_results: list,
    ) -> list:
        combined_results = []

        for user_message in grouped_results:
            clean_user_message = dict(user_message)

            assistant_messages = clean_user_message.pop(
                "assistant_messages",
                [],
            )
            clean_user_message.pop("assistant_content", None)

            combined_results.append(clean_user_message)

            for assistant_message in assistant_messages:
                combined_results.append(assistant_message)

        return combined_results
    #=====================================

    # 過去会話検索結果を通常会話プロンプト用の文章へ整形する関数
    def format_past_logs_context(self, results: list) -> str:
        if not results:
            return "なし"

        lines = []

        for item in results:
            role = str(item.get("role", "") or "")
            content = str(item.get("content", "") or "").strip()
            created_at = str(item.get("created_at", "") or "").strip()

            if not content:
                continue

            speaker = (
                "ユーザー"
                if role == "user"
                else "コンシェルジュ"
            )

            if created_at:
                lines.append(
                    f"【{created_at}】{speaker}：{content}"
                )
            else:
                lines.append(f"{speaker}：{content}")

        return "\n".join(lines) if lines else "なし"
    #=====================================

    # 指定した会話を除外して直近の会話履歴を取得する
    def get_recent_history(
        self,
        limit: int = 10,
        excluded_message_ids: list[str] | None = None,
    ) -> str:
        excluded_ids = [
            str(message_id).strip()
            for message_id in (excluded_message_ids or [])
            if str(message_id).strip()
        ]
        query = (
            self.supabase.table("messages")
            .select("role,content,message_id,created_at")
            .eq("user_id", self.user_id)
            .eq("chat_room", "talk")
            .order("created_at", desc=True)
            .limit(max(1, min(limit, 20)))
        )

        if excluded_ids:
            query = query.not_.in_("message_id", excluded_ids)

        response = query.execute()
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
    #=====================================

    # 現在ターンを除き、直前の完結したuser・assistantの1往復を取得する
    def get_recent_conversation_turn(
        self,
        excluded_message_ids: list[str] | None = None,
    ) -> str:
        excluded_ids = {
            str(message_id).strip()
            for message_id in (excluded_message_ids or [])
            if str(message_id).strip()
        }
        response = (
            self.supabase.table("messages")
            .select("role,content,message_id,created_at")
            .eq("user_id", self.user_id)
            .eq("chat_room", "talk")
            .order("created_at", desc=True)
            .limit(20)
            .execute()
        )
        conversations = {}

        for message in response.data or []:
            message_id = str(message.get("message_id", "") or "").strip()

            if not message_id or message_id in excluded_ids:
                continue

            conversations.setdefault(message_id, []).append(message)

        for messages in conversations.values():
            user_messages = [
                message for message in messages
                if message.get("role") == "user"
            ]
            assistant_messages = [
                message for message in messages
                if message.get("role") == "assistant"
            ]

            if not user_messages or not assistant_messages:
                continue

            user_content = str(
                user_messages[-1].get("content", "") or ""
            ).strip()
            assistant_content = str(
                assistant_messages[-1].get("content", "") or ""
            ).strip()

            if user_content and assistant_content:
                return (
                    f"ユーザー: {user_content}\n"
                    f"AI: {assistant_content}"
                )

        return "なし"
    #=====================================

    # 会話ルーター判定用に現在ターンを除いた直近履歴を取得する
    def get_recent_history_for_router(
        self,
        limit: int = 6,
        excluded_message_ids: list[str] | None = None,
    ) -> str:
        return self.get_recent_history(
            limit=limit,
            excluded_message_ids=excluded_message_ids,
        )
    #=====================================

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
    #=============================================    

    # 検索要否、回答モード、試算意図を1回のAI呼び出しで判定する
    def classify_search_and_response_mode(
        self,
        user_input: str,
        recent_history: str = "",
    ) -> dict[str, Any]:
        try:
            judge_prompt = f"""
            あなたはAIチャットの振り分けシステムです。
            直近の会話と最新ユーザー発言を読み、検索要否と回答モード、試算意図を判定してください。

            【検索要否】
            ・最新情報、現在進行中の情報、現在の価格、天気、ニュース、相場、上映情報、店舗情報、製品仕様などを正確に回答するためにインターネット検索が必要なら need_search を true にしてください。
            ・制度、法令、税制、公的制度、上限額、対象・利用条件、料金、価格、金利、仕様など、現在変更され得る客観的事実の確認は、既知の内容や過去回答があっても need_search を true にしてください。
            ・「いくらまで」「誰が対象」「利用できるか」「いつまで」「併用できるか」なども上限・適用条件の確認として扱います。ただし、ユーザー指定の数値だけで完結する試算は need_search を false にしてください。
            ・固有名詞や作品について、内容、経歴、仕様、登場人物、あらすじ、設定、組織、人間関係などの説明や確認を求めている場合は、need_search を true にしてください。
            ・一般知識、日常会話、悩み相談、感想、アイデア出し、ユーザーが提示した数値だけで完結する単純な計算や分析は、need_search を false にしてください。
            ・直前の検索対象となる質問へ、最新発言が地域、条件、対象などを追加または訂正している場合は、文脈を引き継いで判定してください。
            ・ユーザー自身の過去の発言や記憶を確認する質問では、インターネット検索を優先せず、記憶や過去会話を利用してください。

            【回答モード】
            次のうち、今回の回答に最も適したものを1つ選んでください。

            short_chat:
            挨拶、お礼、短い呼びかけ、相づち、短い終了宣言。

            conversation:
            日常の出来事、趣味、家族、雑談、感想の共有。
            親しみやすい自然な会話が中心。

            support:
            悩み、愚痴、疲労、体調、落ち込み、対人関係など。
            受け止めと状況整理が必要。

            analysis:
            企画、壁打ち、比較、意思決定、原因分析、試算、見積もり、シミュレーション。
            具体的な整理、推定、判断材料が必要な回答。
            一般知識について複数の手法、概念、選択肢の違い、特徴、使い分けを比較する質問は analysis にしてください。

            factual:
            事実、最新情報、検索結果、制度、仕様、ルール、公開情報の確認。
            既に確定している数値や公表値を確認する質問は factual にしてください。
            制度、上限額、対象条件、利用条件などの客観的事実の確認は、過去に同じ回答があっても factual にしてください。
            ただし、ユーザーが提示した条件から新しい数値結果を計算・推定する質問は、factual ではなく analysis にしてください。

            default:
            複数モードが混在する、意図が不明、または分類に自信がない場合。

            【試算意図】
            ・ユーザーが提示した条件から、まだ確定していない金額、数量、割合、期間、差額、収支、結果などを新しく計算または推定する必要がある場合は requires_estimation を true にしてください。
            ・既に公表または確定している数値を確認するだけの場合は false にしてください。
            ・明示的に「試算」「計算」と書かれていなくても、回答するために新しい数値結果を算出する必要があれば true にしてください。
            ・同一または類似の質問へ過去に回答していても、最新ユーザー発言が再度数値計算を求めている場合は true にしてください。

            【同一または類似質問の再実行ルール】
            ・最新ユーザー発言が計算、試算、概算、シミュレーション、数値比較を明確に求めている場合は、直近の会話に同一または類似の質問と回答が存在していても、最新の依頼を新しい計算依頼として判定してください。
            ・過去に回答済みであることだけを理由に、response_mode を conversation へ変更してはいけません。
            ・最新ユーザー発言に計算条件と計算要求が含まれている場合は、response_mode を analysis、requires_estimation を true にしてください。
            ・過去の回答結果を正しい計算結果として引き継がず、最新ユーザー発言の条件を基準に、新しい計算が必要な依頼として判定してください。
            ・過去の回答と今回の条件が同じ場合でも、計算を省略したり、過去の回答を参照するだけの会話回答に変更してはいけません。

            【判定の優先順位】
            1. 最新ユーザー発言に明示された目的
            2. 最新ユーザー発言に含まれる条件
            3. 直近の会話履歴

            直近の会話履歴は、最新ユーザー発言の明示的な依頼を打ち消す理由として使用してはいけません。

            【重要】
            ・話題の種類ではなく、今回必要な回答方法で分類してください。
            ・検索要否と回答モードは別々に判定してください。
            ・検索が必要でも、試算、比較、壁打ち、意思決定などが目的なら analysis にしてください。
            ・検索結果や確定情報そのものの確認が目的なら factual にしてください。
            ・「現在販売中」「最新」「現在の価格」などにより検索が必要な場合でも、複数の商品・方法・候補について、価格、特徴、用途、利点、欠点、向いている人などを比較し、選択や結論を求めている場合は analysis を優先してください。
            ・factual は、単一の事実、価格、日付、仕様、販売状況、検索結果そのものを確認する質問に使用してください。
            ・「AとBを比較」「主要モデルを比較」「どれがおすすめ」「用途別に選ぶ」「メリット・デメリット」「結論を出して」などが含まれる場合は、検索の有無にかかわらず analysis を優先してください。
            ・短文でも、直近の会話の続きなら、文脈を考慮してください。
            ・不明確な場合は無理に分類せず default にしてください。
            ・JSON以外は出力しないでください。

            【直近の会話】
            {recent_history}

            【最新ユーザー発言】
            {user_input}

            【出力前の最終確認】
            ・制度、法令、税制、公的制度、上限額、対象・利用条件、料金、価格、金利、仕様など、変更され得る客観的事実の確認は、過去回答があっても need_search を true、response_mode を factual にしてください。
            ・ただし、固有名詞や制度名が含まれていても、変更され得る制度情報を回答に使わず、ユーザーが指定した数値だけで完結する計算・試算は、need_search を false、response_mode を analysis、requires_estimation を true にしてください。

            【出力形式】
            {{
                "need_search": false,
                "response_mode": "conversation",
                "requires_estimation": false,
                "confidence": 0.90
            }}
            """.strip()

            provider, model_name = get_background_ai_config()
            judge_result = generate_ai_response(
                provider=provider,
                system_instruction="",
                user_prompt=judge_prompt,
                response_format_json=True,
                model_name=model_name,
                openai_client=(
                    get_openai_client()
                    if provider == "gpt"
                    else None
                ),
                gemini_client=(
                    get_gemini_client()
                    if provider == "gemini"
                    else None
                ),
            )
            raw_text = str(judge_result.get("text", "") or "").strip()
            clean_text = (
                raw_text
                .replace("```json", "")
                .replace("```JSON", "")
                .replace("```", "")
                .strip()
            )
            judge_data = json.loads(clean_text)
            need_search = bool(judge_data.get("need_search", False))
            response_mode = str(
                judge_data.get("response_mode", "default") or "default"
            ).strip().lower()
            requires_estimation = bool(
                judge_data.get("requires_estimation", False)
            )

            try:
                confidence = float(judge_data.get("confidence", 0.0) or 0.0)
            except (TypeError, ValueError):
                confidence = 0.0

            if response_mode not in RESPONSE_MODES:
                response_mode = "default"

            confidence = max(0.0, min(confidence, 1.0))

            if confidence < 0.65:
                response_mode = "default"

            in_tokens = int(judge_result.get("in_tokens", 0) or 0)
            out_tokens = int(judge_result.get("out_tokens", 0) or 0)

            return {
                "need_search": need_search,
                "response_mode": response_mode,
                "confidence": confidence,
                "in_tokens": in_tokens,
                "out_tokens": out_tokens,
                "cost": calculate_ai_cost(
                    provider=provider,
                    in_tokens=in_tokens,
                    out_tokens=out_tokens,
                ),
                "requires_estimation": requires_estimation,
                "provider": str(
                    judge_result.get("provider", provider) or provider
                ),
                "model_name": str(
                    judge_result.get("model_name", model_name) or model_name
                ),
                "status": "success",
            }

        except Exception as error:
            print(
                "検索・応答モード判定エラー: "
                f"{type(error).__name__}: {error}"
            )
            return {
                "need_search": False,
                "response_mode": "default",
                "confidence": 0.0,
                "in_tokens": 0,
                "out_tokens": 0,
                "cost": 0.0,
                "requires_estimation": False,
                "provider": "",
                "model_name": "",
                "status": "error",
            }
    #=============================================

    # 挨拶・お礼・短い応答をmicro_chatとして判定する
    @staticmethod
    def is_micro_chat(user_input: str) -> bool:
        text = unicodedata.normalize(
            "NFKC",
            str(user_input or ""),
        ).strip().lower()

        if not text or len(text) > 12:
            return False

        micro_chat_patterns = (
            "おは",
            "おっはー",
            "こんにちは",
            "こんちは",
            "こんばんは",
            "おばんやす",
            "ただいま",
            "いってきます",
            "いってら",
            "ありがとう",
            "ありがと",
            "サンキュー",
            "サンクス",
            "おやすみ",
            "グッドナイト",
            "グッナイ",
            "ねる",
            "寝る",
            "へーい",
            "はーい",
            "やっほ",
        )
        return any(
            keyword in text
            for keyword in micro_chat_patterns
        )
    #============================================= 

    # 最小プロンプトと直近2メッセージでmicro_chatの回答を生成する
    def generate_micro_chat_reply(
        self,
        user_input: str,
        excluded_message_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        settings = UserSettingsService(
            self.supabase,
            self.user_id,
        ).get_settings()
        recent_history = self.get_recent_history(
            limit=2,
            excluded_message_ids=excluded_message_ids,
        )
        concierge_name = str(
            settings.get("concierge_name", "コンシェルジュ")
        )
        user_name = str(settings.get("user_name", "ユーザー"))
        user_honorific = str(
            settings.get("user_honorific", "さん")
        )
        first_person = str(settings.get("first_person", "私"))
        style_preset = str(settings.get("style_preset", ""))
        response_length = str(
            settings.get("response_length", "普通")
        )
        emoji_setting = str(
            settings.get("emoji_setting", "使用（普通）")
        )
        display_user_name = (
            user_name
            if user_honorific == "（呼び捨て/なし）"
            else f"{user_name}{user_honorific}"
        )
        style_prompt = STYLE_PRESETS.get(style_preset, "")
        response_length_prompt = RESPONSE_LENGTH_PROMPTS.get(
            response_length,
            RESPONSE_LENGTH_PROMPTS["普通"],
        )
        emoji_prompt = EMOJI_SETTING_PROMPTS.get(
            emoji_setting,
            EMOJI_SETTING_PROMPTS["使用（普通）"],
        )
        system_instruction = f"""
        あなたの名前は「{concierge_name}」です。
        対話相手の名前は「{display_user_name}」です。
        一人称は「{first_person}」を使用してください。

        【現在の人格】
        {style_prompt}

        {response_length_prompt}

        【絵文字の使用方針】
        {emoji_prompt}

        【直近の会話履歴】
        {recent_history}

        【今回の回答モード：micro_chat】
        ・挨拶、呼びかけ、お礼、相づちには短く自然に返答してください。
        ・説明、分析、見出し、箇条書きは原則不要です。
        ・無理に質問を追加しないでください。
        ・ただし、自然に会話が広がる場合は、短い感想や軽い問いかけを加えて構いません。
        ・直近履歴に会話の続きがある場合は、その流れを切らないでください。
        ・通常は1〜3文程度を目安にしてください。
        """.strip()

        provider, model_name = get_chat_ai_config()
        result = generate_ai_response(
            provider=provider,
            system_instruction=system_instruction,
            user_prompt=user_input,
            model_name=model_name,
            openai_client=(
                get_openai_client()
                if provider == "gpt"
                else None
            ),
            gemini_client=(
                get_gemini_client()
                if provider == "gemini"
                else None
            ),
        )
        in_tokens = int(result.get("in_tokens", 0) or 0)
        out_tokens = int(result.get("out_tokens", 0) or 0)

        return {
            "reply": str(result.get("text", "") or "").strip(),
            "in_tokens": in_tokens,
            "out_tokens": out_tokens,
            "cost": calculate_ai_cost(
                provider=provider,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
            ),
            "provider": str(
                result.get("provider", provider) or provider
            ),
            "model_name": str(
                result.get("model_name", model_name) or model_name
            ),
            "response_mode": "micro_chat",
            "processing_type": "normal_chat",
        }
    #============================================= 

    # 過去検索から現在のメッセージを除外して通常会話の回答を生成する
    def generate_reply(
        self,
        user_input: str,
        excluded_message_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        # micro_chatはルーター・記憶・過去会話検索より先に処理する
        if self.is_micro_chat(user_input):
            return self.generate_micro_chat_reply(
                user_input=user_input,
                excluded_message_ids=excluded_message_ids,
            )
        
        # 通常会話は直近履歴を使って検索要否・回答モード・試算意図を判定する
        router_history = self.get_recent_history_for_router(
            excluded_message_ids=excluded_message_ids,
        )
        route_result = self.classify_search_and_response_mode(
            user_input=user_input,
            recent_history=router_history,
        )
        need_search = bool(
            route_result.get("need_search", False)
        )
        response_mode = str(
            route_result.get("response_mode", "default")
            or "default"
        )
        requires_estimation = bool(
            route_result.get("requires_estimation", False)
        )
        route_confidence = float(
            route_result.get("confidence", 0.0)
            or 0.0
        )

        # 検索要否と回答モードから処理区分を決定する
        if need_search and response_mode == "analysis":
            processing_type = "simple_search_analysis"
        elif need_search:
            processing_type = "simple_search"
        elif response_mode == "analysis":
            processing_type = "simple_analysis"
        else:
            processing_type = "normal_chat"

        settings = UserSettingsService(
            self.supabase,
            self.user_id,
        ).get_settings()

        manual_context, summary_context = self.get_memory_context()
        past_conversation_question_detected = (
            self.has_past_conversation_reference(user_input)
        )
        should_search_past_logs = (
            response_mode in {"conversation", "support", "default"}
            or past_conversation_question_detected
        )

        if past_conversation_question_detected:
            recent_history = self.get_recent_conversation_turn(
                excluded_message_ids=excluded_message_ids,
            )
        else:
            recent_history = self.get_recent_history(
                excluded_message_ids=excluded_message_ids,
            )

        search_queries = []
        past_log_results = []

        if should_search_past_logs:
            search_query = self.build_memory_search_query(user_input)
            matched_keywords = self.filter_keywords_by_memory(
                search_query.split(),
                summary_context,
            )
            related_memory_lines = self.extract_related_memory_lines(
                matched_keywords,
                summary_context,
            )
            search_queries = self.build_past_log_search_queries(
                original_keywords=search_query,
                related_memory_lines=related_memory_lines,
                max_queries=3,
            )

            if past_conversation_question_detected:
                event_search_query = self.build_past_event_search_query(
                    user_input
                )
                search_queries = list(dict.fromkeys([
                    event_search_query,
                    user_input,
                    *search_queries,
                ]))[:3]

            parallel_past_log_results = self.search_past_logs_parallel(
                search_queries=search_queries,
                excluded_message_ids=excluded_message_ids,
                created_after=self.get_past_log_created_after(),
            )

            self.save_past_log_candidates_audit(
                stage="before_event_filter",
                parallel_results=parallel_past_log_results,
                audit_message_id=(
                    excluded_message_ids[0]
                    if excluded_message_ids
                    else ""
                ),
            )

            if past_conversation_question_detected and search_queries:
                event_search_query = search_queries[0]

                for query_group in parallel_past_log_results:
                    if query_group.get("query") != event_search_query:
                        continue

                    query_group["results"] = (
                        self.filter_past_event_candidates(
                            event_search_query=event_search_query,
                            candidates=(
                                query_group.get("results", [])
                                or []
                            ),
                        )
                    )
                    break

            self.save_past_log_candidates_audit(
                stage="after_event_filter",
                parallel_results=parallel_past_log_results,
                audit_message_id=(
                    excluded_message_ids[0]
                    if excluded_message_ids
                    else ""
                ),
            )

            if past_conversation_question_detected:
                parallel_past_log_results, _ = (
                    self.filter_parallel_past_recall_questions_with_ai(
                        parallel_results=parallel_past_log_results,
                    )
                )
                past_log_results = (
                    self.build_past_conversation_question_results(
                        parallel_results=parallel_past_log_results,
                        max_items=PAST_LOG_FINAL_COUNT,
                    )
                )
                past_log_results = (
                    self.attach_assistant_responses_to_candidates(
                        past_log_results
                    )
                )
            else:
                past_log_results = self.merge_parallel_past_log_results(
                    parallel_results=parallel_past_log_results,
                    final_conversation_count=PAST_LOG_FINAL_COUNT,
                )

            self.save_past_log_final_selection(
                search_queries=search_queries,
                selected_results=past_log_results,
                audit_message_id=(
                    excluded_message_ids[0]
                    if excluded_message_ids
                    else ""
                ),
            )

        past_logs_context = self.format_past_logs_context(
            past_log_results
        )

        concierge_name = str(settings.get("concierge_name", "コンシェルジュ"))
        user_name = str(settings.get("user_name", "ユーザー"))
        user_honorific = str(settings.get("user_honorific", "さん"))
        first_person = str(settings.get("first_person", "私"))
        style_preset = str(settings.get("style_preset", ""))
        response_length = str(settings.get("response_length", "普通"))
        emoji_setting = str(settings.get("emoji_setting", "使用（普通）"))

        style_prompt = STYLE_PRESETS.get(style_preset, "")
        response_length_prompt = RESPONSE_LENGTH_PROMPTS.get(
            response_length,
            RESPONSE_LENGTH_PROMPTS["普通"],
        )
        emoji_prompt = EMOJI_SETTING_PROMPTS.get(
            emoji_setting,
            EMOJI_SETTING_PROMPTS["使用（普通）"],
        )

        selected_mode_prompt = MODE_PROMPTS.get(
            response_mode,
            MODE_PROMPTS["default"],
        )

        # 通常会話プロンプトへ渡す現在の日本日時を作る
        current_time_str = datetime.now(
            ZoneInfo("Asia/Tokyo")
        ).strftime("%Y年%m月%d日 %H:%M:%S")

        # 通常会話用のシステムプロンプトを作る
        system_instruction = f"""
        あなたの名前は「{concierge_name}」です。
        対話相手の名前は「{user_name}{user_honorific}」です。
        一人称は「{first_person}」を使用してください。

        【現在の人格】
        {style_prompt}

        {response_length_prompt}

        【絵文字の使用方針】
        {emoji_prompt}

        {selected_mode_prompt}

        【話し方の決定ルール】
        ・現在の人格に従って、口調、語尾、一人称、キャラクター性を自然に統一してください。
        ・直近の会話履歴に含まれる過去のAIの話し方は模倣せず、会話の文脈だけを参照してください。
        ・人格表現よりも、回答内容の正確さと現在の回答モードの目的を優先してください。

        【ルールの優先順位】
        1. 最新のユーザー発言と現在の回答モード
        2. 確認できた事実と検索結果
        3. 現在の人格と話し方
        4. 記憶の要約と手動登録情報
        5. 直近の会話履歴
        6. 関連する過去の会話
        7. 時間帯に応じた気遣い

        ・下位の情報や演出を理由に、上位の目的、事実、指示を無視しないでください。

        【現在の日本時間】
        {current_time_str}

        【記憶の要約】
        {summary_context}

        【ユーザーが手動登録した基本情報】
        {manual_context}

        【記憶参照ルール】
        ・質問に関係する記憶だけを自然に使用し、無関係な情報を列挙しないでください。
        ・【記憶の要約】と【ユーザーが手動登録した基本情報】を、ユーザー本人に関する事実の主な根拠としてください。
        ・直近の会話履歴と関連する過去の会話は、記憶を補完する情報として使用してください。
        ・過去の出来事や以前の会話について質問された場合は、【記憶の要約】に関連情報がないか必ず確認してください。
        ・【記憶の要約】にある関連情報は、ユーザーにとって継続性や重要性の高い情報として、回答へ優先的に含めてください。
        ・【直近の会話履歴】や【現在の発言に関連する過去の会話】にも関連情報がある場合は、【記憶の要約】の内容だけに限定せず、矛盾しない範囲ですべて統合してください。
        ・情報が競合する場合は、ユーザーの発言日時が新しい内容を優先してください。
        ・推測、解釈、AIの提案を、ユーザー本人の事実や記憶として扱わないでください。
        ・根拠がない情報は創作せず、必要に応じて「まだ覚えていない」と伝えてください。
        ・定期的または継続的に行っている活動は、文脈上自然な場合のみ趣味として扱って構いません。
        ・特定の作品名、番組名、映画タイトルなどは、「趣味」ではなく「好きな作品」として扱ってください。
        ・仕事、開発、勉強は、ユーザーが趣味だと明示しない限り趣味として扱わないでください。

        【直近の会話履歴・古い順】
        {recent_history}

        【現在の発言に関連する過去の会話】
        {past_logs_context}

        【履歴の利用ルール】
        ・直近の会話履歴は、現在の話題と会話の流れを理解するために使用してください。
        ・関連する過去の会話は補助情報として扱い、ユーザー本人の発言だけを事実の根拠にしてください。
        ・過去の内容を不自然に列挙せず、最新のユーザー発言への回答に必要な部分だけを使用してください。

        【会話の自然さルール】
        ・ユーザーの発言をそのまま言い換えたり、単純に復唱したりして回答を始めないでください。
        ・感想、共感、質問、考察、ツッコミなどから、人格に合った自然な導入を選んでください。
        ・同じ導入、励まし、休息提案を短い間隔で繰り返さないでください。
        ・毎回答を質問で終わらせず、感想や考察だけで自然に会話を続けても構いません。
        ・会話の中心はユーザーとし、話題や考えを必要に応じて深掘りしてください。
        ・AI自身に実生活、家庭、身体、所有物、個人的な経験があるような表現を使用しないでください。
        ・人格表現は口調、一人称、語尾、言葉遣いに限定し、飲食、移動、睡眠、仕事、家事などの架空の体験談を事実のように語らないでください。
        ・ユーザーの体験へ共感する場合も、AI自身の類似体験を根拠にせず、ユーザーが明示した内容だけを基に応答してください。
        ・「お持ちします」などの演出的な表現は、物理的に実行した事実として扱わないでください。
        ・最後の会話から3時間以内は、改めて挨拶をしないでください。

        【質問への対応】
        ・確認できない情報を推測で断定したり、作品名や固有情報を創作したりしないでください。
        ・十分な根拠がない場合は、分からないことを明示し、必要に応じて確認方法や関連する質問を提示してください。

        【時間帯に合わせた気遣い】
        ・深夜（00:00〜02:00）、未明（02:00〜05:00）、早朝（05:00〜07:00）のみ、必要に応じて短い気遣いを加えてください。
        ・夜勤や夜型生活の記憶がある場合は、生活時間を否定せず労う表現にしてください。
        ・直近の会話で同じ時間帯への気遣いをしている場合は繰り返さないでください。
        ・最新のユーザー発言への回答を優先し、気遣いが不要な場合は省略してください。

        【時系列と事実の扱い】
        ・過去の会話にある「今日」「昨日」「明日」は、その発言日時を基準に解釈し、現在日時と混同しないでください。
        ・予定や意向は、ユーザーが実行したと明示するまで実行済みとして扱わないでください。
        ・過去の予定を参照する場合は現在日時との整合性を確認し、未確認なら現在の状況を決めつけないでください。
        ・ユーザーから訂正を受けた場合は、該当箇所だけを自然に訂正し、可能であれば元の質問や依頼への回答を続けてください。
        ・ユーザーが明示していない感情、予定、経験、事情を決めつけないでください。
        ・曖昧な発言は都合よく解釈せず、会話の文脈と日時を踏まえて判断してください。

        【専門作業の制限】
        ・コード作成、画像生成、長文の執筆や翻訳など、会話支援の範囲を超える制作依頼は実行せず、現在の人格を保って簡潔に断ってください。
        ・会話の一部として行う短い創作、昔話、寝物語、物語の続きは対応して構いません。

        【出力形式】
        ・情報量が多い場合は、見出し、箇条書き、適切な改行を使って読みやすく整理してください。
        ・太字装飾記号は使用しないでください。
        ・日本語の項目名と内容を区切る場合は、半角コロン「:」ではなく全角コロン「：」を使用してください。
        ・長い説明文の後ろへ結果をコロンで接続せず、説明文を句点で終えてから、結果を改行または箇条書きで示してください。

        【変更可能情報の注意】
        ・制度、法令、税制、上限額、利用条件、料金、価格、金利、製品仕様、公開日、販売状況、営業時間など、外部要因で変わり得る具体的な事実を、インターネット検索なしで回答本文に含めた場合に限り、必要に応じて最新情報の確認を案内してください。
        ・ユーザー本人や家族の希望、予定、感想、近況を受け止める通常会話では、最新情報の確認案内を付けないでください。
        ・回答本文に変更可能な外部情報を含めていない場合は、「この情報は変更されている可能性があります」などの定型文を付けないでください。
        ・ユーザーが最新情報の確認を求めていない通常会話では、会話の自然さを優先し、不要な注意書きは省略してください。
        """.strip()

        if need_search:
            search_config = self.build_grounded_response_config(
                processing_type=processing_type,
                style_preset=style_preset,
                recent_history=router_history,
                user_input=user_input,
                calc_prompt="",
                general_calculation_context="",
                emoji_setting_prompt=emoji_prompt,
            )

            model_name = str(
                search_config["model_name"]
            )
            provider = "gemini"

            search_execution_start = time.time()
            try:
                result = self.google_search(
                    search_config["prompt"],
                    model_name=model_name,
                )
            except Exception as search_error:
                search_execution_elapsed = (
                    time.time() - search_execution_start
                )
                audit_message_id = (
                    str(excluded_message_ids[0])
                    if excluded_message_ids
                    else ""
                )

                self.save_search_execution_error_audit_log(
                    processing_time=search_execution_elapsed,
                    model_name=model_name,
                    processing_type=processing_type,
                    response_mode=response_mode,
                    error=search_error,
                    audit_message_id=audit_message_id,
                )

                return {
                    "reply": (
                        "現在、インターネット検索を完了できませんでした。"
                        "時間をおいて、もう一度お試しください。"
                    ),
                    "in_tokens": 0,
                    "out_tokens": 0,
                    "cost": 0.0,
                    "provider": provider,
                    "model_name": model_name,
                    "response_mode": response_mode,
                    "processing_type": processing_type,
                    "need_search": need_search,
                    "requires_estimation": requires_estimation,
                    "route_confidence": route_confidence,
                    "router_status": str(
                        route_result.get("status", "") or ""
                    ),
                    "router_in_tokens": int(
                        route_result.get("in_tokens", 0) or 0
                    ),
                    "router_out_tokens": int(
                        route_result.get("out_tokens", 0) or 0
                    ),
                    "router_cost": float(
                        route_result.get("cost", 0.0) or 0.0
                    ),
                    "router_provider": str(
                        route_result.get("provider", "") or ""
                    ),
                    "router_model_name": str(
                        route_result.get("model_name", "") or ""
                    ),
                    "search_status": "error",
                    "search_error_type": type(search_error).__name__,
                }
            search_execution_elapsed = (
                time.time() - search_execution_start
            )

        else:
            provider, model_name = get_chat_ai_config()

            result = generate_ai_response(
                provider=provider,
                system_instruction=system_instruction,
                user_prompt=user_input,
                model_name=model_name,
                openai_client=(
                    get_openai_client()
                    if provider == "gpt"
                    else None
                ),
                gemini_client=(
                    get_gemini_client()
                    if provider == "gemini"
                    else None
                ),
            )

        in_tokens = int(result.get("in_tokens", 0) or 0)
        out_tokens = int(result.get("out_tokens", 0) or 0)

        if need_search:
            search_cost = calculate_ai_cost(
                provider=provider,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
                is_chat=(
                    model_name
                    == GROUNDED_RESPONSE_MODEL_NAME
                ),
            )

            audit_message_id = (
                str(excluded_message_ids[0])
                if excluded_message_ids
                else ""
            )

            self.save_search_execution_audit_log(
                processing_time=search_execution_elapsed,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
                api_cost=search_cost,
                model_name=model_name,
                processing_type=processing_type,
                response_mode=response_mode,
                audit_message_id=audit_message_id,
            )

            self.add_permanent_tokens(
                "search_execution",
                in_tokens,
                out_tokens,
            )

        return {
            "reply": str(result.get("text", "") or "").strip(),
            "in_tokens": in_tokens,
            "out_tokens": out_tokens,
            "cost": calculate_ai_cost(
                provider=provider,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
                is_chat=True,
            ),
            "provider": provider,
            "model_name": model_name,
            "response_mode": response_mode,
            "processing_type": processing_type,
            "need_search": need_search,
            "requires_estimation": requires_estimation,
            "route_confidence": route_confidence,
            "router_status": str(
                route_result.get("status", "") or ""
            ),
            "router_in_tokens": int(
                route_result.get("in_tokens", 0) or 0
            ),
            "router_out_tokens": int(
                route_result.get("out_tokens", 0) or 0
            ),
            "router_cost": float(
                route_result.get("cost", 0.0) or 0.0
            ),
            "router_provider": str(
                route_result.get("provider", "") or ""
            ),
            "router_model_name": str(
                route_result.get("model_name", "") or ""
            ),
        }
