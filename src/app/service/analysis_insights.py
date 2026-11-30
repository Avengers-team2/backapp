"""분석 결과 화면의 '추가 정보' 계산 (GET /analyses/{input_id}/insights)

데이터
- 최신 분기 화면용 파일: screen_latest.csv (상권 × 업종 한 줄, 최신 분기 전체 열)
- 최근 5분기 추세 파일: screen_trend.csv (상권 × 업종 × 분기, 핵심 숫자만)
- 모델 입력 통계: find_stats (ML팀 요약 파일)

규칙 (사용자 결정 없이 제가 정한 기본값. 바꾸고 싶으면 말해 주세요)
- 구 평균: 행정동 코드 앞 5자리를 자치구로 본다.
- 비슷한 상권 대신 '같은 구에서 점수가 높은 다른 업종'을 추천한다 (항목 점수는 analysis_scoring 과 같은 규칙).
- 예상 분기 추세(forecast)는 모델이 다음 분기 한 점만 주므로 지금은 빈 값으로 둔다.
"""
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from app.infrastructure.analysis_model import AGE_POP_KEY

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
            "open_rate": float(r["개업_률"]),
            "close_rate": float(r["폐업_률"]),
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
            "폐업률": df["폐업_률"].mean() if len(df) else None,
            "개업률": df["개업_률"].mean() if len(df) else None,
            "유동인구": df["총_유동인구_수"].mean() if len(df) else None,
        }

    mine_m = {
        "매출": float(mine["당월_매출_금액"]),
        "점포당 매출": _safe_div(mine["당월_매출_금액"], mine["점포_수"]),
        "점포 수": float(mine["점포_수"]),
        "폐업률": float(mine["폐업_률"]),
        "개업률": float(mine["개업_률"]),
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


def age_sales_sum(trdar_cd: str, industry_cd: str, ages: list[str]) -> float | None:
    """고른 연령들의 현재 분기 매출 합 (예측 매출과 같은 기준). 매출이 없으면 None"""
    row = latest_row(trdar_cd, industry_cd)
    if row is None:
        return None
    total = sum(float(row[f"연령대_{AGE_POP_KEY[a]}_매출_금액"]) for a in ages)
    return total if total > 0 else None


def detail_extras(trdar_cd: str, industry_cd: str, predicted_sales: float | None, ages: list[str]) -> dict:
    """결과 화면용 추가 값 (현재 매출, 변화율, 요일·시간대 매출, 손님 구성, 개업·폐업 추이).
    값이 없으면 None 으로 둔다 (0 으로 채우지 않는다)."""
    row = latest_row(trdar_cd, industry_cd)
    if row is None:
        return {}
    age_now = age_sales_sum(trdar_cd, industry_cd, ages)
    change = (predicted_sales / age_now - 1) if (predicted_sales is not None and age_now) else None
    return {
        "current_sales": float(row["당월_매출_금액"]),  # 상권 전체 기준
        "current_sales_age": age_now,  # 선택 연령 기준 (예측 매출과 같은 기준)
        "prediction_basis": "선택한 연령 기준",
        "sales_change_rate": change,  # 선택 연령 예측 vs 같은 연령의 현재 매출
        "sales_by_weekday": {k: float(row[f"{d}_매출_금액"]) for k, d in WEEKDAY_KO.items()},
        "sales_by_hour": {h: float(row[f"시간대_{h}_매출_금액"]) for h in HOUR_LABELS},
        "customer_by_age": {k: float(row[f"연령대_{k}_매출_건수"]) for k in AGE_POP_KEY.values()},
        "customer_by_gender": {"여": float(row["여성_매출_건수"]), "남": float(row["남성_매출_건수"])},
        "open_close_trend": open_close_trend(trdar_cd, industry_cd),
    }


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
