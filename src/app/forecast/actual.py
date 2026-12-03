"""주변 상권의 실제 분기 매출을 사용자가 고른 조건에 맞춰 계산한다 (예측 모델과 같은 기준으로 비교하기 위함).

- 데이터: screen_latest.csv 의 기준 분기 행 (상권 x 소분류)
- 조건 비중: 고른 요일·시간대·성별·연령대 매출 / 그 항목 전체 매출 (항목별로 따로 구한 뒤 곱한다)
  예) 실제 매출 x (고른 요일 비중) x (고른 시간대 비중) x (고른 성별 비중) x (고른 연령대 비중)
- 연령대: 청년 10~30대, 중년 40~50대, 장년 60대 이상 (프론트와 같은 기준)
- 시간대: 새벽 00~06, 오전 06~11, 오후 11~17, 저녁 17~24
"""
from functools import lru_cache

from app.forecast.repository import Condition

WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
DAY_COLS = {d: [f"{d}요일_매출_금액"] for d in WEEKDAYS}
SLOT_COLS = {
    "새벽": ["시간대_00~06_매출_금액"],
    "오전": ["시간대_06~11_매출_금액"],
    "오후": ["시간대_11~14_매출_금액", "시간대_14~17_매출_금액"],
    "저녁": ["시간대_17~21_매출_금액", "시간대_21~24_매출_금액"],
}
GENDER_COLS = {"남성": ["남성_매출_금액"], "여성": ["여성_매출_금액"]}
AGE_COLS = {
    "청년": ["연령대_10_매출_금액", "연령대_20_매출_금액", "연령대_30_매출_금액"],
    "중년": ["연령대_40_매출_금액", "연령대_50_매출_금액"],
    "장년": ["연령대_60_이상_매출_금액"],
}


def _sum_cols(row: dict, cols: list[str]) -> float:
    return sum(float(row[c] or 0) for c in cols)


def _share(row: dict, mapping: dict[str, list[str]], selected: tuple[str, ...]) -> float | None:
    """항목 전체 중 고른 값의 비중 (0~1). 전체가 0이면 None."""
    total = sum(_sum_cols(row, cols) for cols in mapping.values())
    if total <= 0:
        return None
    picked = sum(_sum_cols(row, mapping[k]) for k in selected if k in mapping)
    return picked / total


@lru_cache(maxsize=1)
def _latest_rows() -> dict[tuple[str, str], dict]:
    """(상권 코드, 소분류 코드) -> 기준 분기 한 행"""
    from app.service import analysis_insights as insights

    df = insights.latest()
    quarter = insights.latest_quarter()
    df = df[df["기준_년분기_코드"].astype(str).str.strip() == str(quarter)]
    out = {}
    for row in df.to_dict("records"):
        out[(str(row["상권_코드"]).strip(), str(row["서비스_업종_코드"]).strip())] = row
    return out


def condition_actual(trdar_cd: int | str, industry: str, cond: Condition) -> float | None:
    """한 상권·소분류의 실제 분기 매출 중 선택 조건에 해당하는 금액. 데이터가 없으면 None."""
    row = _latest_rows().get((str(trdar_cd), industry))
    if row is None or row.get("당월_매출_금액") is None:
        return None
    total = float(row["당월_매출_금액"])
    shares = [
        _share(row, DAY_COLS, cond.days),
        _share(row, SLOT_COLS, cond.slots),
        _share(row, GENDER_COLS, cond.genders),
        _share(row, AGE_COLS, cond.ages),
    ]
    if any(s is None for s in shares):
        return None
    value = total
    for s in shares:
        value *= s
    return value


def neighbor_condition_avg(ctx, trdar: int, industry: str, cond: Condition) -> tuple[int | None, str | None]:
    """주변 같은 소분류 상권들의 실제 분기 매출 평균 (선택 조건에 맞춘 값).
    같은 행정동 → 없으면 같은 구 → 없으면 서울 전체 순서로 넓힌다. 반환: (평균 원 단위, 범위 설명)."""
    if ctx is None:
        return None, None
    rows = ctx.rows_by_industry.get(industry, [])
    me = next((r for r in rows if str(r["trdar_cd"]) == str(trdar)), None)
    if me is None:
        return None, None
    my_dong = me.get("dong_code")
    others = {str(r["trdar_cd"]): r.get("dong_code") for r in rows if str(r["trdar_cd"]) != str(trdar)}

    levels = []
    if my_dong:
        levels.append(("같은 행정동", lambda d: d == my_dong))
        levels.append(("같은 구", lambda d: bool(d) and d[:5] == my_dong[:5]))
    levels.append(("서울 전체", lambda d: True))
    for label, ok in levels:
        values = []
        for t, dong in others.items():
            if not ok(dong):
                continue
            v = condition_actual(t, industry, cond)
            if v is not None:
                values.append(v)
        if values:
            return int(round(sum(values) / len(values))), f"{label} 상권 {len(values)}곳"
    return None, None


def seoul_average(ctx, industry: str, cond: Condition) -> tuple[int | None, int]:
    """서울 전체 같은 소분류 상권들의 실제 분기 매출 평균 (선택 조건 기준). (평균 원 단위, 상권 수)"""
    if ctx is None:
        return None, 0
    values = []
    for r in ctx.rows_by_industry.get(industry, []):
        v = condition_actual(str(r["trdar_cd"]), industry, cond)
        if v is not None:
            values.append(v)
    if not values:
        return None, 0
    return int(round(sum(values) / len(values))), len(values)
