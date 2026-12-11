import unicodedata
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from backend.app.calculations.general import to_decimal

# 計算タイプ別の金額項目を定義する
GENERAL_CALCULATION_MONEY_FIELDS = {
    "compound_interest": {"principal", "final_amount", "profit"},
    "recurring_investment": {
        "initial_principal",
        "contribution_amount",
        "total_contributions",
        "final_amount",
        "profit",
    },
    "loan_payment": {
        "principal",
        "bonus_payment",
        "payment_amount",
        "total_payment",
        "total_interest",
    },
    "simple_interest": {"principal", "interest", "final_amount"},
    "percentage_calculation": {"result"},
    "fire_insurance_refund": {"paid_premium", "refund_amount"},
}

# 通常回答で0円なら省略できる補助条件を定義する
GENERAL_CALCULATION_OPTIONAL_ZERO_FIELDS = {
    "recurring_investment": {"initial_principal"},
    "loan_payment": {"bonus_payment"},
}

# 計算タイプ別の回答ルールを定義する
GENERAL_CALCULATION_ANSWER_RULES = {
    "compound_interest": """
・compounding_per_year_defaultedがtrueの場合だけ、
「複利回数の指定がないため、年1回複利として計算しました」と結果の前に明記してください。
・compounding_per_year_defaultedがfalseの場合は、複利回数の補完について言及しないでください。
・final_amount_displayがある場合は、「運用後の合計額」として必ず表示してください。
・profit_displayがある場合は、「運用益」として表示してください。
・運用後の金額を尋ねる質問では、運用益だけを表示せず、「運用後の合計額」を先に表示してください。
""".strip(),
    "recurring_investment": """
・compounding_per_yearとcontribution_timingを補った場合は、
contributions_per_year、compounding_per_year、
contribution_timingを基に自然な頻度表現へ変換してください。
・compounding_per_yearとcontribution_timingの両方を補い、
contributions_per_yearとcompounding_per_yearが12、
contribution_timingがendの場合は、
「想定年利を月次利率に換算し、月末積立として試算しました」と説明してください。
・内部値の「12回」「end」「期末積立」をそのまま表示せず、「月次利率へ換算」「月末積立」など、
計算方法が正確に伝わる表現を使用してください。
""".strip(),
    "fire_insurance_refund": """
・未経過期間による単純按分の概算であることを明記してください。
・保険会社所定の短期率、手数料、契約条件などは考慮していないことを簡潔に説明してください。
・正確な返戻額は、保険会社または代理店への確認が必要であることを案内してください。
・結果を、実際に支払われる返戻金として断定してはいけません。
・cancellation_date_defaultedがtrueの場合は、解約日の「日」が指定されていないため、
cancellation_dateを仮の解約日として計算したことを結果の前に明記してください。
・cancellation_date_defaultedがfalseの場合は、解約日の補完について言及しないでください。
""".strip(),
}


# 金額を1円単位で四捨五入する
def round_yen(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# 表示用数値を種類別に正規化する
def normalize_calculation_display_value(
    value: Any,
    value_type: str = "number",
) -> Any:
    if value is None or isinstance(value, bool):
        return value

    try:
        decimal_value = to_decimal(value)
    except (ValueError, TypeError, InvalidOperation):
        return value

    normalized_type = str(value_type or "number").strip().lower()

    if normalized_type == "money":
        return round_yen(decimal_value)

    if normalized_type == "percentage":
        decimal_value = decimal_value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
    elif normalized_type == "count":
        decimal_value = decimal_value.quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP,
        )

    if decimal_value == decimal_value.to_integral_value():
        return int(decimal_value)

    return float(decimal_value)
#===============================================

# DecimalをJSONへ保存できる値へ再帰的に変換する
def make_json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: make_json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [make_json_safe(item) for item in value]
    return value
#===============================================

