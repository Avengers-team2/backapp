"""분석 결과 화면의 '추가 정보' 계산 (GET /analyses/{input_id}/insights)

데이터
- 최신 분기 화면용 파일: screen_latest.csv (상권 × 업종 한 줄, 최신 분기 전체 열)
- 최근 5분기 추세 파일: screen_trend.csv (상권 × 업종 × 분기, 핵심 숫자만)

규칙 (사용자 결정 없이 제가 정한 기본값. 바꾸고 싶으면 말해 주세요)
- 구 평균: 행정동 코드 앞 5자리를 자치구로 본다.
- 비슷한 상권 대신 '같은 구에서 점수가 높은 다른 업종'을 추천한다 (항목 점수는 analysis_scoring 과 같은 규칙).
- 예상 분기 추세와 추천 업종 점수는 모델 방식으로 다시 정하기 전까지 제외했다.
"""
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd


WEEKDAY_KO = {"월": "월요일", "화": "화요일", "수": "수요일", "목": "목요일", "금": "금요일", "토": "토요일", "일": "일요일"}
HOUR_LABELS = ["00~06", "06~11", "11~14", "14~17", "17~21", "21~24"]

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "analysis_result"
LATEST_CSV = DATA_DIR / "screen_latest.csv"
TREND_CSV = DATA_DIR / "screen_trend.csv"

KEY_TRDAR = "상권_코드"
KEY_INDUSTRY = "서비스_업종_코드"
KEY_QUARTER = "기준_년분기_코드"

GU_NAMES = {
    "11110": "종로구", "11140": "중구", "11170": "용산구", "11200": "성동구", "11215": "광진구",
    "11230": "동대문구", "11260": "중랑구", "11290": "성북구", "11305": "강북구", "11320": "도봉구",
    "11350": "노원구", "11380": "은평구", "11410": "서대문구", "11440": "마포구", "11470": "양천구",
    "11500": "강서구", "11530": "구로구", "11545": "금천구", "11560": "영등포구", "11590": "동작구",
    "11620": "관악구", "11650": "서초구", "11680": "강남구", "11710": "송파구", "11740": "강동구",
}

NUMERIC_EXCLUDE = {KEY_QUARTER, KEY_TRDAR, KEY_INDUSTRY, "상권_구분_코드_명", "상권_코드_명",
                   "서비스_업종_코드_명", "행정동_코드", "상권_변화_지표_명"}


def _read(path: Path, extra_str: tuple[str, ...] = ()) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"화면용 데이터 파일이 없습니다: {path}")
    df = pd.read_csv(path, encoding="utf-8-sig", dtype={KEY_TRDAR: str, KEY_INDUSTRY: str, KEY_QUARTER: str, "행정동_코드": str})
    for c in df.columns:
        if c not in NUMERIC_EXCLUDE and c not in extra_str:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    return df


@lru_cache(maxsize=1)
def latest() -> pd.DataFrame:
    df = _read(LATEST_CSV)
    df["구코드"] = df["행정동_코드"].str[:5]
    # 개업률·폐업률 = 개업(폐업) 점포 수 ÷ 같은 업종 점포 수 × 100, 소수점 한 자리.
    # (원본 CSV의 개업_률·폐업_률은 유사 업종 점포 수를 분모로 정수로 반올림된 값이라 쓰지 않는다)
    stores = df["점포_수"].replace(0, np.nan)
    df["개업률_동종"] = (df["개업_점포_수"] / stores * 100).round(1)
    df["폐업률_동종"] = (df["폐업_점포_수"] / stores * 100).round(1)
    return df


@lru_cache(maxsize=1)
def trend() -> pd.DataFrame:
    return _read(TREND_CSV)


def latest_quarter() -> str:
    return str(latest()[KEY_QUARTER].iloc[0])


def _safe_div(a: float, b: float) -> float | None:
    return None if b == 0 else float(a / b)


