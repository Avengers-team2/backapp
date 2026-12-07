from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, Boolean, Integer, Text, DateTime, ForeignKey, false
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.postgresql import Base

KST = timezone(timedelta(hours=9))


# 회원별 현재 제재 상태 (회원당 1줄, 첫 경고 때 생성)
class UserSanction(Base):
    __tablename__ = "user_sanction"

    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), primary_key=True)
    sanction_warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")  # 유효 경고 수 (취소된 경고 제외)
    sanction_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")  # 도달한 정지 단계 (경고 수 // 3)
    sanction_suspended_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 기간 정지 종료 일시 (NULL 이면 기간 정지 없음)
    sanction_is_permanent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())  # 영구정지 여부

    # 마지막 정지 해제 (관리자가 문의 보고 풀어준 경우)
    sanction_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sanction_released_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("admins.admin_id"), nullable=True)
    sanction_release_reason: Mapped[str | None] = mapped_column(Text)

    sanction_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )
