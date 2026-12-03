"""점수 계산용 추가 데이터 (PostgreSQL: area_context_stat, rights_premium_stat).

- 예산 대비 비용: 행정동 임대료 × 상권 면적 + 업종 대분류 권리금 (1회 계산 기준)
- 경쟁 환경: 같은 행정동 · 같은 업종 묶음의 점포 수
- 상권 안정성: 운영·폐업 영업 개월 평균 (서울 평균 비교)

데이터는 분기 하나뿐이라 처음 한 번만 읽어서 메모리에 둔다.
"""
from dataclasses import dataclass, replace, field
from functools import lru_cache

from app.forecast import industry_group

# 업종 묶음 -> 권리금 업종 대분류 (초안: 확인 후 수정)
RIGHTS_CATEGORY_OF_GROUP: dict[str, str] = {
    "음식": "숙박 및 음식점업",
    "교육": "협회 및 단체, 수리 및 기타 개인 서비스업",
    "보건": "협회 및 단체, 수리 및 기타 개인 서비스업",
    "여가오락": "예술·스포츠 및 여가 관련 서비스업",
    "생활서비스": "협회 및 단체, 수리 및 기타 개인 서비스업",
    "숙박부동산": "숙박 및 음식점업",
    "식료품편의점": "도매 및 소매",
    "의류잡화": "도매 및 소매",
    "전자건강미용": "도매 및 소매",
    "생활취미": "도매 및 소매",
    "생활주거": "도매 및 소매",
}

# 행정동 임대료는 데이터 값을 그대로 쓴다 (ML 정의: 예산 = 행정동 임대료 × 구간 대표 면적, 지시사항.md)
# 매장 규모별 대표 면적 (제안값, ML 지시사항.md)
STORE_SIZE_AREA_M2 = {"소": 30, "중": 53, "대": 66}
# 보증금 = 월 임대료 × 12개월 (사용자 확정)
DEPOSIT_MONTHS = 12
# 인테리어 단가 (원/㎡). 임시 가정 값 (ㆍ사용자 확인 전). 바꾸려면 이 숫자만 수정.
INTERIOR_WON_PER_M2 = 1_000_000


@dataclass(frozen=True)
class AreaGroupContext:
    dong_code: str | None
    dong_rent: float | None
    area_m2: float
    store_count: int
    operate_months: float | None
    close_months: float | None
    seoul_operate_months: float | None
    seoul_close_months: float | None
    traffic: dict[str, float | None]  # 시간대별 유동인구: 새벽 / 오전 / 오후 / 저녁
    sales_per_store: float | None = None  # 점포 한 곳당 당월 매출 (업종 묶음 합계 매출 / 점포 수)
    sales_total: float | None = None      # 업종 묶음 실제 분기 매출 합계 (기준 분기, 주변 평균 비교용)


@dataclass(frozen=True)
class ContextData:
    by_area_group: dict[tuple[str, str], AreaGroupContext]   # (상권 코드, 업종 묶음) -> 값
    dong_store_totals: dict[tuple[str, str], int]              # (행정동 코드, 업종 묶음) -> 점포 수 합
    rights_manwon: dict[str, float]                            # 업종 대분류 -> 권리금 (만원, 최신 연도)
    # 정보판용 원자료 행 (소분류 단위). 상권별 / 업종별로 묶어 둔다
    rows_by_area: dict[str, list[dict]] = field(default_factory=dict)
    rows_by_industry: dict[str, list[dict]] = field(default_factory=dict)


def _weighted_mean(pairs: list[tuple[float | None, int]]) -> float | None:
    usable = [(v, w) for v, w in pairs if v is not None]
    if not usable:
        return None
    total_w = sum(w for _, w in usable)
    if total_w > 0:
        return sum(v * w for v, w in usable) / total_w
    return sum(v for v, _ in usable) / len(usable)