def area_industries(trdar_cd: str, my_industry_cd: str) -> dict | None:
    """이 상권에서 점포가 많은 업종 상위 10개와 선택 업종 순위"""
    rows = latest()
    area = rows[rows[KEY_TRDAR] == trdar_cd]
    if area.empty:
        return None
    total = float(area["점포_수"].sum())
    ranked = area.sort_values("점포_수", ascending=False).reset_index(drop=True)

    def item(rank: int, r) -> dict:
        return {
            "rank": rank,
            "industry_code": r[KEY_INDUSTRY],
            "industry_name": r["서비스_업종_코드_명"],
            "front_industry": None,
            "store_count": int(r["점포_수"]),
            "share": _safe_div(r["점포_수"], total),
            "open_rate": _num(r["개업률_동종"]),
            "close_rate": _num(r["폐업률_동종"]),
            "franchise_count": int(r["프랜차이즈_점포_수"]),
            "franchise_ratio": _safe_div(r["프랜차이즈_점포_수"], r["점포_수"]),
            "has_sales_data": True,
        }

    top = [item(i + 1, r) for i, r in ranked.head(10).iterrows()]
    mine = None
    for i, r in ranked.iterrows():
        if r[KEY_INDUSTRY] == my_industry_cd:
            mine = item(i + 1, r)
            break
    return {
        "total_store_count": int(total),
        "industry_kind_count": int(len(area)),
        "top": top,
        "my_industry": mine,
    }


def sales_trend(trdar_cd: str, industry_cd: str) -> list[dict] | None:
    """최근 5분기 실제 매출 (분기 합계)"""
    t = trend()
    s = t[(t[KEY_TRDAR] == trdar_cd) & (t[KEY_INDUSTRY] == industry_cd)].sort_values(KEY_QUARTER)
    if s.empty:
        return None
    return [{"quarter": r[KEY_QUARTER], "sales": float(r["당월_매출_금액"]), "kind": "actual"} for _, r in s.iterrows()]


def area_compare(trdar_cd: str, industry_cd: str) -> dict | None:
    """같은 업종 기준으로 이 상권을 구·서울 평균과 비교"""
    rows = latest()
    mine_rows = rows[(rows[KEY_TRDAR] == trdar_cd) & (rows[KEY_INDUSTRY] == industry_cd)]
    if mine_rows.empty:
        return None
    mine = mine_rows.iloc[0]
    gu = mine["구코드"]
    same_ind = rows[rows[KEY_INDUSTRY] == industry_cd]
    same_gu = same_ind[same_ind["구코드"] == gu]

    def metrics(df: pd.DataFrame) -> dict:
        n = max(len(df), 1)
        return {
            "매출": df["당월_매출_금액"].mean() if len(df) else None,
            "점포당 매출": (df["당월_매출_금액"] / df["점포_수"].replace(0, np.nan)).mean() if len(df) else None,
            "점포 수": df["점포_수"].mean() if len(df) else None,
            "폐업률": df["폐업률_동종"].mean() if len(df) else None,
            "개업률": df["개업률_동종"].mean() if len(df) else None,
            "유동인구": df["총_유동인구_수"].mean() if len(df) else None,
        }

    mine_m = {
        "매출": float(mine["당월_매출_금액"]),
        "점포당 매출": _safe_div(mine["당월_매출_금액"], mine["점포_수"]),
        "점포 수": float(mine["점포_수"]),
        "폐업률": _num(mine["폐업률_동종"]),
        "개업률": _num(mine["개업률_동종"]),
        "유동인구": float(mine["총_유동인구_수"]),
    }
    gu_m, seoul_m = metrics(same_gu), metrics(same_ind)
    units = {"매출": "원", "점포당 매출": "원", "점포 수": "개", "폐업률": "%", "개업률": "%", "유동인구": "명"}
    rows_out = [
        {"label": k, "unit": units[k], "mine": mine_m[k], "gu_average": gu_m[k], "seoul_average": seoul_m[k]}
        for k in units
    ]

    sales_sorted = same_gu.sort_values("당월_매출_금액", ascending=False).reset_index(drop=True)
    rank = int((sales_sorted["당월_매출_금액"] > mine["당월_매출_금액"]).sum()) + 1
    top_areas = [
        {
            "area_code": r[KEY_TRDAR],
            "area_name": r["상권_코드_명"],
            "sales": float(r["당월_매출_금액"]),
            "store_count": int(r["점포_수"]),
            "close_rate": float(r["폐업_률"]),
            "is_mine": r[KEY_TRDAR] == trdar_cd,
        }
        for _, r in sales_sorted.head(5).iterrows()
    ]
    return {
        "gu": GU_NAMES.get(gu),
        "gu_area_count": int(rows[rows["구코드"] == gu][KEY_TRDAR].nunique()),
        "seoul_area_count": int(rows[KEY_TRDAR].nunique()),
        "gu_rank": {"sales_rank": rank, "total": int(len(same_gu))},
        "rows": rows_out,
        "gu_top_areas": top_areas,
    }