# ユーザー入力から金額の表示形式を判定する
def detect_money_display_style(
    user_input: str,
    fallback_style: str = "yen",
) -> str:
    valid_styles = {"yen", "man_yen", "japanese_grouped"}
    normalized_input = unicodedata.normalize("NFKC", str(user_input or ""))
    normalized_fallback = str(fallback_style or "yen").strip().lower()

    if "億" in normalized_input:
        return "japanese_grouped"
    if "万" in normalized_input:
        return "man_yen"
    if "円" in normalized_input:
        return "yen"
    if normalized_fallback in valid_styles:
        return normalized_fallback

    return "yen"
#===============================================

# 円の整数値を表示形式に応じて変換する
def format_yen_for_display(value: Any, display_style: str = "yen") -> str:
    amount = round_yen(Decimal(str(value)))
    sign = "-" if amount < 0 else ""
    amount = abs(amount)

    if display_style == "yen":
        return f"{sign}{amount:,}円"

    oku, remainder = divmod(amount, 100000000)
    man, yen = divmod(remainder, 10000)
    parts = []

    if oku:
        parts.append(f"{oku:,}億")
    if man:
        parts.append(f"{man:,}万")
    if yen or not parts:
        parts.append(f"{yen:,}円")
    else:
        parts[-1] += "円"

    return sign + "".join(parts)
#===============================================

