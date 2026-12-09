from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel  # JS 카멜 -> Snake로 변경해서 받기

from app.enum.subscription_enum import SubscriptionStatus

# VO
class SubscriptionVO(BaseModel):
    subscription_id: int
    user_id: int
    subscription_status: SubscriptionStatus = SubscriptionStatus.ACTIVE
    subscription_current_period_start: datetime | None = None
    subscription_current_period_end: datetime | None = None
    subscription_created_at: datetime | None = None
    subscription_cancel_at_period_end: bool = False
    subscription_cancel_requested_at: datetime | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# DTO
# 내 구독 상태 응답 (GET /subscriptions/me, POST /subscriptions 응답)
class SubscriptionResponseDTO(BaseModel):
    subscription_id: int
    subscription_status: SubscriptionStatus
    subscription_current_period_start: datetime | None = None
    subscription_current_period_end: datetime | None = None
    subscription_cancel_at_period_end: bool
    subscription_cancel_requested_at: datetime | None = None
    is_active: bool = False  # DB 컬럼 아님, service에서 계산 (지금 이용 가능한지)

    model_config = ConfigDict(from_attributes=True)


# 구독 해지 요청 (POST /subscriptions/me/cancel) — 회원 탈퇴와 같은 본인 확인
class SubscriptionCancelRequestDTO(BaseModel):
    code: str | None = Field(default=None, min_length=6, max_length=6)  # 소셜 회원: 메일로 받은 인증번호
    password: str | None = None                                        # 일반 회원: 비밀번호