def franchise_share(trdar_cd: str, industry_cd: str) -> dict | None:
    rows = latest()
    mine_rows = rows[(rows[KEY_TRDAR] == trdar_cd) & (rows[KEY_INDUSTRY] == industry_cd)]
    if mine_rows.empty:
        return None
    mine = mine_rows.iloc[0]
    same_ind = rows[rows[KEY_INDUSTRY] == industry_cd]
    seoul_ratio = _safe_div(same_ind["프랜차이즈_점포_수"].sum(), same_ind["점포_수"].sum())
    return {
        "franchise_store_count": int(mine["프랜차이즈_점포_수"]),
        "store_count": int(mine["점포_수"]),
        "ratio": _safe_div(mine["프랜차이즈_점포_수"], mine["점포_수"]),
        "seoul_average_ratio": seoul_ratio,
    }


def other_industry_codes(trdar_cd: str, my_industry_cd: str) -> list[str]:
    """이 상권에 있는 다른 업종 코드 목록 (추천 후보)"""
    rows = latest()
    area = rows[(rows[KEY_TRDAR] == trdar_cd) & (rows[KEY_INDUSTRY] != my_industry_cd)]
    return area.sort_values("점포_수", ascending=False)[KEY_INDUSTRY].tolist()


def latest_row(trdar_cd: str, industry_cd: str):
    rows = latest()
    hit = rows[(rows[KEY_TRDAR] == trdar_cd) & (rows[KEY_INDUSTRY] == industry_cd)]
    return None if hit.empty else hit.iloc[0]


def open_close_trend(trdar_cd: str, industry_cd: str) -> list[dict] | None:
    """최근 4분기 개업·폐업 점포 수"""
    t = trend()
    s = t[(t[KEY_TRDAR] == trdar_cd) & (t[KEY_INDUSTRY] == industry_cd)].sort_values(KEY_QUARTER).tail(4)
    if s.empty:
        return None
    return [
        {"quarter": r[KEY_QUARTER], "open": int(r["개업_점포_수"]), "close": int(r["폐업_점포_수"])}
        for _, r in s.iterrows()
    ]


def area_industry_list(trdar_cd: str) -> list[dict]:
    """입력 화면 업종 선택용: 이 상권에 데이터가 있는 업종 목록 (모두 점수 분석 가능)"""
    rows = latest()
    area = rows[rows[KEY_TRDAR] == trdar_cd].sort_values("점포_수", ascending=False)
    return [
        {"industryCode": r[KEY_INDUSTRY], "industryName": r["서비스_업종_코드_명"], "status": "analyzed"}
        for _, r in area.iterrows()
    ]


def industry_name(industry_cd: str) -> str | None:
    rows = latest()
    hit = rows[rows[KEY_INDUSTRY] == industry_cd]
    return None if hit.empty else str(hit["서비스_업종_코드_명"].iloc[0])


WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
SALES_HOUR = {"00~06": "시간대_00~06_매출_금액", "06~11": "시간대_06~11_매출_금액", "11~14": "시간대_11~14_매출_금액",
              "14~17": "시간대_14~17_매출_금액", "17~21": "시간대_17~21_매출_금액", "21~24": "시간대_21~24_매출_금액"}
SALES_AGE = {"10": "연령대_10_매출_금액", "20": "연령대_20_매출_금액", "30": "연령대_30_매출_금액",
             "40": "연령대_40_매출_금액", "50": "연령대_50_매출_금액", "60_이상": "연령대_60_이상_매출_금액"}
TRAFFIC_AGE = {"10": "연령대_10_유동인구_수", "20": "연령대_20_유동인구_수", "30": "연령대_30_유동인구_수",
               "40": "연령대_40_유동인구_수", "50": "연령대_50_유동인구_수", "60_이상": "연령대_60_이상_유동인구_수"}
TRAFFIC_HOUR = {"00~06": "시간대_00_06_유동인구_수", "06~11": "시간대_06_11_유동인구_수", "11~14": "시간대_11_14_유동인구_수",
                "14~17": "시간대_14_17_유동인구_수", "17~21": "시간대_17_21_유동인구_수", "21~24": "시간대_21_24_유동인구_수"}


def _num(v):
    if v is None or v != v:
        return None
    return float(v)


def result_detail(trdar_cd: str, industry_cd: str) -> dict | None:
    detail = _result_detail(trdar_cd, industry_cd)
    if detail is not None:
        detail["risks"], detail["improvements"] = _advice(detail)
    return detail


