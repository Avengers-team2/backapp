from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, Boolean, Integer, String, Text, DateTime, Identity, ForeignKey, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING

KST = timezone(timedelta(hours=9))

if TYPE_CHECKING:
    from app.model.admin_model import Admin


class Notice(Base):
    __tablename__ = "notices"

    notice_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admins.admin_id"), nullable=False)  # 작성 관리자
    notice_title: Mapped[str] = mapped_column(String(200), nullable=False)
    notice_content: Mapped[str] = mapped_column(Text, nullable=False)
    notice_is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())  # 상단 고정 여부
    notice_view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notice_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )
    notice_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notice_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 관계
    admin: Mapped["Admin"] = relationship("Admin")
