import uuid
from decimal import Decimal, ROUND_HALF_UP
import inspect

from fastapi import APIRouter, Depends, HTTPException

from backend.app.config import get_background_ai_config
from backend.app.schemas.calculations import (
    RealEstateExtractRequest,
    RealEstateExtractResponse,
    RealEstateCalculateFromTextRequest,
    RealEstateCalculateFromTextResponse,
    RealEstateConversationTurnSaveRequest,
    RealEstateConversationTurnSaveResponse,
)
from backend.app.schemas.common import ErrorResponse
from backend.app.services.ai_clients import (
    get_gemini_client,
    get_openai_client,
)
from backend.app.services.ai_service import (
    calculate_ai_cost,
    generate_ai_response,
)
from backend.app.services.real_estate_extractor import (
    extract_real_estate_sale_parameters,
)
from backend.app.calculations.general import (
    calculate_building_depreciation,
    calculate_real_estate_sale,
)
from backend.app.calculations.display import make_json_safe
from backend.app.services.real_estate_normalizer import (
    extract_explicit_real_estate_amounts,
    extract_simple_real_estate_amount_update,
    get_real_estate_sale_missing_fields,
    normalize_real_estate_sale_arguments,
)
from backend.app.services.auth_service import (
    AuthenticatedUser,
    get_authenticated_user,
)
from backend.app.services.normal_chat_service import NormalChatService


router = APIRouter(prefix="/real-estate", tags=["real-estate"])

MISSING_FIELD_LABELS = {
    "owner_type": "売却者が個人か法人か",
    "sale_price": "売却予定額または売却額",
    "holding_period_type": "取得日と売却日、または長期・短期の区分",
    "loan_balance": "ローン残債（無ければ0円）",
    "land_acquisition_cost": "土地の取得価額（土地がない場合は0円）",
    "building_acquisition_cost": "建物の取得価額（建物がない場合は0円）",
    "acquisition_related_costs": "購入時諸費用",
    "property_usage": "建物の利用区分",
    "building_structure": "建物構造",
    "building_acquisition_type": "建物を新築または中古で取得したか",
    "building_useful_life": "申告で使用している建物の耐用年数",
    "building_acquisition_date": "建物取得年月"
}

BUILDING_TAX_BASIS_WARNING_THRESHOLD = Decimal("1000000")

def to_decimal(value) -> Decimal:
    if value is None or value == "":
        return Decimal("0")

    if isinstance(value, Decimal):
        return value

    return Decimal(str(value))


def round_yen(value: Decimal) -> int:
    return int(
        value.quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )
    )

def build_follow_up_message(missing_fields: list[str]) -> str | None:
    labels = [
        MISSING_FIELD_LABELS.get(field, field)
        for field in missing_fields
    ]
    if not labels:
        return None

    lines = ["以下の確認が必要な項目について教えてください。"]
    lines.extend(f"・{label}" for label in labels)
    return "\n".join(lines)
# ======================================================

# 仲介手数料を自動計算に戻す判定関数
def should_reset_brokerage_fee(user_input: str) -> bool:
    text = (
        str(user_input or "")
        .replace(" ", "")
        .replace("　", "")
    )

    return (
        "仲介手数料" in text
        and any(
            keyword in text
            for keyword in (
                "自動",
                "計算",
                "お任せ",
                "元に戻",
            )
        )
    )
# ======================================================

