from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, Text, DateTime, Identity, ForeignKey, Enum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.enum.post_report_enum import PostReportReason, PostReportStatus

from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING

KST = timezone(timedelta(hours=9))

if TYPE_CHECKING:
    from app.model.user_model import User
    from app.model.post_model import Post
    from app.model.admin_model import Admin


class PostReport(Base):
    __tablename__ = "post_report"

    post_report_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    post_report_reason: Mapped[PostReportReason] = mapped_column(
        Enum(PostReportReason, native_enum=False, length=30), nullable=False
    )  # 신고 사유
    post_report_detail: Mapped[str | None] = mapped_column(Text)  # 추가 설명
    post_report_status: Mapped[PostReportStatus] = mapped_column(
        Enum(PostReportStatus, native_enum=False, length=20), nullable=False, default=PostReportStatus.PENDING
    )  # 처리 상태
    post_report_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )
    post_report_processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 처리 일시
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)  # 신고한 회원
    post_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("posts.post_id"), nullable=False)  # 신고된 글
    post_report_processed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admins.admin_id"), nullable=True
    )  # 처리 관리자

    # 관계
    user: Mapped["User"] = relationship("User")
    post: Mapped["Post"] = relationship("Post")
    processed_admin: Mapped["Admin | None"] = relationship("Admin")
