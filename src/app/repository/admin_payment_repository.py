from fastapi import Depends
from sqlalchemy import select, func, desc, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.payment_model import Payment
from app.model.subscription_model import Subscription
from app.model.user_model import User
from app.enum.payment_enum import PaymentStatus


# 관리자 결제 조회용 (기존 PaymentRepository는 건드리지 않고 따로 둠)
class AdminPaymentRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 결제 목록 -> ([(결제, 회원)], 전체 개수)
    #    결제 -> 구독 -> 회원 순서로 join (결제 모델에 회원 연결이 없어서)
    async def find_payments_by_paging(
        self,
        offset: int,
        limit: int,
        payment_status: PaymentStatus | None = None,
        search: str | None = None
    ):
        conditions = []

        if payment_status:
            conditions.append(Payment.payment_status == payment_status)

        # 주문번호·닉네임·이메일 검색
        if search:
            conditions.append(
                or_(
                    Payment.payment_order_id.ilike(f"%{search}%"),
                    User.user_nickname.ilike(f"%{search}%"),
                    User.user_email.ilike(f"%{search}%")
                )
            )

        query = (
            select(Payment, User)
                .join(Subscription, Payment.subscription_id == Subscription.subscription_id)
                .join(User, Subscription.user_id == User.user_id)
                .where(*conditions)
                .order_by(desc(Payment.payment_id))
                .offset(offset)
                .limit(limit)
        )
        count_query = (
            select(func.count(Payment.payment_id))
                .join(Subscription, Payment.subscription_id == Subscription.subscription_id)
                .join(User, Subscription.user_id == User.user_id)
                .where(*conditions)
        )

        count_result = await self.db.execute(count_query)
        total = count_result.scalar_one()
        result = await self.db.execute(query)
        return list(result.tuples().all()), total


def get_admin_payment_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return AdminPaymentRepository(db)
