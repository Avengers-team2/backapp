import csv
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import median

# 분기별 실제 매출 (상권 x 소분류). 저장소에 이미 있는 파일을 그대로 읽는다
TREND_CSV_PATH = Path(__file__).resolve().parents[1] / "data" / "analysis_result" / "screen_trend.csv"
MIN_QUARTERS = 3  # 증감 비율을 구하려면 최소 분기 수 (분기 3개 = 증감 2번)


@lru_cache(maxsize=1)
def _series() -> dict[str, list[tuple[str, int]]]:
    """'상권코드|소분류코드' -> [(분기, 매출), ...] 분기 순서대로"""
    if not TREND_CSV_PATH.exists():
        return {}
    grouped: dict[str, list[tuple[str, int]]] = defaultdict(list)
    with open(TREND_CSV_PATH, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = f"{row['상권_코드'].strip()}|{row['서비스_업종_코드'].strip()}"
            grouped[key].append((row["기준_년분기_코드"].strip(), int(float(row["당월_매출_금액"] or 0))))
    for rows in grouped.values():
        rows.sort(key=lambda item: item[0])
    return dict(grouped)


def growth_ratio(trdar_cd: int | str, industry_cd: str) -> float | None:
    """다음 분기 / 이번 분기 매출 비율의 중앙값 (과거 분기 기준). 데이터가 부족하면 None."""
    rows = _series().get(f"{trdar_cd}|{industry_cd}")
    if not rows or len(rows) < MIN_QUARTERS:
        return None
    ratios = [later[1] / earlier[1] for earlier, later in zip(rows, rows[1:]) if earlier[1] > 0]
    if not ratios:
        return None
    return median(ratios)
