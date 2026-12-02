from sqlalchemy import BigInteger, CHAR, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

# PostgreSQL의 Base를 상속받아서 서버가 켜질 때 동기화시킨다.
from app.infrastructure.postgresql import Base


class AreaIndustryStat(Base):
    """상권 × 업종 소분류 × 기준 분기 한 줄의 상권 특성 (07c 모델 입력 6개의 원본 값).

    모델의 업종 묶음 단위 값은 이 표를 묶음 소분류 코드로 합쳐서 만든다.
    - 총_유동인구 = 상권 값 (소분류마다 같음)
    - 점포 수 = 묶음 안 소분류 점포 수의 합
    - 개업률 = 개업 점포 합 / 점포 수 합, 폐업률 = 폐업 점포 합 / 점포 수 합
    - 임대료, 상권 면적 = 상권 값
    """
    __tablename__ = "area_industry_stat"
    __table_args__ = (
        UniqueConstraint("trdar_cd", "industry_code", "base_quarter", name="uq_area_industry_stat"),
        Index("ix_area_industry_stat_trdar", "trdar_cd"),
    )

    stat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trdar_cd: Mapped[str] = mapped_column(String(20), nullable=False)          # 상권 코드
    industry_code: Mapped[str] = mapped_column(String(10), nullable=False)     # 서비스 업종 소분류 코드 (예: CS300009)
    base_quarter: Mapped[str] = mapped_column(CHAR(5), nullable=False)         # 기준 분기 (예: 20254 = 2025년 4분기)
    store_count: Mapped[int] = mapped_column(BigInteger, nullable=False)       # 점포 수
    open_store_count: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 개업 점포 수
    close_store_count: Mapped[int] = mapped_column(BigInteger, nullable=False) # 폐업 점포 수
    floating_population: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)  # 총 유동인구 수
    rent: Mapped[int] = mapped_column(BigInteger, nullable=False)              # 환산 임대료 (전체)
    area_m2: Mapped[int] = mapped_column(BigInteger, nullable=False)           # 상권 영역 면적 (㎡)
