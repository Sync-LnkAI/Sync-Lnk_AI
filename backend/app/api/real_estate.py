from decimal import Decimal, ROUND_HALF_UP
import inspect

from fastapi import APIRouter, HTTPException

from backend.app.config import get_background_ai_config
from backend.app.schemas.calculations import (
    RealEstateExtractRequest,
    RealEstateExtractResponse,
    RealEstateCalculateFromTextRequest,
    RealEstateCalculateFromTextResponse,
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
from backend.app.services.real_estate_normalizer import (
    extract_explicit_real_estate_amounts,
    extract_simple_real_estate_amount_update,
    get_real_estate_sale_missing_fields,
    normalize_real_estate_sale_arguments,
)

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

# 計算結果から日本語メッセージを作る関数
def build_result_message(result: dict) -> str:
    holding_label = (
        "長期譲渡所得"
        if result.get("holding_type") == "long_term"
        else "短期譲渡所得"
    )

    lines = [
        "計算結果は以下になりました。",
        "",
        f"・保有期間：{holding_label}",
        f"・売却価格：{result['sale_price']:,}円",
        f"・土地取得価額：{result['land_acquisition_cost']:,}円",
        f"・建物取得価額：{result['building_acquisition_cost']:,}円",
        f"・建物未償却残高：{result['building_tax_basis']:,}円",
        f"・購入時諸費用：{result['acquisition_related_costs']:,}円",
        f"・計算採用取得費：{result['applied_acquisition_basis']:,}円",
        f"・売却時仲介手数料：{result['brokerage_fee']:,}円",
        f"・課税譲渡所得：{result['taxable_gain']:,}円",
        f"・概算税額：{result['estimated_tax']:,}円",
        f"・税引前手残り：{result['cash_before_tax']:,}円",
        f"・税引後手残り：{result['cash_after_tax']:,}円",
        "",
        "この結果は入力条件に基づく概算です。"
    ]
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

@router.post(
    "/calculate-from-text",
    response_model=RealEstateCalculateFromTextResponse,
    responses={
        400: {"model": ErrorResponse, "description": "入力条件が不正な場合"},
        503: {"model": ErrorResponse, "description": "AIサービスを利用できない場合"}
    }
)
def calculate_real_estate_from_text(
    request: RealEstateCalculateFromTextRequest
):
    try:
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

            return {
                "status": "missing_fields",
                "extraction_type": "real_estate_sale",
                "arguments": arguments,
                "missing_fields": missing_fields,
                "missing_field_labels": missing_field_labels,
                "follow_up_message": build_follow_up_message(missing_fields),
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

        return {
            "status": "success",
            "extraction_type": "real_estate_sale",
            "arguments": arguments,
            "missing_fields": [],
            "missing_field_labels": [],
            "follow_up_message": None,
            "result_message": build_result_message(result),
            "result": result,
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
