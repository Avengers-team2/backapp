from datetime import datetime, timedelta, timezone
from sqlalchemy import BigInteger, String, DateTime, Identity
from sqlalchemy.orm import Mapped, mapped_column

# PostgreSQL의 Base를 상속받아서 서버가 켜질 때 동기화시킨다.
from app.infrastructure.postgresql import Base

KST = timezone(timedelta(hours=9))  # UTC+9


class Admin(Base):
    __tablename__ = "admins"

    admin_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    admin_login_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)  # 로그인 아이디
    admin_password: Mapped[str] = mapped_column(String(255), nullable=False)               # 비밀번호 (해시 저장)
    admin_name: Mapped[str] = mapped_column(String(50), nullable=False)                    # 이름
    admin_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(KST)
    )
    admin_last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 마지막 로그인 일시
