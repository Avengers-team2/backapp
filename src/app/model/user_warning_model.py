from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, Text, DateTime, Identity, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING

KST = timezone(timedelta(hours=9))

if TYPE_CHECKING:
    from app.model.post_model import Post
    from app.model.admin_model import Admin


# 경고 기록 (관리자가 신고된 글 작성자에게 준 경고)
# 클래스 이름을 UserWarning으로 하면 파이썬 기본 경고 클래스(UserWarning)를 가려서 UserWarningRecord로 함
class UserWarningRecord(Base):
    __tablename__ = "user_warning"

    warning_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False, index=True)  # 경고받은 회원
    post_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("posts.post_id"), nullable=True, index=True)  # 문제 글
    admin_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("admins.admin_id"), nullable=False)  # 경고 준 관리자
    warning_reason: Mapped[str] = mapped_column(Text, nullable=False)  # 경고 사유
    warning_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )

    # 경고 취소 (억울한 경고). 기록은 지우지 않고 취소 정보만 남긴다. cancelled_at 이 NULL 이면 유효한 경고
    warning_cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    warning_cancelled_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("admins.admin_id"), nullable=True)
    warning_cancel_reason: Mapped[str | None] = mapped_column(Text)

    # 관계 (admins 를 두 번 참조해서 foreign_keys 로 구분)
    post: Mapped["Post | None"] = relationship("Post")
    admin: Mapped["Admin"] = relationship("Admin", foreign_keys=[admin_id])
    cancelled_admin: Mapped["Admin | None"] = relationship("Admin", foreign_keys=[warning_cancelled_by])
