from datetime import datetime, time, timezone
from sqlalchemy import BigInteger, String, Text, Integer, Boolean, DateTime, ForeignKey, Numeric, Identity, JSON, Time
from sqlalchemy.orm import Mapped, mapped_column

# PostgreSQL의 Base를 상속받아서 서버가 켜질 때 동기화시킨다.
from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING


class AnalysisInput(Base):
    __tablename__ = "analysis_input"

    # PK
    input_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # FK
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"), nullable=False)
    
    input_trdar_cd: Mapped[str] = mapped_column(String(20), nullable=False)

    # 업종 대·중분류 이름은 더 이상 쓰지 않는다 (소분류 코드만 받는다). 옛 데이터 호환을 위해 빈 값을 허용한다.
    input_industry_large: Mapped[str | None] = mapped_column(String(20))
    input_industry_mid: Mapped[str | None] = mapped_column(String(50))
    input_industry_small: Mapped[str] = mapped_column(String(10), nullable=False)  # 업종 소분류 코드 (예: CS300009)

    input_store_size: Mapped[str | None] = mapped_column(String(20))

    input_is_franchise: Mapped[bool | None] = mapped_column(Boolean)
    input_franchise_brand: Mapped[str | None] = mapped_column(String(100))

    input_opening_time: Mapped[time | None] = mapped_column(Time)
    input_closing_time: Mapped[time | None] = mapped_column(Time)
    input_operating_days: Mapped[str | None] = mapped_column(String(50))  # 예: "월화수" (요일 한 글자씩)
    input_operating_slots: Mapped[str | None] = mapped_column(String(100))  # 예: "오전,오후" (새벽/오전/오후/저녁)

    input_target_ages: Mapped[str | None] = mapped_column(String(50))
    input_target_gender: Mapped[str | None] = mapped_column(String(10))

    input_extra_note: Mapped[str | None] = mapped_column(Text)

    input_use_purpose: Mapped[str | None] = mapped_column(String(30))

    input_requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc),)
    
    input_deposit_min: Mapped[int | None] = mapped_column(BigInteger)  # 예산 최소 (원). 저장만 한다
    input_deposit_budget: Mapped[int | None] = mapped_column(BigInteger)  # 예산 최대 (원, 필수)
    input_monthly_rent_max: Mapped[int | None] = mapped_column(BigInteger)
    input_interior_budget_max: Mapped[int | None] = mapped_column(BigInteger)


# 기존 테이블을 새 구조에 맞추는 SQL (main.py 시작 시 실행. 여러 번 실행해도 안전)
ANALYSIS_INPUT_MIGRATIONS = [
    "ALTER TABLE analysis_input ALTER COLUMN input_industry_large DROP NOT NULL",
    "ALTER TABLE analysis_input ALTER COLUMN input_industry_mid DROP NOT NULL",
    "ALTER TABLE analysis_input ALTER COLUMN input_operating_days TYPE VARCHAR(50)",
    "ALTER TABLE analysis_input ADD COLUMN IF NOT EXISTS input_operating_slots VARCHAR(100)",
    "ALTER TABLE analysis_input ADD COLUMN IF NOT EXISTS input_deposit_min BIGINT",
]

