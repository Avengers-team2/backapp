from sqlalchemy import JSON, BigInteger, CHAR, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.postgresql import Base


class AreaContextStat(Base):
    """상권 × 업종 소분류 × 기준 분기 한 줄의 추가 특성 (점수 계산용).

    출처: 백엔드 데이터 폴더의 merged_data.csv (최신 분기만 저장)
    - 행정동 코드, 행정동 임대료: 예산 대비 비용 계산
    - 유사 업종 점포 수, 상권 변화 지표, 운영·폐업 영업 개월: 경쟁 환경, 상권 안정성 계산
    """
    __tablename__ = "area_context_stat"
    __table_args__ = (
        UniqueConstraint("trdar_cd", "industry_code", "base_quarter", name="uq_area_context_stat"),
        Index("ix_area_context_stat_dong", "dong_code", "base_quarter"),
    )

    context_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    trdar_cd: Mapped[str] = mapped_column(String(20), nullable=False)
    industry_code: Mapped[str] = mapped_column(String(10), nullable=False)
    base_quarter: Mapped[str] = mapped_column(CHAR(5), nullable=False)
    dong_code: Mapped[str | None] = mapped_column(String(20), nullable=True)      # 행정동 코드
    dong_rent: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)  # 행정동 임대료 (단위 확인 전)
    area_m2: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)        # 상권 영역 면적
    store_count: Mapped[int] = mapped_column(Integer, nullable=False)             # 점포 수
    similar_store_count: Mapped[int] = mapped_column(Integer, nullable=False)     # 유사 업종 점포 수
    change_indicator: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 상권 변화 지표
    operate_months: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)  # 운영 영업 개월 평균
    close_months: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)    # 폐업 영업 개월 평균
    seoul_operate_months: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    seoul_close_months: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    # 시간대별 유동인구 (운영 시간대 기준). 새벽 00~06, 오전 06~11, 오후 11~17, 저녁 17~24
    traffic_dawn: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    traffic_morning: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    traffic_afternoon: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    traffic_evening: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    # 정보판용 추가 값: {"매출", "폐업률", "개업률", "상권구분", "변화지표명", "연령": {...}, "요일": {...}}
    profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class RightsPremiumStat(Base):
    """서울 업종 대분류별 권리금 수준 평균 (만원). 출처: 백엔드 데이터 폴더의 rights_premium_seoul.csv"""
    __tablename__ = "rights_premium_stat"
    __table_args__ = (UniqueConstraint("year", "category", name="uq_rights_premium_stat"),)

    rights_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    avg_manwon: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
