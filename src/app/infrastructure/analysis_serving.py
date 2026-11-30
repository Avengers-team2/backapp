"""상권·업종 최근 분기 통계 조회

- 파일: src/app/data/analysis_result/area_industry_latest_quarter.csv (ML팀 요약 파일, 백엔드 안에 둔다)
- 행 = 상권 × 업종 한 조합 (키: 상권_코드, 서비스_업종_코드, 기준분기)
- 첫 조회 때 한 번만 읽어서 메모리에 올린다.
"""
from functools import lru_cache
from pathlib import Path

import pandas as pd

SERVING_CSV = Path(__file__).resolve().parents[1] / "data" / "analysis_result" / "latest_quarter_input.csv"

KEY_TRDAR = "상권_코드"
KEY_INDUSTRY = "서비스_업종_코드"
KEY_QUARTER = "기준분기"
KEY_COLS = (KEY_TRDAR, KEY_INDUSTRY, KEY_QUARTER)


class ServingDataMissing(RuntimeError):
    """요약 파일이 없거나 열이 맞지 않을 때"""


@lru_cache(maxsize=1)
def _table() -> pd.DataFrame:
    if not SERVING_CSV.exists():
        raise ServingDataMissing(f"상권 통계 파일이 없습니다: {SERVING_CSV}")
    df = pd.read_csv(SERVING_CSV, encoding="utf-8-sig", dtype={KEY_TRDAR: str, KEY_INDUSTRY: str, KEY_QUARTER: str})
    missing = [c for c in KEY_COLS if c not in df.columns]
    if missing:
        raise ServingDataMissing(f"상권 통계 파일에 키 열이 없습니다: {missing}")
    for c in df.columns:  # 키 열을 뺀 나머지는 숫자. ML팀 기준 빈칸은 없지만 혹시 있으면 0으로 둔다
        if c not in KEY_COLS:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    return df.set_index([KEY_TRDAR, KEY_INDUSTRY], drop=False)


def table() -> pd.DataFrame:
    """전체 통계 표 (키 열이 인덱스가 아닌 열로도 들어 있다). 업종별 비교에 쓴다"""
    return _table()


def base_quarter() -> str:
    """파일의 기준 분기 (예: '20254')"""
    return str(_table()[KEY_QUARTER].iloc[0])


def find_stats(trdar_cd: str, industry_cd: str) -> dict | None:
    """상권·업종 한 줄을 찾아 키 열을 뺀 나머지 값을 돌려준다. 없으면 None (데이터 없음)"""
    table = _table()
    key = (str(trdar_cd), str(industry_cd))
    if key not in table.index:
        return None
    row = table.loc[key]
    if isinstance(row, pd.DataFrame):  # 같은 조합이 여러 줄이면 첫 줄만 사용
        row = row.iloc[0]
    return {c: row[c] for c in table.columns if c not in KEY_COLS}
