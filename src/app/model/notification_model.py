from datetime import datetime, timezone

from sqlalchemy import BigInteger, DateTime, Identity, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.postgresql import Base


class Notification(Base):
    """알림. 같은 받는 사람 + 같은 종류 + 같은 글의 안 읽은 알림은 한 줄로 묶고 개수(notification_count)를 올린다."""
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_receiver", "receiver_id", "notification_created_at"),
    )

    notification_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    receiver_id: Mapped[int] = mapped_column(BigInteger, nullable=False)          # 받는 사람 user_id
    notification_kind: Mapped[str] = mapped_column(String(20), nullable=False)    # COMMENT / REPLY / LIKE
    post_id: Mapped[int] = mapped_column(BigInteger, nullable=False)              # 연결된 게시글
    post_title: Mapped[str] = mapped_column(String(200), nullable=False)          # 화면에 보여줄 글 제목
    notification_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    notification_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    notification_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
