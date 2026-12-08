import logging
from datetime import datetime, timezone

from fastapi import Depends

from app.model.notification_model import Notification
from app.repository.notification_repository import NotificationRepository, get_notification_repository
from app.schema.notification_schema import NotificationItemDTO, NotificationListDTO

log = logging.getLogger(__name__)

KIND_COMMENT = "COMMENT"  # 내 글에 댓글
KIND_REPLY = "REPLY"      # 내 댓글에 답글
KIND_LIKE = "LIKE"        # 내 글에 좋아요


class NotificationService:
    def __init__(self, repo: NotificationRepository):
        self.repo = repo

    # 알림 만들기. 자기 자신에게는 보내지 않는다. 실패해도 본래 요청(댓글·좋아요)은 막지 않는다.
    async def notify(self, receiver_id: int | None, actor_id: int, kind: str, post_id: int, post_title: str) -> None:
        if receiver_id is None or receiver_id == actor_id:
            return
        try:
            now = datetime.now(timezone.utc)
            group = await self.repo.find_unread_group(receiver_id, kind, post_id)
            if group is not None:
                group.notification_count += 1          # 안 읽은 같은 알림이 있으면 개수만 올린다
                group.notification_created_at = now
            else:
                self.repo.add(Notification(
                    receiver_id=receiver_id,
                    notification_kind=kind,
                    post_id=post_id,
                    post_title=post_title,
                    notification_count=1,
                    notification_created_at=now,
                ))
            await self.repo.db.commit()
        except Exception as e:
            await self.repo.db.rollback()
            log.warning("알림 저장 실패: %s", e)

    async def list_notifications(self, receiver_id: int) -> NotificationListDTO:
        rows = await self.repo.list_by_receiver(receiver_id)
        unread = await self.repo.count_unread(receiver_id)
        items = [
            NotificationItemDTO(
                notification_id=row.notification_id,
                kind=row.notification_kind,
                post_id=row.post_id,
                post_title=row.post_title,
                count=row.notification_count,
                created_at=row.notification_created_at,
                read_at=row.notification_read_at,
                is_read=row.notification_read_at is not None,
            )
            for row in rows
        ]
        return NotificationListDTO(unread_count=unread, items=items)

    async def mark_read(self, notification_id: int, receiver_id: int) -> bool:
        changed = await self.repo.mark_read(notification_id, receiver_id)
        await self.repo.db.commit()
        return changed

    async def mark_all_read(self, receiver_id: int) -> None:
        await self.repo.mark_all_read(receiver_id)
        await self.repo.db.commit()

    async def delete_for_post(self, post_id: int) -> None:
        try:
            await self.repo.delete_by_post(post_id)
            await self.repo.db.commit()
        except Exception as e:
            await self.repo.db.rollback()
            log.warning("글 알림 정리 실패: %s", e)

    async def delete(self, notification_id: int, receiver_id: int) -> bool:
        deleted = await self.repo.delete(notification_id, receiver_id)
        await self.repo.db.commit()
        return deleted


def get_notification_service(repo: NotificationRepository = Depends(get_notification_repository)):
    return NotificationService(repo)
