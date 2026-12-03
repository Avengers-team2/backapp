"""예측 데이터가 있는 상권·업종 목록. 새 모델 입력 표(area_industry_stat)의 최신 분기 기준이다."""
from functools import lru_cache


@lru_cache(maxsize=1)
def _pairs() -> tuple[str, dict[str, frozenset[str]]]:
    """(최신 기준 분기, {상권 코드: 소분류 코드 집합})"""
    from collections import defaultdict

    from sqlalchemy import create_engine, select

    from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
    from app.model.area_industry_stat_model import AreaIndustryStat

    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            rows = conn.execute(select(AreaIndustryStat.base_quarter, AreaIndustryStat.trdar_cd,
                                       AreaIndustryStat.industry_code)).all()
    finally:
        engine.dispose()
    if not rows:
        return "", {}
    latest = max(str(r[0]).strip() for r in rows)
    by_area: dict[str, set[str]] = defaultdict(set)
    for quarter, trdar, industry in rows:
        if str(quarter).strip() == latest:
            by_area[str(trdar).strip()].add(industry)
    return latest, {k: frozenset(v) for k, v in by_area.items()}


def area_codes_with_data() -> set[str]:
    _, by_area = _pairs()
    return set(by_area)


def industries_for_area(trdar_cd: str) -> frozenset[str]:
    _, by_area = _pairs()
    return by_area.get(str(trdar_cd), frozenset())
