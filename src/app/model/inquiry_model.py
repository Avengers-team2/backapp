from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, String, Text, DateTime, Identity, ForeignKey, Enum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.enum.inquiry_enum import InquiryType, InquiryStatus

from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING

KST = timezone(timedelta(hours=9))

if TYPE_CHECKING:
    from app.model.user_model import User
    from app.model.admin_model import Admin


class Inquiry(Base):
    __tablename__ = "inquiry"

    inquiry_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    inquiry_type: Mapped[InquiryType] = mapped_column(Enum(InquiryType, native_enum=False, length=20), nullable=False)  # 문의 유형
    inquiry_title: Mapped[str] = mapped_column(String(100), nullable=False)
    inquiry_content: Mapped[str] = mapped_column(Text, nullable=False)
    inquiry_status: Mapped[InquiryStatus] = mapped_column(
        Enum(InquiryStatus, native_enum=False, length=20), nullable=False, default=InquiryStatus.WAITING
    )  # 답변 상태
    inquiry_answer: Mapped[str | None] = mapped_column(Text)                          # 답변 내용
    inquiry_answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 답변 일시
    inquiry_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)  # 작성 회원
    inquiry_answered_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admins.admin_id"), nullable=True
    )  # 답변 관리자

    # 관계
    user: Mapped["User"] = relationship("User")
    answered_admin: Mapped["Admin | None"] = relationship("Admin")
