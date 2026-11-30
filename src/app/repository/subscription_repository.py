from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from fastapi import Depends
from app.infrastructure.postgresql import get_postgresql_db
from app.model.subscription_model import Subscription
from app.enum.subscription_enum import SubscriptionStatus


class SubscriptionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db


    async def create_subscription(self, user_id: int, period_start: datetime, period_end: datetime) -> Subscription:
        subscription = Subscription(
            user_id=user_id,
            subscription_status=SubscriptionStatus.ACTIVE,
            subscription_current_period_start=period_start,
            subscription_current_period_end=period_end,
        )
        self.db.add(subscription)
        await self.db.flush()
        return subscription


    async def find_latest_by_user_id(self, user_id: int) -> Subscription | None:
        query = (select(Subscription)
                    .where(Subscription.user_id == user_id)
                    .order_by(Subscription.subscription_created_at.desc()).limit(1)
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()


def get_subscription_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return SubscriptionRepository(db)