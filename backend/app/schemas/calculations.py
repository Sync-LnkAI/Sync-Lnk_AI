from typing import Any, Literal
from pydantic import BaseModel


class CompoundInterestRequest(BaseModel):
    principal: float
    annual_rate: float
    years: float
    compounding_per_year: int = 1

class CompoundInterestResult(BaseModel):
    principal: int
    annual_rate: float
    years: float
    compounding_per_year: int
    period_count: int
    final_amount: int
    profit: int

class CompoundInterestResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["compound_interest"]
    result: CompoundInterestResult

class PercentageCalculationRequest(BaseModel):
    base_value: float | None = None
    comparison_value: float | None = None
    rate: float | None = None
    calculation_mode: Literal[
        "percentage_of_value",
        "ratio",
        "percentage_change",
        "difference",
        "discounted_value",
        "increased_value"
    ]

class PercentageCalculationResult(BaseModel):
    calculation_mode: str
    base_value: float | None
    comparison_value: float | None
    rate: float | None
    result_type: Literal["rate", "value"]
    result: float | int
    result_percent: float | None

class PercentageCalculationResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["percentage_calculation"]
    result: PercentageCalculationResult

class SimpleInterestRequest(BaseModel):
    principal: float
    annual_rate: float
    years: float

class SimpleInterestResult(BaseModel):
    principal: int
    annual_rate: float
    years: float
    interest: int
    final_amount: int

class SimpleInterestResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["simple_interest"]
    result: SimpleInterestResult

class RecurringInvestmentRequest(BaseModel):
    initial_principal: float = 0
    contribution_amount: float
    contributions_per_year: int
    annual_rate: float
    years: float
    compounding_per_year: int
    contribution_timing: Literal["beginning", "end"]

class RecurringInvestmentResult(BaseModel):
    initial_principal: int
    contribution_amount: int
    contributions_per_year: int
    annual_rate: float
    years: float
    compounding_per_year: int
    contribution_timing: Literal["beginning", "end"]
    contribution_count: int
    total_contributions: int
    final_amount: int
    profit: int

class RecurringInvestmentResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["recurring_investment"]
    result: RecurringInvestmentResult

class LoanPaymentRequest(BaseModel):
    principal: float
    annual_rate: float
    years: float
    payments_per_year: int = 12
    repayment_method: Literal["equal_payment"] = "equal_payment"
    bonus_payment: float = 0

class LoanPaymentResult(BaseModel):
    principal: int
    annual_rate: float
    years: float
    payments_per_year: int
    repayment_method: Literal["equal_payment"]
    bonus_payment: int
    payment_count: int
    payment_amount: int
    total_payment: int
    total_interest: int

class LoanPaymentResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["loan_payment"]
    result: LoanPaymentResult

class FireInsuranceRefundRequest(BaseModel):
    paid_premium: float
    contract_months: int
    elapsed_months: int | None = None
    contract_start_date: str | None = None
    cancellation_date: str | None = None
    cancellation_date_defaulted: bool = False

class FireInsuranceRefundResult(BaseModel):
    paid_premium: int
    contract_months: int
    elapsed_months: int
    remaining_months: int
    refund_amount: int
    contract_start_date: str | None
    cancellation_date: str | None
    cancellation_date_defaulted: bool

class FireInsuranceRefundResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["fire_insurance_refund"]
    result: FireInsuranceRefundResult

class RealEstateSaleRequest(BaseModel):
    owner_type: Literal["individual", "corporate"]
    sale_price: float
    loan_balance: float = 0
    land_acquisition_cost: float = 0
    building_acquisition_cost: float = 0
    accumulated_depreciation: float = 0
    building_tax_basis: float | None = None
    acquisition_related_costs: float = 0
    total_acquisition_cost: float = 0
    brokerage_fee: float | None = None
    transfer_expenses: float = 0
    other_cash_expenses: float = 0
    acquisition_date: str | None = None
    sale_date: str | None = None
    holding_period_type: Literal["long_term", "short_term"] | None = None
    special_deduction: float = 0
    corporate_effective_tax_rate: float | None = None
    use_deemed_acquisition_cost: bool = False
    deemed_acquisition_cost_rate: float = 0.05

class RealEstateSaleResult(BaseModel):
    owner_type: str
    holding_type: str | None
    acquisition_basis_method: str
    sale_price: int
    loan_balance: int
    land_acquisition_cost: int
    building_acquisition_cost: int
    accumulated_depreciation: int
    building_tax_basis: int
    building_tax_basis_source: Literal[
        "user_provided",
        "calculated",
    ]
    theoretical_building_tax_basis: int | None
    building_tax_basis_difference: int | None
    building_tax_basis_warning: bool
    acquisition_related_costs: int
    brokerage_fee: int
    brokerage_fee_method: str
    actual_acquisition_basis: int
    deemed_acquisition_basis: int
    applied_acquisition_basis: int
    transfer_expenses: int
    other_cash_expenses: int
    capital_gain_before_deduction: int
    special_deduction: int
    taxable_gain: int
    tax_rate: float | None
    estimated_tax: int | None
    cash_before_tax: int
    cash_after_tax: int | None
    tax_calculation_status: str | None

class RealEstateSaleResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["real_estate_sale"]
    result: RealEstateSaleResult

class BuildingDepreciationRequest(BaseModel):
    building_original_cost: float
    building_structure: Literal[
        "wood", "light_steel", "steel", "rc", "src"
    ]
    building_acquisition_date: str
    property_usage: Literal["owner_occupied", "business"]
    building_useful_life: float | None = None

class BuildingDepreciationResult(BaseModel):
    building_original_cost: int
    building_structure: str
    building_acquisition_date: str
    property_usage: str
    building_useful_life: float
    calculation_date: str
    elapsed_days: int
    elapsed_years: float
    accumulated_depreciation: int
    building_tax_basis: int

class BuildingDepreciationResponse(BaseModel):
    status: Literal["success"]
    calculation_type: Literal["building_depreciation"]
    result: BuildingDepreciationResult

class RealEstateExtractRequest(BaseModel):
    user_input: str
    recent_history: str = ""
    calculation_pending: bool = False

class RealEstateExtractResult(BaseModel):
    should_calculate: bool
    arguments: dict
    extraction_status: str
    in_tokens: int
    out_tokens: int
    cost: float

class RealEstateExtractResponse(BaseModel):
    status: Literal["success"]
    extraction_type: Literal["real_estate_sale"]
    result: RealEstateExtractResult

class RealEstateCalculateFromTextRequest(BaseModel):
    user_input: str
    recent_history: str = ""
    calculation_pending: bool = False
    previous_arguments: dict = {}
    message_id: str | None = None
    case_id: str | None = None
    case_name: str = ""
    history_user_content: str | None = None
    leading_assistant_content: str | None = None

class RealEstateCalculateFromTextResponse(BaseModel):
    status: Literal["success", "missing_fields", "not_applicable"]
    extraction_type: Literal["real_estate_sale"]
    arguments: dict
    missing_fields: list[str]
    missing_field_labels: list[str]
    follow_up_message: str | None = None
    result_message: str | None = None
    result: RealEstateSaleResult | None = None
    in_tokens: int
    out_tokens: int
    cost: float

class RealEstateConversationTurnSaveRequest(BaseModel):
    user_content: str
    assistant_content: str
    message_id: str | None = None

class RealEstateConversationTurnSaveResponse(BaseModel):
    status: Literal["saved"]
    message_id: str

class CalculationCaseCandidate(BaseModel):
    case_id: str
    case_name: str
    case_type: str
    updated_at: str

class CalculationCaseCandidateResponse(BaseModel):
    status: Literal["success"]
    candidates: list[CalculationCaseCandidate]

class CalculationCaseDetail(BaseModel):
    case_id: str
    case_name: str
    case_type: str
    case_status: str
    property_usage: str | None = None
    case_data: dict
    created_at: str
    updated_at: str
    expires_at: str | None = None

class CalculationCaseDetailResponse(BaseModel):
    status: Literal["success"]
    case: CalculationCaseDetail

class CalculationCaseCreateRequest(BaseModel):
    case_type: str
    property_usage: str | None = None
    case_data: dict

class CalculationCaseCreateResponse(BaseModel):
    status: Literal["success"]
    case_id: str
    case: CalculationCaseDetail

class CalculationCaseUpdateRequest(BaseModel):
    case_data: dict
    case_name: str | None = None
    case_status: str | None = None
    property_usage: str | None = None

class CalculationCaseUpdateResponse(BaseModel):
    status: Literal["success"]
    case_id: str

class UserSettingsResponse(BaseModel):
    status: Literal["success"]
    theme_color: str
    concierge_name: str
    user_name: str
    user_honorific: str
    first_person: str
    style_preset: str
    response_length: str
    emoji_setting: str

class NormalChatRequest(BaseModel):
    user_input: str
    request_id: str = ""

class NormalChatResponse(BaseModel):
    status: Literal["success"]
    reply: str
    message_id: str
    in_tokens: int
    out_tokens: int
    cost: float
    provider: str
    model_name: str
    response_mode: str
    processing_type: str
    need_search: bool

class NormalChatDetailRequest(BaseModel):
    original_message_id: str
    detail_type: Literal[
        "detailed_search",
        "detailed_analysis",
        "detailed_search_analysis",
    ]
    user_message: str = ""