def build_context(rows: list[dict], rights_rows: list[dict]) -> ContextData:
    """DB 행(dict)을 점수 계산용 구조로 묶는다. 테스트에서도 같은 함수를 쓴다."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        group = industry_group.group_of(r["industry_code"])
        if group is None:
            continue
        grouped.setdefault((r["trdar_cd"], group), []).append(r)

    by_area_group: dict[tuple[str, str], AreaGroupContext] = {}
    dong_totals: dict[tuple[str, str], int] = {}
    for (trdar, group), items in grouped.items():
        first = items[0]
        stores = sum(r["store_count"] for r in items)
        by_area_group[(trdar, group)] = AreaGroupContext(
            dong_code=first["dong_code"],
            dong_rent=first["dong_rent"],
            area_m2=float(first["area_m2"]),
            store_count=stores,
            operate_months=_weighted_mean([(r["operate_months"], r["store_count"]) for r in items]),
            close_months=_weighted_mean([(r["close_months"], r["store_count"]) for r in items]),
            seoul_operate_months=_weighted_mean([(r["seoul_operate_months"], 1) for r in items]),
            seoul_close_months=_weighted_mean([(r["seoul_close_months"], 1) for r in items]),
            traffic={"새벽": first.get("traffic_dawn"), "오전": first.get("traffic_morning"),
                     "오후": first.get("traffic_afternoon"), "저녁": first.get("traffic_evening")},
        )
        sales_values = [(r.get("profile") or {}).get("매출") for r in items]
        sales_total = sum(v for v in sales_values if v is not None)
        has_sales = any(v is not None for v in sales_values)
        by_area_group[(trdar, group)] = replace(
            by_area_group[(trdar, group)],
            sales_per_store=(sales_total / stores) if has_sales and stores > 0 else None,
            sales_total=sales_total if has_sales else None)
        dong = first["dong_code"]
        if dong is not None:
            dong_totals[(dong, group)] = dong_totals.get((dong, group), 0) + stores

    latest_year = max((r["year"] for r in rights_rows), default=None)
    rights = {r["category"]: float(r["avg_manwon"]) for r in rights_rows if r["year"] == latest_year}
    rows_by_area: dict[str, list[dict]] = {}
    rows_by_industry: dict[str, list[dict]] = {}
    for r in rows:
        r = dict(r, sales=(r.get("profile") or {}).get("매출"))  # 소분류 매출 (점포당 매출 계산용)
        rows_by_area.setdefault(r["trdar_cd"], []).append(r)
        rows_by_industry.setdefault(r["industry_code"], []).append(r)
    return ContextData(by_area_group, dong_totals, rights, rows_by_area, rows_by_industry)


@lru_cache(maxsize=1)
def load_context() -> ContextData:
    """PostgreSQL 에서 한 번만 읽어 메모리에 둔다."""
    from sqlalchemy import create_engine, select

    from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
    from app.model.area_context_model import AreaContextStat, RightsPremiumStat

    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            rows = [dict(r._mapping) for r in conn.execute(select(AreaContextStat))]
            rights = [dict(r._mapping) for r in conn.execute(select(RightsPremiumStat))]
    finally:
        engine.dispose()

    def _num(v):
        """DB 의 NaN(빈 값)은 None 으로 바꾼다"""
        if v is None:
            return None
        v = float(v)
        return None if v != v else v

    for r in rows:
        for key in ("dong_rent", "operate_months", "close_months", "seoul_operate_months", "seoul_close_months",
                    "traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening"):
            r[key] = _num(r[key])
        r["area_m2"] = float(r["area_m2"])
    for r in rights:
        r["avg_manwon"] = float(r["avg_manwon"])
    return build_context(rows, rights)


@lru_cache(maxsize=1)
def load_model_features() -> dict[tuple[str, str, str], dict[str, float]]:
    """모델 입력 상권 특성 6개: (기준 분기, 상권 코드, 소분류 코드) -> 값. area_industry_stat 행 그대로 쓴다."""
    from sqlalchemy import create_engine, select

    from app.forecast.model_input import area_features_from_row
    from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
    from app.model.area_industry_stat_model import AreaIndustryStat

    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            rows = [dict(r._mapping) for r in conn.execute(select(AreaIndustryStat))]
    finally:
        engine.dispose()

    result = {}
    for r in rows:
        feats = area_features_from_row({
            "store_count": r["store_count"], "open_store_count": r["open_store_count"],
            "close_store_count": r["close_store_count"], "floating_population": float(r["floating_population"]),
            "rent": r["rent"], "area_m2": r["area_m2"],
        })
        if feats is not None:
            key = (str(r["base_quarter"]).strip(), str(r["trdar_cd"]).strip(), r["industry_code"])
            result[key] = feats
    return result
