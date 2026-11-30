import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fastapi import Depends, HTTPException, status
from app.repository.subscription_repository import SubscriptionRepository, get_subscription_repository
from app.repository.payment_repository import PaymentRepository, get_payment_repository
from app.model.subscription_model import Subscription
from app.enum.subscription_enum import SubscriptionStatus
from app.schema.subscription_schema import SubscriptionResponseDTO
from app.schema.payment_schema import PaymentResponseDTO


SUBSCRIPTION_PRICE = Decimal("9900")   # 임시 금액 (정해지면 이 줄만 수정)
SUBSCRIPTION_DAYS = 30                 # 한 번 결제 시 이용 기간
FAKE_PAYMENT_METHOD = "FAKE_CARD"


# 구독 + 가짜 결제 (두 repository는 같은 요청 안에서 같은 db 세션을 씀)
class SubscriptionService:
    def __init__(self, sub_repo: SubscriptionRepository, pay_repo: PaymentRepository):
        self.sub_repo = sub_repo
        self.pay_repo = pay_repo


    # (내부용) 기간이 끝난 ACTIVE 구독을 종료 상태로 바꾸기
    async def _refresh_status(self, sub: Subscription | None) -> Subscription | None:
        if sub is None:
            return None
        if sub.subscription_status != SubscriptionStatus.ACTIVE:
            return sub
        
        now = datetime.now(timezone.utc)
        end = sub.subscription_current_period_end
        
        if end is not None and now >= end:
            if sub.subscription_cancel_at_period_end is True:
                sub.subscription_status = SubscriptionStatus.CANCELED
            else:
                sub.subscription_status = SubscriptionStatus.EXPIRED

            try:
                await self.sub_repo.db.commit()
            except Exception:
                await self.sub_repo.db.rollback()
                raise

        return sub


    # (내부용) 모델 → 응답 DTO (is_active 계산해서 넣기)
    def _to_dto(self, sub: Subscription) -> SubscriptionResponseDTO:
        dto = SubscriptionResponseDTO.model_validate(sub)
        dto.is_active = (sub.subscription_status == SubscriptionStatus.ACTIVE)
        return dto


    # 지금 구독 이용 가능한지 (require_subscription에서 사용)
    async def is_active(self, user_id: int) -> bool:
        sub = await self.sub_repo.find_latest_by_user_id(user_id)
        sub = await self._refresh_status(sub)
        if sub and sub.subscription_status == SubscriptionStatus.ACTIVE:
            return True
        else:
            return False


    # 구독하기 (가짜 결제 바로 성공)
    async def subscribe(self, user_id: int) -> SubscriptionResponseDTO:
        if await self.is_active(user_id): 
            raise HTTPException(409, "이미 구독 중입니다.")
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=SUBSCRIPTION_DAYS)
        try:
            sub = await self.sub_repo.create_subscription(user_id, now, end)
            await self.pay_repo.create_payment(
                    sub.subscription_id,
                    order_id=f"ORDER-{uuid.uuid4().hex}",
                    provider_tx_id=f"FAKE-{uuid.uuid4().hex}",
                    amount=SUBSCRIPTION_PRICE, method=FAKE_PAYMENT_METHOD, paid_at=now)
            await self.sub_repo.db.commit()
        except Exception: await self.sub_repo.db.rollback(); raise
        return self._to_dto(sub)


    # 내 구독 조회 (구독한 적 없으면 None)
    async def get_my_subscription(self, user_id: int) -> SubscriptionResponseDTO | None:
        sub = await self.sub_repo.find_latest_by_user_id(user_id)
        sub = await self._refresh_status(sub)
        if sub is None:
            return None
        else:
            return self._to_dto(sub)


    # 해지 신청 (종료일까지는 계속 이용 가능)
    async def cancel(self, user_id: int) -> SubscriptionResponseDTO:
        sub = await self._refresh_status(await self.sub_repo.find_latest_by_user_id(user_id))
        if not sub or sub.subscription_status != SubscriptionStatus.ACTIVE:
            raise HTTPException(404, "이용중인 구독이 없습니다.")
        if sub.subscription_cancel_at_period_end is True:
            raise HTTPException(409, "이미 해지 신청한 구독입니다.")
        try:
            sub.subscription_cancel_at_period_end = True
            sub.subscription_cancel_requested_at = datetime.now(timezone.utc)
            await self.sub_repo.db.commit()
        except Exception: await self.sub_repo.db.rollback(); raise
        return self._to_dto(sub)


    # 내 결제 내역
    async def get_my_payments(self, user_id: int) -> list[PaymentResponseDTO]:
        payments = await self.pay_repo.find_payments_by_user_id(user_id)
        return [PaymentResponseDTO.model_validate(p) for p in payments]


def get_subscription_service(
        sub_repo: SubscriptionRepository = Depends(get_subscription_repository),
        pay_repo: PaymentRepository = Depends(get_payment_repository),
    ):
    return SubscriptionService(sub_repo, pay_repo)