class NormalChatDetailResponse(BaseModel):
    status: Literal[
        "success",
        "already_exists",
        "invalid_detail_type",
        "original_message_not_found",
        "processing_type_mismatch",
        "generation_error",
        "point_processing_error",
    ]
    detail_type: str
    answer: str
    message_id: str | None = None
    point_status: str
    current_balance: int = 0
    transaction_id: int | None = None
    in_tokens: int = 0
    out_tokens: int = 0
    cost: float = 0.0
    provider: str = ""
    model_name: str = ""
    error_message: str = ""

class NormalChatHistoryMessage(BaseModel):
    id: int | str
    role: str
    content: str
    message_id: str
    response_mode: str | None = None
    processing_type: str | None = None
    requires_estimation: bool = False
    general_calculation_result: dict[str, Any] | None = None
    parent_message_id: str | None = None
    chat_room: str
    plan_project_id: int | str | None = None
    created_at: str

class NormalChatHistoryResponse(BaseModel):
    status: Literal["success"]
    messages: list[NormalChatHistoryMessage]

class PointBalanceResponse(BaseModel):
    status: Literal["success"]
    available_points: int
    lifetime_earned_points: int
    lifetime_used_points: int
    lifetime_expired_points: int

class PointTransaction(BaseModel):
    id: int
    transaction_type: str
    points: int
    balance_after: int
    reason_code: str
    description: str | None = None
    reference_id: str | None = None
    operation_id: str | None = None
    expires_at: str | None = None
    created_at: str

class PointTransactionsResponse(BaseModel):
    status: Literal["success"]
    transactions: list[PointTransaction]

class ActiveEntitlement(BaseModel):
    entitlement_code: str
    quantity: int | None = None
    starts_at: str
    expires_at: str
    status: str
    source_product_code: str | None = None
    updated_at: str

class ActiveEntitlementsResponse(BaseModel):
    status: Literal["success"]
    entitlements: list[ActiveEntitlement]

class ActiveEntitlementGrant(BaseModel):
    id: int
    entitlement_code: str
    quantity: int
    starts_at: str
    expires_at: str
    status: str
    source_product_code: str | None = None
    source_transaction_id: int | None = None
    created_at: str

class ActiveEntitlementGrantsResponse(BaseModel):
    status: Literal["success"]
    grants: list[ActiveEntitlementGrant]

class PointProduct(BaseModel):
    product_code: str
    product_name: str
    product_description: str | None = None
    product_category: str
    point_cost: int
    entitlement_code: str
    duration_days: int
    quantity: int | None = None
    display_order: int

class PointProductsResponse(BaseModel):
    status: Literal["success"]
    products: list[PointProduct]

class PointProductPurchaseRequest(BaseModel):
    product_code: str
    operation_id: str

class PointProductPurchaseResponse(BaseModel):
    status: Literal["success"]
    result_status: str
    current_balance: int
    transaction_id: int | None = None
    entitlement_code: str
    entitlement_expires_at: str | None = None

class RewardAdEligibilityResponse(BaseModel):
    status: Literal["success"]
    is_allowed: bool
    result_status: str
    placement_rewarded_count: int
    total_rewarded_count: int
    cooldown_remaining_seconds: int
    placement_daily_limit: int
    total_daily_limit: int

class SavedChatCreateRequest(BaseModel):
    original_message_id: str

class SavedChatCreateResponse(BaseModel):
    result_status: Literal[
        "saved",
        "already_saved",
        "feature_unavailable",
        "limit_reached",
        "invalid_message_id",
        "message_not_found",
        "error",
    ]
    saved_chat_id: int | None = None
    saved_count: int = 0
    save_limit: int = 0

class SavedChatStatusResponse(BaseModel):
    plan_code: str
    saved_count: int
    save_limit: int
    remaining_count: int
    is_available: bool
    is_limit_reached: bool

class SavedChatItem(BaseModel):
    id: int
    title: str
    summary: str | None = None
    message_id: str | None = None
    user_message: str | None = None
    assistant_message: str | None = None
    original_message_id: str | None = None
    created_at: str
    updated_at: str

class SavedChatListResponse(BaseModel):
    saved_chats: list[SavedChatItem]

class SavedChatDeleteResponse(BaseModel):
    result_status: Literal[
        "deleted",
        "not_found",
        "error",
    ]
class MemoryItem(BaseModel):
    id: int
    fact: str
    source: str
    category: str | None = None
    updated_at: str | None = None

class MemoryRoomResponse(BaseModel):
    plan_code: str
    can_view: bool
    can_edit: bool
    memories: list[MemoryItem]

class MemoryUpdateRequest(BaseModel):
    fact: str

class MemoryUpdateResponse(BaseModel):
    result_status: Literal[
        "updated",
        "feature_unavailable",
        "invalid_fact",
        "not_found",
        "error",
    ]
    plan_code: str
