from datetime import datetime, timezone

from fastapi import Depends
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.notification_model import Notification

POST_KINDS = ("COMMENT", "REPLY", "LIKE")


class NotificationRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # 안 읽은 같은 종류·같은 글 알림 한 줄 (있으면 개수를 올릴 대상)
    async def find_unread_group(self, receiver_id: int, kind: str, post_id: int) -> Notification | None:
        query = select(Notification).where(
            Notification.receiver_id == receiver_id,
            Notification.notification_kind == kind,
            Notification.post_id == post_id,
            Notification.notification_read_at.is_(None),
        )
        result = await self.db.execute(query)
        return result.scalars().first()

    def add(self, notification: Notification) -> None:
        self.db.add(notification)

    async def list_by_receiver(self, receiver_id: int, limit: int = 50) -> list[Notification]:
        query = (
            select(Notification)
            .where(Notification.receiver_id == receiver_id)
            .order_by(Notification.notification_created_at.desc())
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def count_unread(self, receiver_id: int) -> int:
        query = select(func.count()).select_from(Notification).where(
            Notification.receiver_id == receiver_id,
            Notification.notification_read_at.is_(None),
        )
        return int((await self.db.execute(query)).scalar() or 0)

    async def mark_read(self, notification_id: int, receiver_id: int) -> bool:
        query = (
            update(Notification)
            .where(Notification.notification_id == notification_id,
                   Notification.receiver_id == receiver_id,
                   Notification.notification_read_at.is_(None))
            .values(notification_read_at=datetime.now(timezone.utc))
        )
        result = await self.db.execute(query)
        return result.rowcount > 0

    async def mark_all_read(self, receiver_id: int) -> None:
        query = (
            update(Notification)
            .where(Notification.receiver_id == receiver_id, Notification.notification_read_at.is_(None))
            .values(notification_read_at=datetime.now(timezone.utc))
        )
        await self.db.execute(query)

    async def delete(self, notification_id: int, receiver_id: int) -> bool:
        query = delete(Notification).where(
            Notification.notification_id == notification_id,
            Notification.receiver_id == receiver_id,
        )
        result = await self.db.execute(query)
        return result.rowcount > 0

    async def delete_by_post(self, post_id: int) -> None:
        """글이 지워지면 그 글의 알림도 함께 지운다 (게시글 알림만. 지원사업 알림의 post_id 는 분석 번호다)"""
        await self.db.execute(delete(Notification).where(
            Notification.post_id == post_id,
            Notification.notification_kind.in_(POST_KINDS),
        ))


def get_notification_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return NotificationRepository(db)
