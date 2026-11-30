from datetime import datetime
from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import Depends
from app.infrastructure.postgresql import get_postgresql_db
from app.model.payment_model import Payment
from app.model.subscription_model import Subscription
from app.enum.payment_enum import PaymentStatus


class PaymentRepository:
    def __init__(self, db: AsyncSession):
        self.db = db


    async def create_payment(self, subscription_id: int, order_id: str, provider_tx_id: str,
                             amount: Decimal, method: str, paid_at: datetime) -> Payment:
        payment = Payment(
            subscription_id=subscription_id,
            payment_order_id=order_id,
            payment_provider_tx_id=provider_tx_id,
            payment_amount=amount,
            payment_status=PaymentStatus.PAID,
            payment_method=method,
            payment_paid_at=paid_at
        )
        self.db.add(payment)
        await self.db.flush()
        return payment

    async def find_payments_by_user_id(self, user_id: int) -> list[Payment]:
        query = (select(Payment)
                    .join(Subscription, Payment.subscription_id == Subscription.subscription_id)
                    .where(Subscription.user_id == user_id)
                    .order_by(Payment.payment_paid_at.desc())
                )
        result = await self.db.execute(query)
        return list(result.scalars().all())


def get_payment_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return PaymentRepository(db)