def _result_detail(trdar_cd: str, industry_cd: str) -> dict | None:
    """분석 결과 화면 그래프용 값 (최신 분기, 같은 상권·같은 업종). 모델 예측이 아니라 실데이터다.
    데이터가 없으면 None."""
    rows = latest()
    hit = rows[(rows[KEY_TRDAR] == trdar_cd) & (rows[KEY_INDUSTRY] == industry_cd)]
    if hit.empty:
        return None
    r = hit.iloc[0]

    t = trend()
    tr = t[(t[KEY_TRDAR] == trdar_cd) & (t[KEY_INDUSTRY] == industry_cd)].sort_values(KEY_QUARTER).tail(4)
    open_close = [{"quarter": q, "open": _num(o), "close": _num(c)}
                  for q, o, c in zip(tr[KEY_QUARTER], tr["개업_점포_수"], tr["폐업_점포_수"])]

    return {
        "store_count": _num(r["점포_수"]),
        "similar_store_count": _num(r["유사_업종_점포_수"]),
        "sales_by_weekday": {d: _num(r[f"{d}요일_매출_금액"]) for d in WEEKDAYS},
        "sales_by_hour": {k: _num(r[c]) for k, c in SALES_HOUR.items()},
        "customer_by_age": {k: _num(r[c]) for k, c in SALES_AGE.items()},
        "customer_by_gender": {"여": _num(r["여성_매출_금액"]), "남": _num(r["남성_매출_금액"])},
        "foot_traffic": {
            "age": {k: _num(r[c]) for k, c in TRAFFIC_AGE.items()},
            "hour": {k: _num(r[c]) for k, c in TRAFFIC_HOUR.items()},
            "weekday": {d: _num(r[f"{d}요일_유동인구_수"]) for d in WEEKDAYS},
        },
        "open_close_trend": open_close,
    }


def _share_top(d: dict) -> tuple[str, float] | None:
    vals = {k: v for k, v in d.items() if v}
    total = sum(vals.values())
    if not vals or total <= 0:
        return None
    top = max(vals, key=vals.get)
    return top, vals[top] / total


def _advice(detail: dict) -> tuple[list[str], list[str]]:
    """위험 요인·개선 방향 문장 (규칙은 아래 기준 숫자로 정한다)"""
    risks, improvements = [], []

    # 위험 1: 최근 분기 폐업 점포가 개업 점포보다 많으면
    trend = detail.get("open_close_trend") or []
    if trend and trend[-1]["open"] is not None and trend[-1]["close"] is not None:
        last = trend[-1]
        if last["close"] > last["open"]:
            risks.append(f"최근 분기({last['quarter']}) 폐업 점포 {int(last['close'])}개가 개업 점포 {int(last['open'])}개보다 많습니다.")

    # 위험 2: 같은 업종 점포가 50개 이상이면 경쟁이 많다고 본다 (기준 숫자)
    stores = detail.get("store_count") or 0
    if stores >= 50:
        risks.append(f"같은 업종 점포가 {int(stores)}개로 경쟁이 많은 상권입니다.")

    # 개선 1: 매출이 가장 큰 시간대에 집중하기
    hour = _share_top(detail.get("sales_by_hour") or {})
    if hour:
        improvements.append(f"매출이 가장 많은 시간대는 {hour[0]}시 (전체의 {hour[1] * 100:.0f}%)입니다. 운영 시간을 이 시간에 맞추는 것을 검토하세요.")

    # 개선 2: 손님이 가장 많은 연령대에 맞추기
    age = _share_top(detail.get("customer_by_age") or {})
    if age:
        improvements.append(f"매출이 가장 큰 손님은 {age[0].replace('_이상', ' 이상')}대 (전체의 {age[1] * 100:.0f}%)입니다. 메뉴와 홍보를 이 연령에 맞추세요.")

    # 개선 3: 주말 매출 비중이 20% 미만이면 주말 운영을 검토 (기준 숫자)
    wd = detail.get("sales_by_weekday") or {}
    total = sum(v for v in wd.values() if v)
    if total > 0:
        weekend = ((wd.get("토") or 0) + (wd.get("일") or 0)) / total
        if weekend < 0.2:
            improvements.append(f"주말 매출 비중이 {weekend * 100:.0f}%로 낮습니다. 주말 운영이나 프로모션을 검토해 볼 만합니다.")

    return risks, improvements
