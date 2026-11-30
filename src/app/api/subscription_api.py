from fastapi import APIRouter, Depends, status
from app.dependencie.auth_dependency import get_current_user
from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.service.subscription_service import SubscriptionService, get_subscription_service

router = APIRouter()


# 1. 구독하기 (가짜 결제 바로 성공)
@router.post(
    "",
    summary="구독하기",
    response_model=ApiResponseDTO,
    status_code=status.HTTP_201_CREATED
)
async def subscribe(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.subscribe(user_claims.user_id)
    return ApiResponseDTO(success=True, message="구독 완료", data=result)


# 2. 내 구독 조회 (구독한 적 없으면 data=None)
@router.get(
    "/me",
    summary="내 구독 조회",
    response_model=ApiResponseDTO
)
async def get_my_subscription(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.get_my_subscription(user_claims.user_id)
    return ApiResponseDTO(success=True, message="구독 조회 성공", data=result)


# 3. 해지 신청 (종료일까지는 이용 가능)
@router.post(
    "/me/cancel",
    summary="구독 해지 신청",
    response_model=ApiResponseDTO
)
async def cancel_subscription(
    user_claims = Depends(get_current_user),
    subscription_service = Depends(get_subscription_service)):
    result = await subscription_service.cancel(user_claims.user_id)
    return ApiResponseDTO(success=True, message="해지 신청 완료", data=result)