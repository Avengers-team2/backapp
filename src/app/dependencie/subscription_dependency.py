from fastapi import Depends, HTTPException, status
from app.dependencie.auth_dependency import get_current_user
from app.schema.user_schema import UserClaimDTO
from app.service.subscription_service import SubscriptionService, get_subscription_service


# 로그인 + 구독 중인지 확인 (구독 전용 API에 get_current_user 대신 사용)
async def require_subscription(
    user_claims: UserClaimDTO = Depends(get_current_user),
    subscription_service: SubscriptionService = Depends(get_subscription_service),
) -> UserClaimDTO:
    is_active = await subscription_service.is_active(user_claims.user_id)
    if is_active is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="구독 후 이용할 수 있습니다.")
    return user_claims