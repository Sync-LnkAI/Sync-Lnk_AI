from fastapi import APIRouter, Depends

from backend.app.schemas.calculations import (
    ActiveEntitlementGrantsResponse,
    ActiveEntitlementsResponse,
    PointBalanceResponse,
    PointProductPurchaseRequest,
    PointProductPurchaseResponse,
    PointProductsResponse,
    PointTransactionsResponse,
    RewardAdEligibilityResponse,
)
from backend.app.services.auth_service import (
    AuthenticatedUser,
    get_authenticated_user,
)
from backend.app.services.point_service import PointService


router = APIRouter(prefix="/points", tags=["points"])


# 認証中ユーザーのポイント残高と累計情報を取得する
@router.get("/balance", response_model=PointBalanceResponse)
def get_point_balance(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    balance = service.get_user_point_balance()

    return {
        "status": "success",
        **balance,
    }
#================================================

# 認証中ユーザーのポイント履歴を取得する
@router.get("/transactions", response_model=PointTransactionsResponse)
def get_point_transactions(
    limit: int = 50,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    transactions = service.get_point_transactions(limit=limit)

    return {
        "status": "success",
        "transactions": transactions,
    }
#================================================

# 認証中ユーザーが現在利用できる購入済み権利を取得する
@router.get("/entitlements", response_model=ActiveEntitlementsResponse)
def get_active_entitlements(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    entitlements = service.get_active_entitlements()

    return {
        "status": "success",
        "entitlements": entitlements,
    }
#================================================

# 認証中ユーザーが現在利用できる購入単位の追加権利を取得する
@router.get(
    "/entitlement-grants",
    response_model=ActiveEntitlementGrantsResponse,
)
def get_active_entitlement_grants(
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    grants = service.get_active_entitlement_grants()

    return {
        "status": "success",
        "grants": grants,
    }
#================================================

# 購入可能なポイント商品を取得する
@router.get("/products", response_model=PointProductsResponse)
def get_point_products(
    product_category: str = "",
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    products = service.get_point_products(product_category=product_category)

    return {
        "status": "success",
        "products": products,
    }
#================================================

# ポイントを消費して商品を購入する
@router.post(
    "/products/purchase",
    response_model=PointProductPurchaseResponse,
)
def purchase_point_product(
    request: PointProductPurchaseRequest,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    result = service.purchase_point_product(
        product_code=request.product_code,
        operation_id=request.operation_id,
    )

    return {
        "status": "success",
        **result,
    }
#================================================

# リワード広告の視聴可否と利用状況を取得する
@router.get(
    "/reward-ads/eligibility",
    response_model=RewardAdEligibilityResponse,
)
def check_reward_ad_eligibility(
    placement_code: str,
    user: AuthenticatedUser = Depends(get_authenticated_user),
):
    service = PointService(user.supabase, user.legacy_user_id)
    result = service.check_reward_ad_eligibility(
        placement_code=placement_code,
    )

    return {
        "status": "success",
        **result,
    }
#================================================
