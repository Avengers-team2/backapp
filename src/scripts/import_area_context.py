"""임대료·권리금·상권 안정성 데이터를 PostgreSQL 에 넣는다.

실행 (src 폴더에서):
    python -m scripts.import_area_context

- area_context_stat: app/data/analysis_result/merged_data.csv 의 최신 분기(20254)만 넣는다.
- rights_premium_stat: app/data/analysis_result/rights_premium_seoul.csv 의 권리금 수준_평균 (2022~2025)을 넣는다.
- 같은 분기·연도는 지우고 다시 넣는다. 여러 번 실행해도 중복되지 않는다. 원본 파일은 바꾸지 않는다.
"""
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, delete, func, insert, select

from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
from app.model.area_context_model import AreaContextStat, RightsPremiumStat

DATA_DIR = Path(__file__).resolve().parents[1] / "app" / "data" / "analysis_result"  # 백엔드 안의 데이터 폴더
MERGED_CSV = DATA_DIR / "merged_data.csv"
RIGHTS_CSV = DATA_DIR / "rights_premium_seoul.csv"
QUARTER = "20254"
BATCH_SIZE = 5000

MERGED_COLS = [
    "기준_년분기_코드", "상권_코드", "서비스_업종_코드", "행정동_코드", "행정동_임대료", "영역_면적",
    "점포_수", "유사_업종_점포_수", "상권_변화_지표", "운영_영업_개월_평균", "폐업_영업_개월_평균",
    "서울_운영_영업_개월_평균", "서울_폐업_영업_개월_평균",
    "시간대_00_06_유동인구_수", "시간대_06_11_유동인구_수", "시간대_11_14_유동인구_수",
    "시간대_14_17_유동인구_수", "시간대_17_21_유동인구_수", "시간대_21_24_유동인구_수",
    "당월_매출_금액", "상권_구분_코드", "폐업_률", "개업_률",
    "연령대_10_유동인구_수", "연령대_20_유동인구_수", "연령대_30_유동인구_수", "연령대_40_유동인구_수",
    "연령대_50_유동인구_수", "연령대_60_이상_유동인구_수",
    "월요일_유동인구_수", "화요일_유동인구_수", "수요일_유동인구_수", "목요일_유동인구_수",
    "금요일_유동인구_수", "토요일_유동인구_수", "일요일_유동인구_수",
]
AREA_TYPE_NAME = {"A": "골목상권", "D": "발달상권", "R": "전통시장", "U": "관광특구"}
CHANGE_NAME = {"HH": "정체", "LL": "다이나믹", "LH": "상권확장", "HL": "상권축소"}
AGE_KEYS = {"10": "연령대_10_유동인구_수", "20": "연령대_20_유동인구_수", "30": "연령대_30_유동인구_수",
            "40": "연령대_40_유동인구_수", "50": "연령대_50_유동인구_수", "60": "연령대_60_이상_유동인구_수"}
WEEKDAY_KEYS = {"월": "월요일_유동인구_수", "화": "화요일_유동인구_수", "수": "수요일_유동인구_수",
                "목": "목요일_유동인구_수", "금": "금요일_유동인구_수", "토": "토요일_유동인구_수",
                "일": "일요일_유동인구_수"}


def _json_num(v):
    """빈 값(NaN)은 None 으로. JSON 에는 NaN 을 넣을 수 없다."""
    return None if pd.isna(v) else float(v)


def load_context_rows() -> list[dict]:
    df = pd.read_csv(
        MERGED_CSV,
        encoding="utf-8-sig",
        usecols=MERGED_COLS,
        dtype={"상권_코드": str, "서비스_업종_코드": str, "행정동_코드": str, "기준_년분기_코드": str},
    )
    df = df[df["기준_년분기_코드"] == QUARTER]
    if df.duplicated(["상권_코드", "서비스_업종_코드"]).any():
        raise SystemExit("같은 (상권, 업종) 행이 중복되어 있습니다.")

    def opt(v):
        return None if pd.isna(v) else v

    rows = []
    for r in df.to_dict("records"):
        rows.append({
            "trdar_cd": r["상권_코드"],
            "industry_code": r["서비스_업종_코드"],
            "base_quarter": QUARTER,
            "dong_code": opt(r["행정동_코드"]),
            "dong_rent": opt(r["행정동_임대료"]),
            "area_m2": float(r["영역_면적"]),
            "store_count": int(r["점포_수"]),
            "similar_store_count": int(r["유사_업종_점포_수"]),
            "change_indicator": opt(r["상권_변화_지표"]),
            "operate_months": opt(r["운영_영업_개월_평균"]),
            "close_months": opt(r["폐업_영업_개월_평균"]),
            "seoul_operate_months": opt(r["서울_운영_영업_개월_평균"]),
            "seoul_close_months": opt(r["서울_폐업_영업_개월_평균"]),
            "traffic_dawn": float(r["시간대_00_06_유동인구_수"]),
            "traffic_morning": float(r["시간대_06_11_유동인구_수"]),
            "traffic_afternoon": float(r["시간대_11_14_유동인구_수"]) + float(r["시간대_14_17_유동인구_수"]),
            "traffic_evening": float(r["시간대_17_21_유동인구_수"]) + float(r["시간대_21_24_유동인구_수"]),
            "profile": {
                "매출": _json_num(r["당월_매출_금액"]),
                "폐업률": _json_num(r["폐업_률"]),
                "개업률": _json_num(r["개업_률"]),
                "상권구분": AREA_TYPE_NAME.get(str(r["상권_구분_코드"]), None),
                "연령": {k: _json_num(r[c]) for k, c in AGE_KEYS.items()},
                "요일": {k: _json_num(r[c]) for k, c in WEEKDAY_KEYS.items()},
            },
        })
    return rows


def load_rights_rows() -> list[dict]:
    df = pd.read_csv(RIGHTS_CSV, encoding="utf-8-sig")
    df = df[df["metric"] == "권리금 수준_평균"]
    return [
        {"year": int(r["year"]), "category": r["category"], "avg_manwon": float(r["value"])}
        for r in df.to_dict("records")
    ]


def main() -> None:
    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    AreaContextStat.__table__.create(engine, checkfirst=True)
    with engine.begin() as conn:  # 이미 만든 표에 시간대 유동인구 열 추가 (있으면 건너뜀)
        for col in ("traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening"):
            conn.exec_driver_sql(f"ALTER TABLE area_context_stat ADD COLUMN IF NOT EXISTS {col} NUMERIC(18,2)")
        conn.exec_driver_sql("ALTER TABLE area_context_stat ADD COLUMN IF NOT EXISTS profile JSON")
    RightsPremiumStat.__table__.create(engine, checkfirst=True)

    context = load_context_rows()
    rights = load_rights_rows()

    with engine.begin() as conn:
        conn.execute(delete(AreaContextStat).where(AreaContextStat.base_quarter == QUARTER))
        for i in range(0, len(context), BATCH_SIZE):
            conn.execute(insert(AreaContextStat), context[i:i + BATCH_SIZE])
        conn.execute(delete(RightsPremiumStat))
        conn.execute(insert(RightsPremiumStat), rights)
        n_context = conn.execute(select(func.count()).select_from(AreaContextStat)).scalar()
        n_rights = conn.execute(select(func.count()).select_from(RightsPremiumStat)).scalar()

    engine.dispose()
    print(f"상권 추가 특성: {len(context)}행 입력 (테이블 {n_context}행), 권리금: {len(rights)}행 입력 (테이블 {n_rights}행)")


if __name__ == "__main__":
    main()