# 計算結果から日本語メッセージを作る関数
def build_result_message(result: dict) -> str:
    owner_type = str(result.get("owner_type", "") or "")
    holding_type = str(result.get("holding_type", "") or "")
    brokerage_fee_method = str(result.get("brokerage_fee_method", "") or "")

    sale_price = int(result.get("sale_price", 0) or 0)
    loan_balance = int(result.get("loan_balance", 0) or 0)
    land_acquisition_cost = int(result.get("land_acquisition_cost", 0) or 0)
    building_acquisition_cost = int(result.get("building_acquisition_cost", 0) or 0)
    building_tax_basis = int(result.get("building_tax_basis", 0) or 0)
    acquisition_related_costs = int(result.get("acquisition_related_costs", 0) or 0)
    applied_acquisition_basis = int(result.get("applied_acquisition_basis", 0) or 0)
    brokerage_fee = int(result.get("brokerage_fee", 0) or 0)
    transfer_expenses = int(result.get("transfer_expenses", 0) or 0)
    other_cash_expenses = int(result.get("other_cash_expenses", 0) or 0)
    special_deduction = int(result.get("special_deduction", 0) or 0)
    taxable_gain = int(result.get("taxable_gain", 0) or 0)
    cash_before_tax = int(result.get("cash_before_tax", 0) or 0)

    estimated_tax_value = result.get("estimated_tax")
    estimated_tax = int(estimated_tax_value) if estimated_tax_value is not None else None
    cash_after_tax_value = result.get("cash_after_tax")
    cash_after_tax = int(cash_after_tax_value) if cash_after_tax_value is not None else None

    tax_rate = result.get("tax_rate")
    tax_calculation_status = str(result.get("tax_calculation_status", "") or "")
    building_tax_basis_source = str(result.get("building_tax_basis_source", "") or "")
    property_usage = str(result.get("property_usage", "") or "")
    building_structure = str(result.get("building_structure", "") or "")
    building_acquisition_type = str(result.get("building_acquisition_type", "") or "")
    building_useful_life = result.get("building_useful_life")
    acquisition_date = str(result.get("acquisition_date", "") or "")
    building_acquisition_date = str(result.get("building_acquisition_date", "") or "")

    ownership_label = {
        "individual": "個人",
        "corporate": "法人",
    }.get(owner_type, owner_type)

    holding_label = {
        "long_term": "長期譲渡所得",
        "short_term": "短期譲渡所得",
    }.get(holding_type, holding_type)

    usage_label = {
        "owner_occupied": "非業務用（自宅・別荘など）",
        "investment": "業務用（賃貸・事業用など）",
    }.get(property_usage, property_usage)

    structure_label = {
        "wood": "木造",
        "light_steel": "軽量鉄骨造",
        "steel": "重量鉄骨造",
        "rc": "RC造",
        "src": "SRC造",
    }.get(building_structure, building_structure)

    acquisition_type_label = {
        "new": "新築",
        "used": "中古",
    }.get(building_acquisition_type, building_acquisition_type)

    estimated_tax_text = f"{estimated_tax:,}円" if estimated_tax is not None else "未計算"
    cash_after_tax_text = f"{cash_after_tax:,}円" if cash_after_tax is not None else "未計算"

    lines = [
        "計算結果は以下になりました。",
        "",
        "【主な適用条件】"
    ]

    if ownership_label:
        lines.append(f"・所有者区分：{ownership_label}")

    if usage_label:
        lines.append(f"・建物の利用区分：{usage_label}")

    if owner_type == "individual" and holding_label:
        lines.append(f"・保有期間：{holding_label}")

    if acquisition_date:
        lines.append(f"・取得日：{acquisition_date}")

    if building_acquisition_date and building_acquisition_date != acquisition_date:
        lines.append(f"・建物取得年月：{building_acquisition_date}")
    elif building_acquisition_date:
        if owner_type == "individual":
            lines.append("　（保有期間判定と建物の減価償却計算に使用）")
        else:
            lines.append("　（建物の減価償却計算に使用）")

    if structure_label:
        lines.append(f"・建物構造：{structure_label}")

    if acquisition_type_label:
        lines.append(f"・建物の取得区分：{acquisition_type_label}")

    if building_useful_life is not None:
        lines.append(f"・建物の耐用年数：{int(building_useful_life)}年")
    
    lines.append(f"・売却価格：{sale_price:,}円")
    lines.append(f"・ローン残債：{loan_balance:,}円")

    lines.extend(["【取得費への反映】",
        f"・土地取得価額：{land_acquisition_cost:,}円",
        f"・建物取得価額：{building_acquisition_cost:,}円",
        f"・建物未償却残高：{building_tax_basis:,}円",
        f"・購入時諸費用：{acquisition_related_costs:,}円",
        f"・計算採用取得費：{applied_acquisition_basis:,}円",
    ])

    if building_tax_basis_source == "calculated":
        lines.append("　（建物取得価額から減価償却を自動計算し、取得費へ反映）")
    elif building_tax_basis_source == "user_provided":
        lines.append("　（入力された建物未償却残高を取得費へ反映）")

    if transfer_expenses > 0:
        lines.append(f"・譲渡費用：{transfer_expenses:,}円")

    if other_cash_expenses > 0:
        lines.append(f"・その他の現金支出：{other_cash_expenses:,}円")

    if special_deduction > 0:
        lines.append(f"・適用した特別控除：{special_deduction:,}円")

    lines.append(f"・売却時仲介手数料：{brokerage_fee:,}円")

    if brokerage_fee_method == "statutory_max_estimate":
        lines.append(
            f"　（仲介手数料は法定上限額で自動計算："
            f"（{sale_price:,}円 × 3% ＋ 60,000円）× 1.1 ＝ {brokerage_fee:,}円）"
        )
    elif brokerage_fee_method == "specified":
        lines.append("　（入力された仲介手数料を使用）")

    lines.extend(["【税額】",
        f"・課税譲渡所得：{taxable_gain:,}円",
    ])

    if owner_type == "corporate" and tax_rate is not None:
        tax_rate_percent = float(tax_rate) * 100
        lines.append(
            f"・概算税額：{estimated_tax_text}"
            f"（概算実効税率{tax_rate_percent:g}%で計算）"
        )
    else:
        lines.append(f"・概算税額：{estimated_tax_text}")

    if tax_calculation_status == "corporate_tax_not_calculated":
        lines.append(
            "　（法人の概算実効税率を入力すると、"
            "概算税額と税引後手残りを計算できます）"
        )

    lines.extend(["【最終手残り】",
        f"・税引前手残り：{cash_before_tax:,}円",
        f"・税引後手残り：{cash_after_tax_text}",
        "",
        "この結果は入力条件に基づく概算です。実際の申告税額を確定するものではありません。",
    ])

    return "\n".join(lines)
