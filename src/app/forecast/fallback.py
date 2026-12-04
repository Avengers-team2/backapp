"""선택한 상권에 업종 데이터가 없을 때 대신 쓸 상권을 고른다.

단계 (앞 단계에서 찾으면 거기서 멈춤)
1. 같은 행정동에 데이터가 있는 상권 중 가장 가까운 곳
2. 같은 구에 데이터가 있는 상권 중 가장 가까운 곳
3. 반경 2km 안에 데이터가 있는 상권 중 가장 가까운 곳
4. 서울 안에서 데이터가 있는 상권 중 가장 가까운 곳
"""
import math

from app.forecast.industry_group import group_of
from app.util.trdar_geo_util import get_trdar_center

RADIUS_KM = 2.0
LEVEL_LABEL = {
    0: "선택한 상권 그대로",
    1: "같은 행정동",
    2: "같은 구",
    3: "반경 2km 안",
    4: "서울 안 가장 가까운 곳",
}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """두 좌표(위도, 경도) 사이 거리 (km), 하버사인 공식"""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def resolve_area(trdar: int, industry: str, features: dict, ctx) -> dict:
    """데이터가 있는 상권을 고른다. 반환: {code, level, label, distance_km}. 고를 상권이 없으면 code None."""
    base = max(q for q, _, _ in features)
    if (base, str(trdar), industry) in features:
        return {"code": str(trdar), "level": 0, "label": LEVEL_LABEL[0], "distance_km": 0.0}

    group = group_of(industry)
    candidates = [t for (q, t, code) in features if q == base and code == industry]
    my_center = get_trdar_center(str(trdar))
    my_dong = None
    if ctx is not None and group is not None:
        me = ctx.by_area_group.get((str(trdar), group))
        my_dong = me.dong_code if me is not None else None

    def dong_of(t: str) -> str | None:
        area = ctx.by_area_group.get((t, group)) if (ctx is not None and group is not None) else None
        return area.dong_code if area is not None else None

    def nearest(pool: list[str]) -> tuple[str, float] | None:
        best = None
        for t in pool:
            center = get_trdar_center(t)
            if center is None or my_center is None:
                continue
            d = _km(my_center, center)
            if best is None or d < best[1]:
                best = (t, d)
        return best

    def pick(level: int, pool: list[str]):
        found = nearest(pool)
        if found is None:
            return None
        code, dist = found
        return {"code": code, "level": level, "label": LEVEL_LABEL[level], "distance_km": round(dist, 2)}

    if my_dong:
        found = pick(1, [t for t in candidates if dong_of(t) == my_dong])
        if found:
            return found
        found = pick(2, [t for t in candidates if dong_of(t) and dong_of(t)[:5] == my_dong[:5]])
        if found:
            return found

    if my_center is not None:
        within = []
        for t in candidates:
            c = get_trdar_center(t)
            if c is not None and _km(my_center, c) <= RADIUS_KM:
                within.append(t)
        found = pick(3, within)
        if found:
            return found

    found = pick(4, candidates)
    if found:
        return found
    # 좌표를 알 수 없으면 (지도 데이터 없음) 같은 업종 상권 중 매출이 중간인 상권을 대표로 쓴다
    if candidates:
        rows = {str(r["trdar_cd"]): (r.get("profile") or {}).get("매출") for r in
                (ctx.rows_by_industry.get(industry, []) if ctx is not None else [])}
        ranked = sorted((t for t in candidates if rows.get(t) is not None), key=lambda t: rows[t])
        pool = ranked or sorted(candidates)
        code = pool[len(pool) // 2]
        return {"code": code, "level": 4, "label": "서울 같은 업종 대표 상권(매출 중간)", "distance_km": None}
    return {"code": None, "level": None, "label": None, "distance_km": None}
