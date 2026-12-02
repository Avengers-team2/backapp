"""분석 결과 정보판 (info_panel) 과 참고 매출 (reference_sales) 계산.

프론트 타입(types/analysis.ts)의 키 이름 그대로 돌려준다. 데이터는 점수용 상권 특성 표(area_context_stat)에서 읽는다.

규칙 (제가 정한 기본값. 바꾸려면 말씀해 주세요)
- 비슷한 상권: 같은 업종 소분류를 하는 다른 상권 중, 시간대 합계 유동인구가 내 상권의 ±20% 이내인 곳.
  가까운 순으로 5곳을 보여준다.
- 참고 매출: 비슷한 상권들의 같은 업종 당월 매출의 중앙값과 25~75% 범위.
- 매출 수치는 기준 분기(직전 분기) 실제 데이터다. 예측값이 아니다.
"""
import statistics
from functools import lru_cache

from app.forecast.context import ContextData
from app.util.industry_map_util import label_by_code
from app.util.trdar_util import load_trdar_list

SIMILAR_BAND = 0.20       # 유동인구 차이 허용 범위 (±20%)
SIMILAR_TOP_N = 5
OTHER_TOP_N = 10

SLOTS = (("새벽", "새벽 00~06시"), ("오전", "오전 06~11시"), ("오후", "오후 11~17시"), ("저녁", "저녁 17~24시"))
AGE_LABEL = {"10": "10대", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60": "60대 이상"}
CHANGE_NAME = {"HH": "정체", "LL": "다이나믹", "LH": "상권확장", "HL": "상권축소"}
WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")


@lru_cache(maxsize=1)
def _area_names() -> dict[str, str]:
    return {a["code"]: a["name"] for a in load_trdar_list()}


def _traffic_total(row: dict) -> float | None:
    vals = [row.get(k) for k in ("traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening")]
    if any(v is None or v != v for v in vals):
        return None
    return float(sum(vals))


def _profile(row: dict) -> dict:
    return row.get("profile") or {}


def _name_share(name: str, value: float, total: float) -> dict | None:
    if total <= 0:
        return None
    return {"name": name, "share": round(value / total, 4)}


def _top_age(rows: list[dict]) -> dict | None:
    totals: dict[str, float] = {}
    for r in rows:
        for k, v in (_profile(r).get("연령") or {}).items():
            if v is not None:
                totals[k] = totals.get(k, 0.0) + v
    if not totals:
        return None
    grand = sum(totals.values())
    top = max(totals, key=totals.get)
    return _name_share(AGE_LABEL[top], totals[top], grand)


TRAFFIC_KEY = {"새벽": "traffic_dawn", "오전": "traffic_morning", "오후": "traffic_afternoon", "저녁": "traffic_evening"}


def _top_time(rows: list[dict]) -> dict | None:
    sums = {s: 0.0 for s, _ in SLOTS}
    for r in rows:
        for s, _ in SLOTS:
            v = r.get(TRAFFIC_KEY[s])
            if v is not None and v == v:
                sums[s] += float(v)
    grand = sum(sums.values())
    if grand <= 0:
        return None
    top = max(sums, key=sums.get)
    label = dict(SLOTS)[top]
    return _name_share(label, sums[top], grand)


def _area_profile(area_rows: list[dict], trdar: str) -> dict:
    first = area_rows[0]
    names = _area_names()
    total = sum(t for t in (_traffic_total(r) for r in area_rows[:1]) if t is not None)

    weekday = {d: 0.0 for d in WEEKDAYS}
    for r in area_rows[:1]:  # 유동인구는 상권 단위 값이라 한 줄만 쓴다
        for d, v in (_profile(r).get("요일") or {}).items():
            if v is not None:
                weekday[d] = float(v)
    week_total = sum(weekday.values())
    weekend = weekday["토"] + weekday["일"]

    stores = sum(r["store_count"] for r in area_rows)
    operate = next((r["operate_months"] for r in area_rows if r.get("operate_months") is not None), None)
    close = next((r["close_months"] for r in area_rows if r.get("close_months") is not None), None)
    change_code = next((r.get("change_indicator") for r in area_rows if r.get("change_indicator")), None)
    return {
        "areaName": names.get(trdar),
        "areaType": next((_profile(r).get("상권구분") for r in area_rows if _profile(r).get("상권구분")), None),
        "changeIndicator": None if not change_code else {
            "code": change_code, "name": CHANGE_NAME.get(change_code), "meaning": None,
        },
        "floatingPopulation": {
            "total": total or None,
            "topAgeGroup": _top_age(area_rows[:1]),
            "busiestTimeBand": _top_time(area_rows[:1]),
            "weekendShare": round(weekend / week_total, 4) if week_total > 0 else None,
        },
        "operatingMonthsAvg": float(operate) if operate is not None else None,
        "closedMonthsAvg": float(close) if close is not None else None,
        "industryCountInArea": len(area_rows),
        "storeCountInArea": int(stores),
    }


def _other_industries(area_rows: list[dict], my_code: str) -> dict | None:
    others = [r for r in area_rows if r["industry_code"] != my_code]
    if not others:
        return None
    others.sort(key=lambda r: (_profile(r).get("매출") is None, -(_profile(r).get("매출") or 0)))
    items = [{
        "industryCode": r["industry_code"],
        "industryName": label_by_code(r["industry_code"]),
        "sales": _profile(r).get("매출"),
        "storeCount": r["store_count"],
        "closeRate": _profile(r).get("폐업률"),
    } for r in others[:OTHER_TOP_N]]
    return {"basis": "sales", "items": items}


def _similar(ctx: ContextData, trdar: str, my_code: str, my_total: float) -> list[dict]:
    names = _area_names()
    band = my_total * SIMILAR_BAND
    cands = []
    for r in ctx.rows_by_industry.get(my_code, []):
        if r["trdar_cd"] == trdar:
            continue
        t = _traffic_total(r)
        if t is None or abs(t - my_total) > band:
            continue
        cands.append((abs(t - my_total), r, t))
    cands.sort(key=lambda x: x[0])
    return [{"row": r, "traffic": t, "name": names.get(r["trdar_cd"])} for _, r, t in cands]


def _similar_areas(cands: list[dict]) -> dict | None:
    if not cands:
        return None
    rows = [c["row"] for c in cands]
    closes = [_profile(r).get("폐업률") for r in rows if _profile(r).get("폐업률") is not None]
    opens = [_profile(r).get("개업률") for r in rows if _profile(r).get("개업률") is not None]
    store_counts = [r["store_count"] for r in rows]
    summary = {
        "basis": "sales",
        "count": len(rows),
        "closeRateAvg": round(statistics.fmean(closes), 2) if closes else None,
        "storeCountMedian": statistics.median(store_counts),
        "topCustomerAge": _top_age(rows),
        "topSalesTimeBand": _top_time(rows),
        "femaleShare": None,
        "openRateAvg": round(statistics.fmean(opens), 2) if opens else None,
        "franchiseShare": None,
    }
    top5 = [{
        "areaCode": c["row"]["trdar_cd"],
        "areaName": c["name"],
        "sales": _profile(c["row"]).get("매출"),
        "storeCount": c["row"]["store_count"],
        "closeRate": _profile(c["row"]).get("폐업률"),
        "openRate": _profile(c["row"]).get("개업률"),
        "floatingPopulation": c["traffic"],
    } for c in cands[:SIMILAR_TOP_N]]
    return {"summary": summary, "top5": top5}


def _reference_sales(cands: list[dict]) -> dict | None:
    sales = [_profile(c["row"]).get("매출") for c in cands]
    sales = [s for s in sales if s is not None]
    if not sales:
        return None
    sales.sort()
    n = len(sales)

    def pct(p: float) -> float:
        # 선형 보간 (numpy 기본과 같은 방식)
        k = (n - 1) * p
        lo, hi = int(k), min(int(k) + 1, n - 1)
        return sales[lo] + (sales[hi] - sales[lo]) * (k - lo)

    return {
        "median": round(statistics.median(sales)),
        "low": round(pct(0.25)),
        "high": round(pct(0.75)),
        "count": n,
        "basis": f"유동인구가 비슷한 상권 {n}곳의 같은 업종 당월 매출 중앙값과 25~75% 범위 (실제 데이터, 예측 아님)",
    }


def build_info(ctx: ContextData | None, trdar_cd: int, industry_code: str) -> tuple[dict | None, dict | None]:
    """(info_panel, reference_sales). 데이터가 없으면 (None, None)."""
    if ctx is None:
        return None, None
    trdar = str(trdar_cd)
    area_rows = ctx.rows_by_area.get(trdar)
    if not area_rows:
        return None, None

    my_total = _traffic_total(area_rows[0]) or 0.0
    cands = _similar(ctx, trdar, industry_code, my_total)

    info = {
        "industryName": label_by_code(industry_code),
        "areaProfile": _area_profile(area_rows, trdar),
        "otherIndustries": _other_industries(area_rows, industry_code),
        "similarAreas": _similar_areas(cands),
    }
    reference = _reference_sales(cands)
    return info, reference