# ======================================================

def generate_backend_ai_response(**kwargs):
    provider = str(kwargs.get("provider", "")).lower()
    return generate_ai_response(
        **kwargs,
        openai_client=(
            get_openai_client()
            if provider == "gpt"
            else None
        ),
        gemini_client=(
            get_gemini_client()
            if provider == "gemini"
            else None
        )
    )
# ======================================================

# 不動産売却計算の途中会話を履歴へ保存する
@router.post(
    "/conversation-turn",
    response_model=RealEstateConversationTurnSaveResponse,
)
def save_real_estate_conversation_turn(
    request: RealEstateConversationTurnSaveRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    user_content = str(request.user_content or "").strip()
    assistant_content = str(request.assistant_content or "").strip()

    if not user_content or not assistant_content:
        raise HTTPException(
            status_code=400,
            detail="保存する会話内容を確認できませんでした",
        )

    message_id = (
        str(request.message_id or "").strip()
        or str(uuid.uuid4())
    )
    service = NormalChatService(
        user.supabase,
        user.legacy_user_id,
    )
    service.save_message(
        role="user",
        content=user_content,
        message_id=message_id,
        response_mode="analysis",
        processing_type="real_estate_calculation",
    )
    service.save_message(
        role="assistant",
        content=assistant_content,
        message_id=message_id,
        response_mode="analysis",
        processing_type="real_estate_calculation",
    )

    return {
        "status": "saved",
        "message_id": message_id,
    }
# ======================================================

@router.post(
    "/extract",
    response_model=RealEstateExtractResponse,
    responses={
        400: {
            "model": ErrorResponse,
            "description": "入力または抽出処理が不正な場合"
        },
        503: {
            "model": ErrorResponse,
            "description": "AIサービスを利用できない場合"
        }
    }
)
def extract_real_estate(
    request: RealEstateExtractRequest
):
    try:
        provider, model_name = get_background_ai_config()

        result = extract_real_estate_sale_parameters(
            user_input=request.user_input,
            recent_history=request.recent_history,
            calculation_pending=request.calculation_pending,
            generate_response=generate_backend_ai_response,
            calculate_cost=calculate_ai_cost,
            provider=provider,
            model_name=model_name
        )

        if result.get("extraction_status") == "extraction_error":
            raise HTTPException(
                status_code=503,
                detail="不動産売却条件を抽出できませんでした"
            )

        result.pop("error", None)

        return {
            "status": "success",
            "extraction_type": "real_estate_sale",
            "result": result
        }

    except HTTPException:
        raise

    except RuntimeError as error:
        raise HTTPException(
            status_code=503,
            detail=str(error)
        ) from error

    except (TypeError, ValueError) as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error
# ======================================================

@router.post(
    "/calculate-from-text",
    response_model=RealEstateCalculateFromTextResponse,
    responses={
        400: {"model": ErrorResponse, "description": "入力条件が不正な場合"},
        503: {"model": ErrorResponse, "description": "AIサービスを利用できない場合"}
    }
)
def calculate_real_estate_from_text(
    request: RealEstateCalculateFromTextRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    try:
        service = NormalChatService(user.supabase, user.legacy_user_id)
        message_id = str(request.message_id or "").strip() or str(uuid.uuid4())
        user_input = str(request.user_input or "").strip()
        history_user_content = str(
            request.history_user_content or user_input
        ).strip()
        leading_assistant_content = str(
            request.leading_assistant_content or ""
        ).strip()

        provider, model_name = get_background_ai_config()
        extracted = extract_real_estate_sale_parameters(
            user_input=request.user_input,
            recent_history=request.recent_history,
            calculation_pending=request.calculation_pending,
            generate_response=generate_backend_ai_response,
            calculate_cost=calculate_ai_cost,
            provider=provider,
            model_name=model_name
        )

        if extracted.get("extraction_status") == "extraction_error":
            raise HTTPException(
                status_code=503,
                detail="不動産売却条件を抽出できませんでした"
            )

        in_tokens = int(extracted.get("in_tokens", 0) or 0)
        out_tokens = int(extracted.get("out_tokens", 0) or 0)
        cost = float(extracted.get("cost", 0) or 0)

        if not extracted.get("should_calculate", False):
            return {
                "status": "not_applicable",
                "extraction_type": "real_estate_sale",
                "arguments": {},
                "missing_fields": [],
                "missing_field_labels": [],
                "follow_up_message": None,
                "result_message": None,
                "result": None,
                "in_tokens": in_tokens,
                "out_tokens": out_tokens,
                "cost": cost
            }
        
        previous_owner_type = (request.previous_arguments or {}).get("owner_type")

        merged = dict(request.previous_arguments or {})
        merged.update({
            key: value
            for key, value in extracted.get("arguments", {}).items()
            if value is not None and value != ""
        })
        explicit_amounts = extract_explicit_real_estate_amounts(
            request.user_input
        )
        merged.update(explicit_amounts)

        if "loan_balance" in explicit_amounts:
            merged["loan_balance_confirmed"] = True

        for field in (
            "land_acquisition_cost",
            "building_acquisition_cost",
            "acquisition_related_costs",
        ):
            if field in explicit_amounts:
                merged[f"{field}_confirmed"] = True

        if request.calculation_pending:
            simple_update = extract_simple_real_estate_amount_update(
                request.user_input
            )
            merged.update(simple_update)
        
        if should_reset_brokerage_fee(request.user_input):
            merged.pop("brokerage_fee", None)
        
        current_owner_type = merged.get("owner_type")

        if (
            current_owner_type == "corporate"
            and previous_owner_type != "corporate"
        ):
            merged["property_usage"] = "investment"
            merged["special_deduction"] = 0
            merged.pop("special_deduction_confirmed", None)
            merged.pop("holding_period_type", None)

        elif (
            current_owner_type == "individual"
            and previous_owner_type == "corporate"
        ):
            merged.pop("corporate_effective_tax_rate", None)

        if merged.get("property_usage") == "owner_occupied":
            merged["owner_type"] = "individual"
        
        if (
            merged.get("building_acquisition_cost") is not None
            and merged.get("total_acquisition_cost") in {None, "", 0, "0"}
        ):
            merged["total_acquisition_cost"] = 0
        if (
            merged.get("building_acquisition_date")
            and not merged.get("acquisition_date")
        ):
            merged["acquisition_date"] = merged["building_acquisition_date"]

        if (
            merged.get("acquisition_date")
            and not merged.get("building_acquisition_date")
        ):
            merged["building_acquisition_date"] = merged["acquisition_date"]

        arguments = normalize_real_estate_sale_arguments(
            merged,
            apply_defaults=False
        )
        missing_fields = get_real_estate_sale_missing_fields(arguments)

        if missing_fields:
            missing_field_labels = [
                MISSING_FIELD_LABELS.get(field, field)
                for field in missing_fields
            ]

            follow_up_message = build_follow_up_message(missing_fields)
            if leading_assistant_content and follow_up_message:
                follow_up_message = (
                    f"{leading_assistant_content}\n\n"
                    f"{follow_up_message}"
                )

            return {
                "status": "missing_fields",
                "extraction_type": "real_estate_sale",
                "arguments": arguments,
                "missing_fields": missing_fields,
                "missing_field_labels": missing_field_labels,
                "follow_up_message": follow_up_message,
                "result_message": None,
                "result": None,
                "in_tokens": in_tokens,
                "out_tokens": out_tokens,
                "cost": cost
            }

        calculation_arguments = normalize_real_estate_sale_arguments(
            arguments,
            apply_defaults=True,
        )

        input_building_tax_basis = calculation_arguments.get(
            "building_tax_basis"
        )
        building_acquisition_cost = calculation_arguments.get(
            "building_acquisition_cost"
        )
        building_structure = calculation_arguments.get(
            "building_structure"
        )
        building_acquisition_date = calculation_arguments.get(
            "building_acquisition_date"
        )
        property_usage = calculation_arguments.get(
            "property_usage"
        )
        building_acquisition_type = calculation_arguments.get(
            "building_acquisition_type"
        )
        building_useful_life = calculation_arguments.get(
            "building_useful_life"
        )

        theoretical_building_tax_basis = None
        building_tax_basis_difference = None
        building_tax_basis_warning = False
        depreciation_result = None

        can_calculate_building_depreciation = (
            building_acquisition_cost is not None
            and to_decimal(building_acquisition_cost) > Decimal("0")
            and bool(building_structure)
            and bool(building_acquisition_date)
            and property_usage in {
                "owner_occupied",
                "investment",
            }
            and building_acquisition_type in {
                "new",
                "used",
            }
            and (
                building_acquisition_type == "new"
                or building_useful_life is not None
            )
        )

        if can_calculate_building_depreciation:
            depreciation_result = calculate_building_depreciation(
                building_original_cost=building_acquisition_cost,
                building_structure=building_structure,
                building_acquisition_date=building_acquisition_date,
                property_usage=property_usage,
                building_useful_life=(
                    building_useful_life
                    if building_acquisition_type == "used"
                    else None
                ),
            )

            theoretical_building_tax_basis = int(
                depreciation_result.get(
                    "building_tax_basis",
                    0,
                )
                or 0
            )

            if input_building_tax_basis is None:
                calculation_arguments["building_tax_basis"] = (
                    theoretical_building_tax_basis
                )
                calculation_arguments["accumulated_depreciation"] = (
                    depreciation_result.get(
                        "accumulated_depreciation",
                        0,
                    )
                )
            else:
                building_tax_basis_difference = abs(
                    to_decimal(input_building_tax_basis)
                    - to_decimal(theoretical_building_tax_basis)
                )

                building_tax_basis_warning = (
                    building_tax_basis_difference
                    > BUILDING_TAX_BASIS_WARNING_THRESHOLD
                )

        allowed_parameters = inspect.signature(
            calculate_real_estate_sale
        ).parameters

        calculation_function_arguments = {
            key: value
            for key, value in calculation_arguments.items()
            if (
                key in allowed_parameters
                and value is not None
            )
        }

        result = calculate_real_estate_sale(
            **calculation_function_arguments
        )

        result_condition_fields = {
            "property_usage",
            "building_structure",
            "building_acquisition_type",
            "building_useful_life",
            "acquisition_date",
            "building_acquisition_date",
            "sale_date",
            "use_deemed_acquisition_cost",
            "deemed_acquisition_cost_rate",
        }

        for field_name in result_condition_fields:
            field_value = calculation_arguments.get(field_name)

            if field_value is not None:
                result[field_name] = field_value

        result["building_tax_basis_source"] = (
            "user_provided"
            if input_building_tax_basis is not None
            else "calculated"
        )

        result["theoretical_building_tax_basis"] = (
            theoretical_building_tax_basis
        )

        result["building_tax_basis_difference"] = (
            round_yen(building_tax_basis_difference)
            if building_tax_basis_difference is not None
            else None
        )

        result["building_tax_basis_warning"] = (
            building_tax_basis_warning
        )

        result_message = build_result_message(result)
        if leading_assistant_content and result_message:
            result_message = f"{leading_assistant_content}\n\n{result_message}"
        safe_result = make_json_safe(result)
        calculation_result = {
            "status": "success",
            "calculation_type": "real_estate_sale",
            "result": safe_result,
            "case_id": request.case_id,
            "case_name": str(request.case_name or "").strip(),
        }

        service.save_message(
            role="user",
            content=history_user_content,
            message_id=message_id,
            response_mode="analysis",
            processing_type="real_estate_calculation",
        )
        service.save_message(
            role="assistant",
            content=result_message,
            message_id=message_id,
            response_mode="analysis",
            processing_type="real_estate_calculation",
            general_calculation_result=calculation_result,
        )

        return {
            "status": "success",
            "extraction_type": "real_estate_sale",
            "arguments": arguments,
            "missing_fields": [],
            "missing_field_labels": [],
            "follow_up_message": None,
            "result_message": result_message,
            "result": safe_result,
            "in_tokens": in_tokens,
            "out_tokens": out_tokens,
            "cost": cost
        }

    except HTTPException:
        raise
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
# ======================================================