# 汎用計算結果を回答生成用の表示データへ圧縮する
def compress_general_calculation_results(
    execution_result: dict,
    detail_level: str = "simple",
    money_display_style: str = "yen",
) -> list:
    calculation_type = str(
        execution_result.get("calculation_type", "") or ""
    ).strip().lower()
    results = execution_result.get("results", [])

    if not isinstance(results, list):
        return []

    normalized_detail_level = str(
        detail_level or "simple"
    ).strip().lower()

    if normalized_detail_level not in {"simple", "detailed"}:
        normalized_detail_level = "simple"

    compressed_results = []

    for item in results:
        if not isinstance(item, dict):
            continue

        case_name = str(
            item.get("case_name", "基本ケース") or "基本ケース"
        ).strip()
        parameters = item.get("parameters", {})
        result = item.get("result", {})

        if not isinstance(parameters, dict):
            parameters = {}
        if not isinstance(result, dict):
            result = {}

        compressed_item = {}

        if len(results) > 1 and case_name != "基本ケース":
            compressed_item["case_name"] = case_name

        inherited_fields = item.get("inherited_fields", [])
        if isinstance(inherited_fields, list) and inherited_fields:
            compressed_item["inherited_fields"] = inherited_fields

        defaulted_fields = item.get("defaulted_fields", [])
        if isinstance(defaulted_fields, list) and defaulted_fields:
            compressed_item["defaulted_fields"] = defaulted_fields

        if calculation_type == "compound_interest":
            compressed_item.update({
                "principal": normalize_calculation_display_value(
                    parameters.get("principal"),
                    "money",
                ),
                "annual_rate": normalize_calculation_display_value(
                    to_decimal(parameters.get("annual_rate")) * Decimal("100"),
                    "percentage",
                ) if parameters.get("annual_rate") is not None else None,
                "years": parameters.get("years"),
                "compounding_per_year": normalize_calculation_display_value(
                    parameters.get("compounding_per_year"),
                    "count",
                ),
                "compounding_per_year_defaulted": bool(
                    item.get("compounding_per_year_defaulted", False)
                ),
                "final_amount": normalize_calculation_display_value(
                    result.get("final_amount"),
                    "money",
                ),
                "profit": normalize_calculation_display_value(
                    result.get("profit"),
                    "money",
                ),
            })

            if normalized_detail_level == "detailed":
                compressed_item.update({
                    "period_count": normalize_calculation_display_value(
                        result.get("period_count"),
                        "count",
                    ),
                })

        elif calculation_type == "recurring_investment":
            compressed_item.update({
                "contribution_amount": normalize_calculation_display_value(
                    parameters.get("contribution_amount"),
                    "money",
                ),
                "contributions_per_year":
                    normalize_calculation_display_value(
                        parameters.get("contributions_per_year"),
                        "count",
                    ),
                "annual_rate": normalize_calculation_display_value(
                    to_decimal(parameters.get("annual_rate")) * Decimal("100"),
                    "percentage",
                ) if parameters.get("annual_rate") is not None else None,
                "years": parameters.get("years"),
                "compounding_per_year":
                    normalize_calculation_display_value(
                        parameters.get("compounding_per_year"),
                        "count",
                    ),
                "contribution_timing":
                    parameters.get("contribution_timing"),
                "total_contributions":
                    normalize_calculation_display_value(
                        result.get("total_contributions"),
                        "money",
                    ),
                "final_amount": normalize_calculation_display_value(
                    result.get("final_amount"),
                    "money",
                ),
                "profit": normalize_calculation_display_value(
                    result.get("profit"),
                    "money",
                ),
            })

            if normalized_detail_level == "detailed":
                compressed_item.update({
                    "initial_principal":
                        normalize_calculation_display_value(
                            parameters.get("initial_principal"),
                            "money",
                        ),
                    "contribution_count":
                        normalize_calculation_display_value(
                            result.get("contribution_count"),
                            "count",
                        ),
                })

        elif calculation_type == "loan_payment":
            compressed_item.update({
                "principal": normalize_calculation_display_value(
                    parameters.get("principal"),
                    "money",
                ),
                "annual_rate": normalize_calculation_display_value(
                    to_decimal(parameters.get("annual_rate")) * Decimal("100"),
                    "percentage",
                ) if parameters.get("annual_rate") is not None else None,
                "years": parameters.get("years"),
                "payments_per_year": normalize_calculation_display_value(
                    parameters.get("payments_per_year"),
                    "count",
                ),
                "repayment_method": parameters.get("repayment_method"),
                "bonus_payment": normalize_calculation_display_value(
                    parameters.get("bonus_payment"),
                    "money",
                ),
                "payment_count": normalize_calculation_display_value(
                    result.get("payment_count"),
                    "count",
                ),
                "payment_amount": normalize_calculation_display_value(
                    result.get("payment_amount"),
                    "money",
                ),
                "total_payment": normalize_calculation_display_value(
                    result.get("total_payment"),
                    "money",
                ),
                "total_interest": normalize_calculation_display_value(
                    result.get("total_interest"),
                    "money",
                ),
            })

        elif calculation_type == "simple_interest":
            compressed_item.update({
                "principal": normalize_calculation_display_value(
                    parameters.get("principal"),
                    "money",
                ),
                "annual_rate": normalize_calculation_display_value(
                    to_decimal(parameters.get("annual_rate")) * Decimal("100"),
                    "percentage",
                ) if parameters.get("annual_rate") is not None else None,
                "years": parameters.get("years"),
                "interest": normalize_calculation_display_value(
                    result.get("interest"),
                    "money",
                ),
                "final_amount": normalize_calculation_display_value(
                    result.get("final_amount"),
                    "money",
                ),
            })

        elif calculation_type == "percentage_calculation":
            calculation_mode = str(
                parameters.get("calculation_mode", "") or ""
            ).strip().lower()
            result_type = result.get("result_type")
            result_value = (
                result.get("result_percent")
                if result_type == "rate"
                else result.get("result")
            )
            result_labels = {
                "percentage_of_value": "割合分の値",
                "ratio": "割合",
                "difference": "差額",
                "discounted_value": "割引後の値",
                "increased_value": "増加後の値",
            }
            result_label = result_labels.get(
                calculation_mode,
                "計算結果",
            )

            if (
                calculation_mode == "percentage_change"
                and isinstance(result_value, (int, float))
            ):
                if result_value > 0:
                    result_label = "増加率"
                elif result_value < 0:
                    result_label = "減少率"
                else:
                    result_label = "変化率"

                result_value = abs(result_value)

            if result_type == "rate" and isinstance(
                result_value,
                (int, float),
            ):
                rounded_result = Decimal(str(result_value)).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )
                result_value = (
                    int(rounded_result)
                    if rounded_result == rounded_result.to_integral_value()
                    else float(rounded_result)
                )

            compressed_item.update({
                "calculation_mode": calculation_mode,
                "result_type": result_type,
                "result_label": result_label,
                "result": result_value,
            })

            if result_type == "rate" and result_value is not None:
                compressed_item["result_display"] = f"{result_value}%"
                compressed_item.pop("result", None)
            elif result_type == "value" and result_value is not None:
                compressed_item["result_display"] = format_yen_for_display(
                    result_value,
                    money_display_style,
                )
                compressed_item.pop("result", None)

            if normalized_detail_level == "detailed":
                compressed_item.update({
                    "base_value": parameters.get("base_value"),
                    "comparison_value":
                        parameters.get("comparison_value"),
                    "rate": parameters.get("rate"),
                })

        elif calculation_type == "fire_insurance_refund":
            compressed_item.update({
                "paid_premium": result.get("paid_premium"),
                "contract_months": result.get("contract_months"),
                "elapsed_months": result.get("elapsed_months"),
                "remaining_months": result.get("remaining_months"),
                "refund_amount": result.get("refund_amount"),
                "contract_start_date":
                    result.get("contract_start_date"),
                "cancellation_date": result.get("cancellation_date"),
                "cancellation_date_defaulted": result.get(
                    "cancellation_date_defaulted",
                    False,
                ),
                "calculation_basis": "未経過期間による単純按分",
                "is_estimate": True,
            })

        else:
            compressed_item["result"] = result

        money_fields = GENERAL_CALCULATION_MONEY_FIELDS.get(
            calculation_type,
            set(),
        )

        for field_name in money_fields:
            if field_name not in compressed_item:
                continue

            field_value = compressed_item.get(field_name)
            if field_value is None:
                continue

            optional_zero_fields = (
                GENERAL_CALCULATION_OPTIONAL_ZERO_FIELDS.get(
                    calculation_type,
                    set(),
                )
            )

            if (
                normalized_detail_level == "simple"
                and field_name in optional_zero_fields
                and Decimal(str(field_value)) == Decimal("0")
            ):
                compressed_item.pop(field_name, None)
                continue

            compressed_item[f"{field_name}_display"] = (
                format_yen_for_display(
                    field_value,
                    money_display_style,
                )
            )
            compressed_item.pop(field_name, None)

        compressed_results.append(
            make_json_safe(compressed_item)
        )

    return compressed_results
