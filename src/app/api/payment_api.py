from fastapi import APIRouter, Depends
from app.dependencie.auth_dependency import get_current_user
from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.service.subscription_service import SubscriptionService, get_subscription_service

router = APIRouter()


# 1. 내 결제 내역
@router.get(
    "/me",
    summary="내 결제 내역",
    response_model=ApiResponseDTO
)
async def get_my_payments(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.get_my_payments(user_claims.user_id)
    return ApiResponseDTO(success=True, message="결제 내역 조회 성공", data=result)