#===============================================

# 不動産売却計算の確定結果を詳細回答用に整形する
def format_real_estate_result_detailed(
    result: dict,
    case_name: str = "",
) -> str:
    def yen(field_name: str) -> int:
        return int(result.get(field_name, 0) or 0)

    owner_type = str(result.get("owner_type", "") or "")
    holding_type = str(result.get("holding_type", "") or "")
    property_usage = str(result.get("property_usage", "") or "")
    building_structure = str(
        result.get("building_structure", "") or ""
    )
    building_acquisition_type = str(
        result.get("building_acquisition_type", "") or ""
    )
    building_useful_life = result.get("building_useful_life")
    acquisition_date = str(
        result.get("acquisition_date", "") or ""
    )
    building_acquisition_date = str(
        result.get("building_acquisition_date", "") or ""
    )

    ownership_labels = {
        "individual": "個人",
        "corporate": "法人",
    }
    holding_labels = {
        "long_term": "長期譲渡所得",
        "short_term": "短期譲渡所得",
    }
    usage_labels = {
        "owner_occupied": "非業務用（自宅・別荘など）",
        "investment": "業務用（賃貸・事業用など）",
    }
    structure_labels = {
        "wood": "木造",
        "light_steel": "軽量鉄骨造",
        "steel": "重量鉄骨造",
        "rc": "RC造",
        "src": "SRC造",
    }
    acquisition_type_labels = {
        "new": "新築",
        "used": "中古",
    }

    ownership_label = ownership_labels.get(
        owner_type,
        owner_type or "未設定",
    )
    holding_label = holding_labels.get(
        holding_type,
        holding_type or "未設定",
    )
    usage_label = usage_labels.get(
        property_usage,
        property_usage,
    )
    structure_label = structure_labels.get(
        building_structure,
        building_structure,
    )
    building_acquisition_type_label = (
        acquisition_type_labels.get(
            building_acquisition_type,
            building_acquisition_type,
        )
    )

    sale_price = yen("sale_price")
    loan_balance = yen("loan_balance")
    land_cost = yen("land_acquisition_cost")
    building_cost = yen("building_acquisition_cost")
    depreciation = yen("accumulated_depreciation")
    building_basis = yen("building_tax_basis")
    theoretical_building_basis = int(
        result.get("theoretical_building_tax_basis", 0) or 0
    )
    building_basis_difference = int(
        result.get("building_tax_basis_difference", 0) or 0
    )
    acquisition_costs = yen("acquisition_related_costs")
    acquisition_basis = yen("applied_acquisition_basis")
    brokerage_fee = yen("brokerage_fee")
    transfer_expenses = yen("transfer_expenses")
    other_cash_expenses = yen("other_cash_expenses")
    gain_before_deduction = yen(
        "capital_gain_before_deduction"
    )
    special_deduction = yen("special_deduction")
    taxable_gain = yen("taxable_gain")
    estimated_tax_value = result.get("estimated_tax")
    cash_after_tax_value = result.get("cash_after_tax")
    estimated_tax = (
        int(estimated_tax_value)
        if estimated_tax_value is not None
        else None
    )
    cash_before_tax = yen("cash_before_tax")
    cash_after_tax = (
        int(cash_after_tax_value)
        if cash_after_tax_value is not None
        else None
    )
    estimated_tax_text = (
        f"{estimated_tax:,}円"
        if estimated_tax is not None
        else "未計算"
    )
    cash_after_tax_text = (
        f"{cash_after_tax:,}円"
        if cash_after_tax is not None
        else "未計算"
    )

    tax_rate = result.get("tax_rate")
    brokerage_fee_method = str(
        result.get("brokerage_fee_method", "") or ""
    )
    building_basis_source = str(
        result.get("building_tax_basis_source", "") or ""
    )
    acquisition_basis_method = str(
        result.get("acquisition_basis_method", "") or ""
    )
    building_basis_warning = bool(
        result.get("building_tax_basis_warning", False)
    )

    if property_usage == "owner_occupied":
        depreciation_method_text = (
            "非業務用建物として、建物取得価額、構造、"
            "取得年月に基づく減価の額を概算しています。"
        )
    elif property_usage == "investment":
        depreciation_method_text = (
            "業務用建物として、建物取得価額、構造、"
            "取得年月に基づく減価償却累計額を概算しています。"
        )
    else:
        depreciation_method_text = (
            "建物取得価額、構造、取得年月に基づき、"
            "減価償却累計額を概算しています。"
        )

    lines = ["【計算結果の要約】",
        f"・売却価格：{sale_price:,}円",
        f"・計算採用取得費：{acquisition_basis:,}円",
        f"・課税譲渡所得：{taxable_gain:,}円",
        f"・概算税額：{estimated_tax_text}",
        f"・税引前手残り：{cash_before_tax:,}円",
        f"・税引後手残り：{cash_after_tax_text}",
        "",
        "【主な適用条件】",
        f"・案件名：{case_name or '未選択'}",
        f"・所有者区分：{ownership_label}",
    ]

    if usage_label:
        lines.append(f"・建物の利用区分：{usage_label}")
    if owner_type == "individual":
        lines.append(f"・保有期間：{holding_label}")
    if acquisition_date:
        lines.append(f"・取得日：{acquisition_date}")

    if (
        building_acquisition_date
        and building_acquisition_date != acquisition_date
    ):
        lines.append(
            f"・建物取得年月：{building_acquisition_date}"
        )
    elif building_acquisition_date:
        if owner_type == "individual":
            lines.append(
                "　（保有期間判定と建物の減価償却計算に使用）"
            )
        else:
            lines.append(
                "　（建物の減価償却計算に使用）"
            )

    if structure_label:
        lines.append(f"・建物構造：{structure_label}")
    if building_acquisition_type_label:
        lines.append(
            f"・建物の取得区分："
            f"{building_acquisition_type_label}"
        )
    if building_useful_life is not None:
        lines.append(
            f"・建物の耐用年数："
            f"{int(building_useful_life)}年"
        )

    lines.extend(["【取得費と減価償却】",
        f"・土地取得価額：{land_cost:,}円",
        f"・建物取得価額：{building_cost:,}円",
    ])

    if building_basis_source == "user_provided":
        lines.append(
            f"・入力された建物未償却残高："
            f"{building_basis:,}円"
        )
    else:
        lines.extend([
            f"・減価償却累計額：{depreciation:,}円",
            f"・建物未償却残高：{building_basis:,}円",
        ])

    lines.extend([
        f"・購入時諸費用：{acquisition_costs:,}円",
        f"・計算採用取得費：{acquisition_basis:,}円",
        "",
    ])

    if building_basis_source == "user_provided":
        lines.append(
            "建物未償却残高は、入力された金額を"
            "取得費へ反映しています。"
        )
    else:
        lines.extend([
            depreciation_method_text,
            (
                "建物取得価額から減価償却累計額を差し引き、"
                "建物未償却残高を自動計算しています。"
            ),
            (
                f"・建物未償却残高の算式："
                f"{building_cost:,}円 － {depreciation:,}円"
                f" ＝ {building_basis:,}円"
            ),
        ])

    if acquisition_basis_method == "deemed_5_percent":
        deemed_rate = float(
            result.get(
                "deemed_acquisition_cost_rate",
                0.05,
            ) or 0.05
        )
        lines.extend([
            (
                "取得費は実額ではなく、売却価格に対する"
                "概算取得費を使用しています。"
            ),
            (
                f"・計算採用取得費の算式："
                f"{sale_price:,}円 × {deemed_rate * 100:g}%"
                f" ＝ {acquisition_basis:,}円"
            ),
        ])
    else:
        lines.extend([
            (
                "土地取得価額、建物未償却残高、"
                "購入時諸費用を合算して取得費へ反映しています。"
            ),
            (
                f"・計算採用取得費の算式："
                f"{land_cost:,}円 ＋ {building_basis:,}円"
                f" ＋ {acquisition_costs:,}円"
                f" ＝ {land_cost:,}円 ＋ {building_basis:,}円"
                f" ＋ {acquisition_costs:,}円"
                f" ＝ {acquisition_basis:,}円"
            ),
        ])

    if gain_before_deduction <= 0:
        taxable_gain_formula = (
            "売却価格から取得費と譲渡費用を差し引いた結果が"
            f"{gain_before_deduction:,}円のため、"
            "課税譲渡所得は0円として計算"
        )
    elif taxable_gain <= 0:
        taxable_gain_formula = (
            f"{gain_before_deduction:,}円"
            f" － {special_deduction:,}円"
            " ＝ 0円"
            "（特別控除により課税譲渡所得が0円となります）"
        )
    else:
        taxable_gain_formula = (
            f"{gain_before_deduction:,}円"
            f" － {special_deduction:,}円"
            f" ＝ {taxable_gain:,}円"
        )

    lines.extend([
        "",
        "【譲渡所得と概算税額】",
        (
            f"・特別控除前譲渡所得："
            f"{gain_before_deduction:,}円"
        ),
        f"・適用した特別控除：{special_deduction:,}円",
        f"・課税譲渡所得：{taxable_gain:,}円",
        (
            f"・特別控除前譲渡所得の算式："
            f"{sale_price:,}円 － {acquisition_basis:,}円"
            f" － {brokerage_fee:,}円"
            f" － {transfer_expenses:,}円"
            f" ＝ {gain_before_deduction:,}円"
        ),
        (
            f"・課税譲渡所得の算式："
            f"{taxable_gain_formula}"
        ),
    ])

    if taxable_gain <= 0:
        lines.append(
            "課税譲渡所得が0円のため、概算税額は0円です。"
        )
    elif tax_rate is not None:
        tax_rate_percent = float(tax_rate) * 100
        lines.extend([
            f"・適用税率：{tax_rate_percent:.3f}%",
            f"・概算税額：{estimated_tax_text}",
            (
                f"・概算税額の算式："
                f"{taxable_gain:,}円 × "
                f"{tax_rate_percent:.3f}%"
                f" ＝ {estimated_tax:,}円"
            ),
        ])
    else:
        lines.extend([
            "・概算税額：未計算",
            (
                "法人の概算実効税率が未入力のため、"
                "概算税額と税引後手残りは計算していません。"
            ),
        ])

    lines.extend([
        "",
        "【売却時費用】",
        f"・売却時仲介手数料：{brokerage_fee:,}円",
    ])

    if brokerage_fee_method == "statutory_max_estimate":
        lines.append(
            f"　（法定上限額で自動計算："
            f"（{sale_price:,}円 × 3% ＋ 60,000円）"
            f"× 1.1 ＝ {brokerage_fee:,}円）"
        )
    elif brokerage_fee_method == "specified":
        lines.append(
            "　（入力された仲介手数料を使用）"
        )

    lines.append(
        f"・その他の譲渡費用：{transfer_expenses:,}円"
    )
    lines.extend([
        "",
        "【ローン残債と最終手残り】",
        (
            "ローン残債は取得費や譲渡費用には含めず、"
            "現金手残りの計算で差し引いています。"
        ),
        f"・ローン残債：{loan_balance:,}円",
        f"・税引前手残り：{cash_before_tax:,}円",
        (
            f"・税引前手残りの算式："
            f"{sale_price:,}円 － {loan_balance:,}円"
            f" － {brokerage_fee:,}円"
            f" － {transfer_expenses:,}円"
            f" － {other_cash_expenses:,}円"
            f" ＝ {cash_before_tax:,}円"
        ),
        f"・税引後手残り：{cash_after_tax_text}",
    ])

    if (
        estimated_tax is not None
        and cash_after_tax is not None
    ):
        lines.append(
            f"・税引後手残りの算式："
            f"{cash_before_tax:,}円 － {estimated_tax:,}円"
            f" ＝ {cash_after_tax:,}円"
        )

    lines.extend([
        "",
        "【結果が変わる可能性のある条件】",
        (
            "取得価額、取得年月、建物構造、購入時諸費用、"
            "売却時費用、特別控除などの条件が変わると、"
            "取得費、税額、最終手残りも変わる可能性があります。"
        ),
        (
            "入力していない特例や控除は、"
            "自動では適用していません。"
        ),
        "",
        "【確認すべき資料】",
        "・売買契約書",
        "・土地と建物の価格内訳",
        "・購入時諸費用の領収書",
        "・建物の取得年月が分かる資料",
        "・減価償却明細または固定資産台帳",
        "・ローン残高証明書",
        "・売却時費用の契約書や領収書",
    ])

    if building_basis_warning:
        lines.extend([
            "",
            "【建物未償却残高の確認】",
            (
                f"・入力された建物未償却残高："
                f"{building_basis:,}円"
            ),
            (
                "・建物取得価額・構造・取得年月から算出した"
                "理論上の未償却残高："
                f"{theoretical_building_basis:,}円"
            ),
            (
                f"・差額：{building_basis_difference:,}円"
            ),
            (
                "入力値と理論値の差が100万円を超えているため、"
                "確認対象として表示しています。"
            ),
            (
                "今回の計算では、入力された建物未償却残高を"
                "採用しています。"
            ),
            (
                "固定資産台帳または減価償却明細で、"
                "入力値が正しいか確認してください。"
            ),
        ])

    lines.extend([
        "",
        (
            "この結果は入力条件に基づく概算です。"
            "実際の申告税額を確定するものではありません。"
        ),
    ])

    return "\n".join(lines)
#===============================================

# 保存済みの計算結果から詳細回答用コンテキストを生成する
def build_detailed_calculation_context(
    execution_result: dict,
    user_input: str = "",
    saved_money_display_style: str = "",
) -> tuple[str, str]:
    if not isinstance(execution_result, dict):
        return "", ""

    if str(execution_result.get("status", "") or "").strip().lower() != "success":
        return "", ""

    calculation_type = str(
        execution_result.get("calculation_type", "") or ""
    ).strip().lower()

    if calculation_type == "real_estate_sale":
        result = execution_result.get("result", {})

        if not isinstance(result, dict):
            return "", ""

        case_name = str(
            execution_result.get("case_name", "") or ""
        ).strip()
        detailed_result_text = format_real_estate_result_detailed(
            result=result,
            case_name=case_name,
        )
        context = (
            "【Pythonで確定済みの不動産売却計算結果】\n"
            "以下の数値と項目名をそのまま使用してください。\n"
            "独自の再計算、補正、推測は禁止です。\n\n"
            f"{detailed_result_text}"
        )
        return context, calculation_type

    money_display_style = detect_money_display_style(
        user_input=user_input,
        fallback_style=saved_money_display_style,
    )
    results = compress_general_calculation_results(
        execution_result,
        detail_level="detailed",
        money_display_style=money_display_style,
    )

    if not results:
        return "", calculation_type

    result_json = json.dumps(
        results,
        ensure_ascii=False,
        indent=2,
    )
    type_answer_rules = GENERAL_CALCULATION_ANSWER_RULES.get(
        calculation_type,
        "",
    )
    context = f"""
    【Python汎用計算結果】

    以下は計算済みの確定結果です。

    【計算タイプ】

    {calculation_type}

    【計算結果】

    {result_json}

    【計算結果の共通使用ルール】

    ・Python計算結果の数値と条件を変更、補正、再計算しないでください。
    ・各ケースのcase_nameと結果を対応させ、複数ケースを混同しないでください。
    ・結果にない数値、条件、説明を追加しないでください。
    ・内部キー名を表示せず、質問に合った自然な単位と表記を使用してください。
    ・result_labelがある場合は、その表示名を変更せず、対応するresultの項目名として使用してください。
    ・result_displayがある場合は、resultではなくresult_displayをそのまま表示してください。
    ・result_displayの表記変更、単位換算、再計算をしてはいけません。
    ・同じ意味の数値を重複表示しないでください。
    ・質問で除外された条件を追加しないでください。
    ・defaulted_fieldsがある場合は、指定されていない条件を既定値で補ったことを、結果の前に簡潔に説明してください。

    【計算タイプ別の使用ルール】

    {type_answer_rules}

    【条件継承の使用ルール】

    ・inherited_fieldsがある場合も、詳細回答では現在確定している計算条件を直接説明してください。
    ・継承経緯そのものが質問の対象でない限り、「前回と同じ」「引き継いだ」「前回の条件」などの表現は使用しないでください。
    ・inherited_fieldsがない場合も、条件継承について言及しないでください。
    """.strip()

    return context, calculation_type
#===============================================
