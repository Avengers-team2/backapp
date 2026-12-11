"""상권 매출 예측과 점수 계산 (분석 엔진).

이 파일 한 곳에 모든 계산이 들어 있다. 아래 순서로 나뉘어 있다.
  1. 설정 → 2. 업종 묶음 → 3. 예측 표 조회 → 4. 점수용 데이터 → 5. 모델 불러오기
  → 6. 모델 입력과 예측 → 7. 상권·업종 목록 → 8. 업종별 예측 표 → 9. 대체 상권
  → 10. 실제 매출 → 11. 정보판 → 12. 점수 계산 → 13. 예측 실행 (진입점)

진입점: run_forecast(), build_condition(), load_context(), load_model(), resolve_area(), condition_actual() 등
"""
from abc import ABC, abstractmethod
from contextlib import closing
from dataclasses import dataclass
from dataclasses import dataclass, replace, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import itertools
import math
import os
import sqlite3
import statistics
import numpy as np
import pandas as pd

from app.util.history_growth_util import growth_ratio
from app.util.industry_map_util import label_by_code
from app.util.trdar_geo_util import get_trdar_center
from app.util.trdar_util import load_trdar_list


# ======================================================================
# 설정 (경로, 버전, 기본값)  (config.py)
# ======================================================================
APP_DIR = Path(__file__).resolve().parents[1]  # src/app (이 파일은 app/service 안에 있다)

# 예측표 DB (SQLite, 테이블 조합_예측)
PREDICTION_TABLE = "조합_예측"

# 모델 파일 (최종모델4·15: 소분류 63개, 최근 분기 가중치 학습). torch 로 저장된 dict 안에 XGBoost 모델 바이트가 들어 있다.
MODEL_PATH = Path(os.getenv("FORECAST_MODEL_PATH", APP_DIR / "weights" / "final_model4_15.pth"))
MODEL_TAG = "model4_15"

# 업종별 예측 표를 저장하는 폴더 (모델이 바뀌면 MODEL_TAG 를 바꾼다)
LIVE_DIR = APP_DIR / "data" / "analysis_result" / "live"

# analysis 테이블에 저장하는 모델 버전 (30자 이내). 이 값이 다르면 옛 결과로 보고 다시 계산한다.
MODEL_VERSION = "forecast-07c-v24"  # v24: 예측·실제·주변 매출을 모두 가게 1곳당(÷ 점포 수)으로 통일, 주변 기준은 중간값. v23: 매출 잠재력 근거에서 주변 매출 비교 줄 제거. v22: 주변 같은 업종 매출 기준을 평균 → 중간값으로 변경 (대형 상권이 평균을 끌어올림). v21: 매출 잠재력 점수·예측 매출 근거를 화면 '예측 매출'과 같은 기준(실제 × 증감 비율)으로 계산, 주변 평균 % 비교 문구 제거, 경쟁 점수를 상권 단위로 변경. v20: 정보판·점수는 최신 분기 줄만 사용 (분기 중복 제거), 다른 업종 폐업률도 계산값 사용. v19: 경쟁 점수 = 행정동 순위 점수와 점포당 유동인구 점수의 평균. v18:정보판 개업률·폐업률을 개업(폐업) 점포 수 ÷ 점포 수 × 100 으로 직접 계산 (profile 의 반올림 값 사용 안 함). v17: ×100 제거. v15: 모델 최종모델4·15로 교체 (최근 분기 가중치 학습). v14: 고객층(연령 10년 단위·비선택 구간 0.3 반영), 안정성(서울 평균 대비 비율), 근거 문장 정리. v13: 시간대 점수에 경쟁 감점 반영. v12: 위험·개선 문장 추가. v11: analysis_result_detail 추가. v10: 예산 금액 10만원 단위 표기. v9: 정보판(info_panel), 참고 매출 추가. v8: 예산 = 보증금(12개월)+인테리어+권리금, 점수 구간 변경. v7: 매출 근거에 주변 평균, 예산 문구. v6: 시간대=유동인구, 고객층=업종 평균 비교, 총점 가중 평균 (옛 결과는 다시 계산한다)

# 점수 구간 기준. 팀이 정하기 전까지 비워 둔다. (항목별 몇 % 이상이면 몇 점인지)
SCORE_CRITERIA: dict = {}


# ======================================================================
# 업종 묶음 (소분류 → 11개 묶음)  (industry_group.py)
# ======================================================================
def _codes(start: int, end_number: int) -> tuple[str, ...]:
    """CS100001 ~ CS100010 처럼 연속된 코드 범위를 만든다"""
    return tuple(f"CS{number:06d}" for number in range(start, end_number + 1))


GROUPS: dict[str, tuple[str, ...]] = {
    "음식": _codes(100001, 100010),
    "교육": ("CS200001", "CS200002", "CS200003", "CS200005"),
    "보건": ("CS200006", "CS200007", "CS200008"),
    "여가오락": ("CS200016", "CS200017", "CS200019", "CS200024", "CS200037"),
    "생활서비스": ("CS200025", "CS200026", "CS200028", "CS200029", "CS200030", "CS200031", "CS200032"),
    "숙박부동산": ("CS200033", "CS200034", "CS200036"),
    "식료품편의점": ("CS300001", "CS300002", "CS300006", "CS300007", "CS300008", "CS300009", "CS300010"),
    "의류잡화": ("CS300011", "CS300014", "CS300015", "CS300016", "CS300017"),
    "전자건강미용": ("CS300003", "CS300004", "CS300032", "CS300018", "CS300019", "CS300022"),
    "생활취미": ("CS300020", "CS300021", "CS300024", "CS300026", "CS300025", "CS300028", "CS300029", "CS300043"),
    "생활주거": ("CS300031", "CS300033", "CS300035", "CS300036", "CS300027"),
}

_CODE_TO_GROUP: dict[str, str] = {code: group for group, codes in GROUPS.items() for code in codes}


def group_of(industry_code: str) -> str | None:
    """소분류 코드 -> 업종 묶음 이름. 목록에 없으면 None"""
    return _CODE_TO_GROUP.get(industry_code)


def all_codes() -> list[str]:
    """지원하는 소분류 코드 전체 (묶음 순서대로)"""
    return list(_CODE_TO_GROUP.keys())


# ======================================================================
# 예측 표 조회 (조건, 저장소)  (repository.py)
# ======================================================================
@dataclass(frozen=True)
class Condition:
    """선택한 조건. 서비스 단계에서 빈 선택을 전체 목록으로 채워서 넘긴다."""
    days: tuple[str, ...]      # 요일: 월~일
    slots: tuple[str, ...]     # 시간대: 새벽/오전/오후/저녁
    genders: tuple[str, ...]   # 성별: 남성/여성
    ages: tuple[str, ...]      # 연령대: 청년/중년/장년
    # 아래는 점수 계산용. 사용자가 실제로 고른 경우에만 True 이다 (빈 선택·상관없음은 False)
    slots_chosen: bool = True
    customer_chosen: bool = True
    slot_label: str = ""       # 근거 문장용 시간대 이름 (예: "오전·오후")
    customer_label: str = ""   # 근거 문장용 고객층 이름 (예: "여성 청년")


class PredictionRepository(ABC):
    @abstractmethod
    def quarter(self) -> str | None:
        """예측 분기 (예: '20261')"""

    @abstractmethod
    def area_group_exists(self, trdar_cd: int, group: str) -> bool:
        """이 상권에 이 업종 묶음의 예측 행이 있는지"""

    @abstractmethod
    def area_sum(self, trdar_cd: int, group: str, cond: Condition) -> tuple[float, int]:
        """선택 조건 조합들의 예측_매출 합계(0 미만이면 0)와 조합 수"""

    @abstractmethod
    def dong_of(self, trdar_cd: int, group: str) -> str | None:
        """이 상권의 행정동 코드 (없으면 None)"""

    @abstractmethod
    def neighbor_sums(self, dong: str, group: str, exclude_trdar: int, cond: Condition) -> list[float]:
        """같은 행정동·같은 업종 묶음의 다른 상권들 각각의 선택 조건 합계 목록"""

    @abstractmethod
    def groups_for_area(self, trdar_cd: int) -> set[str]:
        """이 상권에 예측 행이 있는 업종 묶음 이름들"""

    @abstractmethod
    def all_area_codes(self) -> set[str]:
        """예측 데이터가 있는 상권 코드 전체"""

    @abstractmethod
    def group_area_sums(self, group: str, cond: Condition) -> dict[int, float]:
        """업종 묶음의 상권별 선택 조건 합계 (같은 업종 상권끼리 비교할 때 쓴다)"""

    @abstractmethod
    def group_customer_shares(self, group: str, genders: tuple[str, ...], ages: tuple[str, ...]) -> dict[int, float]:
        """상권별 전체 예측 매출 중 선택 성별·연령대의 비중 (0~1). 합계가 0인 상권은 뺀다"""

    @abstractmethod
    def group_slot_shares(self, group: str, slots: tuple[str, ...]) -> dict[int, float]:
        """상권별 전체 예측 매출 중 선택 시간대의 비중 (0~1). 합계가 0인 상권은 뺀다"""

    @abstractmethod
    def area_breakdown(self, trdar_cd: int, group: str, column: str) -> dict[str, float]:
        """이 상권의 항목별 예측 매출 비중 (column: 시간대 / 성별 / 연령대). 값 -> 비중 (0~1)"""

    @abstractmethod
    def group_breakdown(self, group: str, column: str) -> dict[str, float]:
        """업종 묶음 전체의 항목별 예측 매출 비중 (업종 평균 구성)"""


def _in_clause(column: str, values: tuple[str, ...]) -> tuple[str, list[str]]:
    marks = ",".join("?" for _ in values)
    return f"{column} IN ({marks})", list(values)


class SqlitePredictionRepository(PredictionRepository):
    def __init__(self, path: Path):
        self.path = path
        self._area_cache: set[str] | None = None

    def _connect(self) -> sqlite3.Connection:
        if not self.path.exists():
            raise FileNotFoundError(f"예측표 DB 파일이 없습니다: {self.path}")
        # 읽기 전용으로 연다 (DB 값을 바꾸지 않는다)
        return sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)

    @staticmethod
    def _where(cond: Condition) -> tuple[str, list[str]]:
        parts: list[str] = []
        params: list[str] = []
        for column, values in (("요일", cond.days), ("시간대", cond.slots), ("성별", cond.genders), ("연령대", cond.ages)):
            clause, clause_params = _in_clause(column, values)
            parts.append(clause)
            params += clause_params
        return " AND ".join(parts), params

    def quarter(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT 예측_분기 FROM {PREDICTION_TABLE} LIMIT 1").fetchone()
        return None if row is None else str(row[0])

    def area_group_exists(self, trdar_cd: int, group: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM {PREDICTION_TABLE} WHERE 상권_코드 = ? AND 업종_묶음 = ? LIMIT 1",
                (trdar_cd, group),
            ).fetchone()
        return row is not None

    def area_sum(self, trdar_cd: int, group: str, cond: Condition) -> tuple[float, int]:
        where, params = self._where(cond)
        with self._connect() as conn:
            total, count = conn.execute(
                f"SELECT COALESCE(MAX(0, SUM(예측_매출)), 0), COUNT(*) FROM {PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? AND {where}",
                [trdar_cd, group, *params],
            ).fetchone()
        return float(total), int(count)

    def dong_of(self, trdar_cd: int, group: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT 행정동_코드 FROM {PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? AND 행정동_코드 IS NOT NULL LIMIT 1",
                (trdar_cd, group),
            ).fetchone()
        return None if row is None else str(row[0])

    def neighbor_sums(self, dong: str, group: str, exclude_trdar: int, cond: Condition) -> list[float]:
        where, params = self._where(cond)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT MAX(0, SUM(예측_매출)) FROM {PREDICTION_TABLE} "
                f"WHERE 행정동_코드 = ? AND 업종_묶음 = ? AND 상권_코드 != ? AND {where} "
                f"GROUP BY 상권_코드",
                [dong, group, exclude_trdar, *params],
            ).fetchall()
        return [float(row[0]) for row in rows]

    def groups_for_area(self, trdar_cd: int) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT 업종_묶음 FROM {PREDICTION_TABLE} WHERE 상권_코드 = ?",
                (trdar_cd,),
            ).fetchall()
        return {row[0] for row in rows}

    def all_area_codes(self) -> set[str]:
        if self._area_cache is None:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT DISTINCT 상권_코드 FROM {PREDICTION_TABLE}").fetchall()
            self._area_cache = {str(row[0]) for row in rows}
        return set(self._area_cache)

    def group_area_sums(self, group: str, cond: Condition) -> dict[int, float]:
        where, params = self._where(cond)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT 상권_코드, MAX(0, SUM(예측_매출)) FROM {PREDICTION_TABLE} "
                f"WHERE 업종_묶음 = ? AND {where} GROUP BY 상권_코드",
                [group, *params],
            ).fetchall()
        return {int(row[0]): float(row[1]) for row in rows}

    def group_customer_shares(self, group: str, genders: tuple[str, ...], ages: tuple[str, ...]) -> dict[int, float]:
        g_clause, g_params = _in_clause("성별", genders)
        a_clause, a_params = _in_clause("연령대", ages)
        return self._shares(group, f"({g_clause} AND {a_clause})", [*g_params, *a_params])

    def group_slot_shares(self, group: str, slots: tuple[str, ...]) -> dict[int, float]:
        s_clause, s_params = _in_clause("시간대", slots)
        return self._shares(group, s_clause, s_params)

    def group_breakdown(self, group: str, column: str) -> dict[str, float]:
        if column not in ("시간대", "성별", "연령대"):
            raise ValueError(column)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {column}, MAX(0, SUM(예측_매출)) FROM {PREDICTION_TABLE} "
                f"WHERE 업종_묶음 = ? GROUP BY {column}",
                (group,),
            ).fetchall()
        total = sum(float(value or 0) for _, value in rows)
        if total <= 0:
            return {}
        return {str(category): float(value or 0) / total for category, value in rows}

    def area_breakdown(self, trdar_cd: int, group: str, column: str) -> dict[str, float]:
        if column not in ("시간대", "성별", "연령대"):
            raise ValueError(column)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {column}, MAX(0, SUM(예측_매출)) FROM {PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? GROUP BY {column}",
                (trdar_cd, group),
            ).fetchall()
        total = sum(float(value or 0) for _, value in rows)
        if total <= 0:
            return {}
        return {str(category): float(value or 0) / total for category, value in rows}

    def _shares(self, group: str, cond_sql: str, params: list[str]) -> dict[int, float]:
        """상권별 (조건에 맞는 합계 / 전체 합계). CASE 식의 ? 값을 앞에, 업종 묶음 값을 뒤에 넣는다."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT 상권_코드, MAX(0, SUM(CASE WHEN {cond_sql} THEN 예측_매출 ELSE 0 END)), MAX(0, SUM(예측_매출)) "
                f"FROM {PREDICTION_TABLE} WHERE 업종_묶음 = ? GROUP BY 상권_코드",
                [*params, group],
            ).fetchall()
        out: dict[int, float] = {}
        for trdar, part_total, whole_total in rows:
            if whole_total and whole_total > 0:
                out[int(trdar)] = float(part_total or 0) / float(whole_total)
        return out


# ======================================================================
# 점수용 데이터 (임대료, 점포 수, 권리금, 유동인구)  (context.py)
# ======================================================================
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
    # (행정동 코드, 소분류 코드) -> 점포 수 합. 경쟁 환경 비교는 소분류 단위로 한다
    dong_code_totals: dict[tuple[str, str], int] = field(default_factory=dict)


def _weighted_mean(pairs: list[tuple[float | None, int]]) -> float | None:
    usable = [(value, weight) for value, weight in pairs if value is not None]
    if not usable:
        return None
    total_weight = sum(weight for _, weight in usable)
    if total_weight > 0:
        return sum(value * weight for value, weight in usable) / total_weight
    return sum(value for value, _ in usable) / len(usable)


def build_context(rows: list[dict], rights_rows: list[dict]) -> ContextData:
    """DB 행(dict)을 점수 계산용 구조로 묶는다. 테스트에서도 같은 함수를 쓴다."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        group = group_of(row["industry_code"])
        if group is None:
            continue
        grouped.setdefault((row["trdar_cd"], group), []).append(row)

    by_area_group: dict[tuple[str, str], AreaGroupContext] = {}
    dong_totals: dict[tuple[str, str], int] = {}
    for (trdar, group), items in grouped.items():
        first = items[0]
        stores = sum(row["store_count"] for row in items)
        by_area_group[(trdar, group)] = AreaGroupContext(
            dong_code=first["dong_code"],
            dong_rent=first["dong_rent"],
            area_m2=float(first["area_m2"]),
            store_count=stores,
            operate_months=_weighted_mean([(row["operate_months"], row["store_count"]) for row in items]),
            close_months=_weighted_mean([(row["close_months"], row["store_count"]) for row in items]),
            seoul_operate_months=_weighted_mean([(row["seoul_operate_months"], 1) for row in items]),
            seoul_close_months=_weighted_mean([(row["seoul_close_months"], 1) for row in items]),
            traffic={"새벽": first.get("traffic_dawn"), "오전": first.get("traffic_morning"),
                     "오후": first.get("traffic_afternoon"), "저녁": first.get("traffic_evening")},
        )
        sales_values = [(row.get("profile") or {}).get("매출") for row in items]
        sales_total = sum(value for value in sales_values if value is not None)
        has_sales = any(value is not None for value in sales_values)
        by_area_group[(trdar, group)] = replace(
            by_area_group[(trdar, group)],
            sales_per_store=(sales_total / stores) if has_sales and stores > 0 else None,
            sales_total=sales_total if has_sales else None)
        dong = first["dong_code"]
        if dong is not None:
            dong_totals[(dong, group)] = dong_totals.get((dong, group), 0) + stores

    latest_year = max((row["year"] for row in rights_rows), default=None)
    rights = {row["category"]: float(row["avg_manwon"]) for row in rights_rows if row["year"] == latest_year}
    rows_by_area: dict[str, list[dict]] = {}
    rows_by_industry: dict[str, list[dict]] = {}
    for row in rows:
        row = dict(row, sales=(row.get("profile") or {}).get("매출"))  # 소분류 매출 (점포당 매출 계산용)
        rows_by_area.setdefault(row["trdar_cd"], []).append(row)
        rows_by_industry.setdefault(row["industry_code"], []).append(row)
    dong_code_totals: dict[tuple[str, str], int] = {}
    for row in rows:
        if row["dong_code"] is not None:
            key = (row["dong_code"], row["industry_code"])
            dong_code_totals[key] = dong_code_totals.get(key, 0) + row["store_count"]
    return ContextData(by_area_group, dong_totals, rights, rows_by_area, rows_by_industry, dong_code_totals)


@lru_cache(maxsize=1)
def load_context() -> ContextData:
    """PostgreSQL 에서 한 번만 읽어 메모리에 둔다."""
    from sqlalchemy import create_engine, func, select

    from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
    from app.model.area_context_model import AreaContextStat, RightsPremiumStat
    from app.model.area_industry_stat_model import AreaIndustryStat

    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            # 최신 분기 줄만 읽는다 (분기마다 한 줄이라 전부 읽으면 같은 상권이 여러 번 들어간다)
            latest = conn.execute(select(func.max(AreaContextStat.base_quarter))).scalar()
            rows = [dict(row._mapping) for row in conn.execute(
                select(AreaContextStat).where(AreaContextStat.base_quarter == latest))] if latest else []
            rights = [dict(row._mapping) for row in conn.execute(select(RightsPremiumStat))]
            industry_stats = [dict(row._mapping) for row in conn.execute(
                select(AreaIndustryStat).where(AreaIndustryStat.base_quarter == latest))] if latest else []
    finally:
        engine.dispose()

    def _num(value):
        """DB 의 NaN(빈 값)은 None 으로 바꾼다"""
        if value is None:
            return None
        value = float(value)
        return None if value != value else value

    for row in rows:
        for key in ("dong_rent", "operate_months", "close_months", "seoul_operate_months", "seoul_close_months",
                    "traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening"):
            row[key] = _num(row[key])
        row["area_m2"] = float(row["area_m2"])
    # 개업률·폐업률 = 개업(폐업) 점포 수 ÷ 점포 수 × 100 (같은 상권·업종·분기의 실제 개수로 직접 계산)
    stat_by_key = {
        (str(s["trdar_cd"]), s["industry_code"], str(s["base_quarter"]).strip()): s for s in industry_stats
    }
    for row in rows:
        stat = stat_by_key.get((str(row["trdar_cd"]), row["industry_code"], str(row["base_quarter"]).strip()))
        stores = stat["store_count"] if stat else 0
        row["open_rate_calc"] = round(stat["open_store_count"] / stores * 100, 1) if stores else None
        row["close_rate_calc"] = round(stat["close_store_count"] / stores * 100, 1) if stores else None
    for row in rights:
        row["avg_manwon"] = float(row["avg_manwon"])
    return build_context(rows, rights)


@lru_cache(maxsize=1)
def load_model_features() -> dict[tuple[str, str, str], dict[str, float]]:
    """모델 입력 상권 특성 6개: (기준 분기, 상권 코드, 소분류 코드) -> 값. area_industry_stat 행 그대로 쓴다."""
    from sqlalchemy import create_engine, func, select

    from app.infrastructure.postgresql import POSTGRESQL_DATABASE_URL
    from app.model.area_industry_stat_model import AreaIndustryStat

    engine = create_engine(POSTGRESQL_DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            # 예측은 최신 분기 행만 쓰므로, 최신 분기만 DB에서 가져온다 (값은 같고 메모리만 줄어든다)
            latest = conn.execute(select(func.max(AreaIndustryStat.base_quarter))).scalar()
            if latest is None:
                return {}
            rows = [dict(row._mapping) for row in conn.execute(
                select(AreaIndustryStat).where(AreaIndustryStat.base_quarter == latest))]
    finally:
        engine.dispose()

    result = {}
    for row in rows:
        feats = area_features_from_row({
            "store_count": row["store_count"], "open_store_count": row["open_store_count"],
            "close_store_count": row["close_store_count"], "floating_population": float(row["floating_population"]),
            "rent": row["rent"], "area_m2": row["area_m2"],
        })
        if feats is not None:
            key = (str(row["base_quarter"]).strip(), str(row["trdar_cd"]).strip(), row["industry_code"])
            result[key] = feats
    return result


# ======================================================================
# 모델 불러오기  (model.py)
# ======================================================================
@dataclass(frozen=True)
class LoadedModel:
    booster: object            # xgboost.Booster
    categories: tuple[str, ...]  # 소분류 코드 목록 (범주형 순서 그대로)
    feature_names: tuple[str, ...]  # 입력 열 23개 (모델 열 순서)
    tree_limit: int            # iteration_range 끝 값 (best_iteration + 1)


@lru_cache(maxsize=1)
def load_model() -> LoadedModel:
    import torch
    import xgboost as xgb

    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"모델 파일이 없습니다: {MODEL_PATH}")
    package = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)
    if package.get("model_format") != "xgboost":
        raise ValueError(f"지원하지 않는 모델 형식입니다: {package.get('model_format')}")
    booster = xgb.Booster()
    booster.load_model(bytearray(package["xgboost_model_bytes"]))
    return LoadedModel(
        booster=booster,
        categories=tuple(package["category_codes_business"]),
        feature_names=tuple(package["input_columns"]),
        tree_limit=int(package["best_iteration"]) + 1,
    )


# ======================================================================
# 모델 입력 만들기와 예측  (model_input.py)
# ======================================================================
AREA_FEATURES = ("총_유동인구", "점포_수", "개업률", "폐업률", "임대료", "상권_면적")
CODE_COLUMN = "소분류_코드"


def area_features_from_row(row: dict) -> dict[str, float] | None:
    """area_industry_stat 한 행 -> 상권 특성 6개. 점포가 0이면 None (개업률·폐업률을 낼 수 없음)."""
    stores = row["store_count"]
    if not stores or stores <= 0:
        return None
    return {
        "총_유동인구": float(row["floating_population"]),
        "점포_수": float(stores),
        "개업률": float(row["open_store_count"]) / stores,
        "폐업률": float(row["close_store_count"]) / stores,
        "임대료": float(row["rent"]),
        "상권_면적": float(row["area_m2"]),
    }


def combos(cond: Condition) -> list[tuple[str, str, str, str]]:
    """선택 조건의 조합 목록 (요일, 시간대, 성별, 연령대). 순서는 예측 결과 순서와 같다."""
    return list(itertools.product(cond.days, cond.slots, cond.genders, cond.ages))


def predict_matrix(model: LoadedModel, industry: str, areas: list[dict[str, float]], cond: Condition) -> np.ndarray:
    """상권 목록 x 조합 목록의 예측 매출 (원래 값, 음수 보정 없음). shape = (상권 수, 조합 수)."""
    combo_list = combos(cond)
    n_areas, n_combo = len(areas), len(combo_list)
    if n_areas == 0 or n_combo == 0:
        return np.zeros((n_areas, n_combo))

    frame = pd.DataFrame(0.0, index=range(n_areas * n_combo), columns=list(model.feature_names))
    area_block = pd.DataFrame([[area_row[name] for name in AREA_FEATURES] for area_row in areas], columns=list(AREA_FEATURES))
    frame[list(AREA_FEATURES)] = area_block.loc[np.repeat(np.arange(n_areas), n_combo)].to_numpy()
    for combo_index, (day, slot, gender, age) in enumerate(combo_list):
        rows = np.arange(combo_index, n_areas * n_combo, n_combo)
        for column in (f"요일_{day}", f"시간대_{slot}", f"성별_{gender}", f"연령대_{age}"):
            frame.loc[rows, column] = 1.0
    frame[CODE_COLUMN] = pd.Categorical([industry] * (n_areas * n_combo), categories=list(model.categories))
    frame = frame[list(model.feature_names)]

    import xgboost as xgb  # 무거운 라이브러리라 필요할 때만 불러온다
    dmatrix = xgb.DMatrix(frame, enable_categorical=True)
    preds = model.booster.predict(dmatrix, iteration_range=(0, model.tree_limit))
    return preds.reshape(n_areas, n_combo)


# ======================================================================
# 상권·업종 목록  (area_list.py)
# ======================================================================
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
    latest = max(str(row[0]).strip() for row in rows)
    by_area: dict[str, set[str]] = defaultdict(set)
    for quarter, trdar, industry in rows:
        if str(quarter).strip() == latest:
            by_area[str(trdar).strip()].add(industry)
    return latest, {area_code: frozenset(value) for area_code, value in by_area.items()}


def area_codes_with_data() -> set[str]:
    _, by_area = _pairs()
    return set(by_area)


def industries_for_area(trdar_cd: str) -> frozenset[str]:
    _, by_area = _pairs()
    return by_area.get(str(trdar_cd), frozenset())


# ======================================================================
# 업종별 예측 표 만들기  (live_db.py)
# ======================================================================
ALL_CONDITION = Condition(
    days=("월", "화", "수", "목", "금", "토", "일"), slots=("새벽", "오전", "오후", "저녁"),
    genders=("남성", "여성"), ages=("청년", "중년", "장년"),
)


def next_quarter(quarter: str) -> str:
    """기준 분기 다음 분기 (20254 -> 20261)"""
    year, quarter_digit = int(quarter[:4]), int(quarter[4])
    return f"{year + 1}1" if quarter_digit == 4 else f"{year}{quarter_digit + 1}"


def live_db_path(industry: str) -> Path:
    return LIVE_DIR / f"{MODEL_TAG}_{industry}.db"


def _base_quarter(features: dict) -> str:
    return max(quarter for quarter, _, _ in features)


def ensure_live_db(industry: str, model: LoadedModel, features: dict, context_data) -> Path:
    """업종의 예측 표 파일 경로. 없으면 모델로 계산해서 만든다."""
    path = live_db_path(industry)
    if path.exists():
        return path
    LIVE_DIR.mkdir(parents=True, exist_ok=True)

    base = _base_quarter(features)
    pred_quarter = next_quarter(base)
    areas = sorted((trdar, feats) for (quarter, trdar, code), feats in features.items()
                   if quarter == base and code == industry)
    combo_list = combos(ALL_CONDITION)
    preds = predict_matrix(model, industry, [feats for _, feats in areas], ALL_CONDITION)

    group = group_of(industry)
    dong_of = {}
    if context_data is not None:
        for (trdar, item_group), area in context_data.by_area_group.items():
            if item_group == group:
                dong_of[trdar] = area.dong_code

    temp_path = path.with_suffix(".tmp")
    if temp_path.exists():
        temp_path.unlink()
    now = datetime.now().isoformat(timespec="seconds")
    with closing(sqlite3.connect(temp_path)) as conn, conn:
        conn.execute(
            "CREATE TABLE 조합_예측 (상권_코드 INTEGER, 행정동_코드 TEXT, 업종_묶음 TEXT, 요일 TEXT, "
            "시간대 TEXT, 성별 TEXT, 연령대 TEXT, 예측_매출 REAL, 예측_분기 TEXT, 생성_시각 TEXT)")
        rows = []
        for area_index, (trdar, _) in enumerate(areas):
            dong = dong_of.get(trdar)
            for combo_index, (day, slot, gender, age) in enumerate(combo_list):
                rows.append((int(trdar), dong, industry, day, slot, gender, age,
                             float(preds[area_index, combo_index]), pred_quarter, now))
        conn.executemany("INSERT INTO 조합_예측 VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        conn.execute("CREATE INDEX idx_area ON 조합_예측(상권_코드, 업종_묶음)")
        conn.execute("CREATE INDEX idx_dong ON 조합_예측(행정동_코드, 업종_묶음)")
    os.replace(temp_path, path)
    return path


# ======================================================================
# 데이터 없는 상권 대체  (fallback.py)
# ======================================================================
RADIUS_KM = 2.0
LEVEL_LABEL = {
    0: "선택한 상권 그대로",
    1: "같은 행정동",
    2: "같은 구",
    3: "반경 2km 안",
    4: "서울 안 가장 가까운 곳",
}


def haversine_km(point_a: tuple[float, float], point_b: tuple[float, float]) -> float:
    """두 좌표(위도, 경도) 사이 거리 (km), 하버사인 공식"""
    lat1, lng1, lat2, lng2 = map(math.radians, (point_a[0], point_a[1], point_b[0], point_b[1]))
    haversine_term = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(haversine_term))


def resolve_area(trdar: int, industry: str, features: dict, context_data) -> dict:
    """데이터가 있는 상권을 고른다. 반환: {code, level, label, distance_km}. 고를 상권이 없으면 code None."""
    base = max(quarter for quarter, _, _ in features)
    if (base, str(trdar), industry) in features:
        return {"code": str(trdar), "level": 0, "label": LEVEL_LABEL[0], "distance_km": 0.0}

    group = group_of(industry)
    candidates = [area_code for (quarter, area_code, code) in features if quarter == base and code == industry]
    my_center = get_trdar_center(str(trdar))
    my_dong = None
    if context_data is not None and group is not None:
        my_area = context_data.by_area_group.get((str(trdar), group))
        my_dong = my_area.dong_code if my_area is not None else None

    def dong_of(area_code: str) -> str | None:
        area = context_data.by_area_group.get((area_code, group)) if (context_data is not None and group is not None) else None
        return area.dong_code if area is not None else None

    def nearest(pool: list[str]) -> tuple[str, float] | None:
        best = None
        for area_code in pool:
            center = get_trdar_center(area_code)
            if center is None or my_center is None:
                continue
            distance_km = haversine_km(my_center, center)
            if best is None or distance_km < best[1]:
                best = (area_code, distance_km)
        return best

    def pick(level: int, pool: list[str]):
        found = nearest(pool)
        if found is None:
            return None
        code, dist = found
        return {"code": code, "level": level, "label": LEVEL_LABEL[level], "distance_km": round(dist, 2)}

    if my_dong:
        found = pick(1, [area_code for area_code in candidates if dong_of(area_code) == my_dong])
        if found:
            return found
        found = pick(2, [area_code for area_code in candidates if dong_of(area_code) and dong_of(area_code)[:5] == my_dong[:5]])
        if found:
            return found

    if my_center is not None:
        within = []
        for area_code in candidates:
            area_center = get_trdar_center(area_code)
            if area_center is not None and haversine_km(my_center, area_center) <= RADIUS_KM:
                within.append(area_code)
        found = pick(3, within)
        if found:
            return found

    found = pick(4, candidates)
    if found:
        return found
    # 좌표를 알 수 없으면 (지도 데이터 없음) 같은 업종 상권 중 매출이 중간인 상권을 대표로 쓴다
    if candidates:
        rows = {str(row["trdar_cd"]): (row.get("profile") or {}).get("매출") for row in
                (context_data.rows_by_industry.get(industry, []) if context_data is not None else [])}
        ranked = sorted((area_code for area_code in candidates if rows.get(area_code) is not None), key=lambda area_code: rows[area_code])
        pool = ranked or sorted(candidates)
        code = pool[len(pool) // 2]
        return {"code": code, "level": 4, "label": "서울 같은 업종 대표 상권(매출 중간)", "distance_km": None}
    return {"code": None, "level": None, "label": None, "distance_km": None}


# ======================================================================
# 실제 매출 (조건에 맞춰 자르기)  (actual.py)
# ======================================================================
WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
DAY_COLS = {day: [f"{day}요일_매출_금액"] for day in WEEKDAYS}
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
    return sum(float(row[column] or 0) for column in cols)


def _share(row: dict, mapping: dict[str, list[str]], selected: tuple[str, ...]) -> float | None:
    """항목 전체 중 고른 값의 비중 (0~1). 전체가 0이면 None."""
    total = sum(_sum_cols(row, cols) for cols in mapping.values())
    if total <= 0:
        return None
    picked = sum(_sum_cols(row, mapping[key]) for key in selected if key in mapping)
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
    if any(share is None for share in shares):
        return None
    value = total
    for share in shares:
        value *= share
    return value


def neighbor_condition_avg(context_data, trdar: int, industry: str, cond: Condition) -> tuple[int | None, str | None]:
    """주변 같은 소분류 상권들의 실제 분기 매출 평균 (선택 조건에 맞춘 값).
    같은 행정동 → 없으면 같은 구 → 없으면 서울 전체 순서로 넓힌다. 반환: (평균 원 단위, 범위 설명)."""
    if context_data is None:
        return None, None
    rows = context_data.rows_by_industry.get(industry, [])
    my_row = next((row for row in rows if str(row["trdar_cd"]) == str(trdar)), None)
    if my_row is None:
        return None, None
    my_dong = my_row.get("dong_code")
    others = {str(row["trdar_cd"]): row.get("dong_code") for row in rows if str(row["trdar_cd"]) != str(trdar)}

    levels = []
    if my_dong:
        levels.append(("같은 행정동", lambda dong_code: dong_code == my_dong))
        levels.append(("같은 구", lambda dong_code: bool(dong_code) and dong_code[:5] == my_dong[:5]))
    levels.append(("서울 전체", lambda dong_code: True))
    for label, matches in levels:
        values = []
        for area_code, dong in others.items():
            if not matches(dong):
                continue
            value = per_store(condition_actual(area_code, industry, cond), area_code, industry)
            if value is not None:
                values.append(value)
        if values:
            # 가게 1곳당 매출의 중간값 (상권 크기 차이와 큰 상권의 영향을 줄이려고 평균 대신 중간값)
            return int(round(statistics.median(values))), f"{label} 상권 {len(values)}곳"
    return None, None


def seoul_average(context_data, industry: str, cond: Condition) -> tuple[int | None, int]:
    """서울 전체 같은 소분류 상권들의 실제 분기 매출 평균 (선택 조건 기준). (평균 원 단위, 상권 수)"""
    if context_data is None:
        return None, 0
    values = []
    for row in context_data.rows_by_industry.get(industry, []):
        value = condition_actual(str(row["trdar_cd"]), industry, cond)
        if value is not None:
            values.append(value)
    if not values:
        return None, 0
    return int(round(sum(values) / len(values))), len(values)


# ======================================================================
# 정보판 (비슷한 상권, 참고 매출)  (info_panel.py)
# ======================================================================
SIMILAR_BAND = 0.20       # 유동인구 차이 허용 범위 (±20%)
SIMILAR_TOP_N = 5
OTHER_TOP_N = 10

SLOTS = (("새벽", "새벽 00~06시"), ("오전", "오전 06~11시"), ("오후", "오후 11~17시"), ("저녁", "저녁 17~24시"))
AGE_LABEL = {"10": "10대", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60": "60대 이상"}
CHANGE_NAME = {"HH": "정체", "LL": "다이나믹", "LH": "상권확장", "HL": "상권축소"}


@lru_cache(maxsize=1)
def _area_names() -> dict[str, str]:
    return {area["code"]: area["name"] for area in load_trdar_list()}


def _traffic_total(row: dict) -> float | None:
    vals = [row.get(key) for key in ("traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening")]
    if any(value is None or value != value for value in vals):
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
    for row in rows:
        for age_group, value in (_profile(row).get("연령") or {}).items():
            if value is not None:
                totals[age_group] = totals.get(age_group, 0.0) + value
    if not totals:
        return None
    grand = sum(totals.values())
    top = max(totals, key=totals.get)
    return _name_share(AGE_LABEL[top], totals[top], grand)


TRAFFIC_KEY = {"새벽": "traffic_dawn", "오전": "traffic_morning", "오후": "traffic_afternoon", "저녁": "traffic_evening"}


def _top_time(rows: list[dict]) -> dict | None:
    sums = {slot: 0.0 for slot, _ in SLOTS}
    for row in rows:
        for slot, _ in SLOTS:
            value = row.get(TRAFFIC_KEY[slot])
            if value is not None and value == value:
                sums[slot] += float(value)
    grand = sum(sums.values())
    if grand <= 0:
        return None
    top = max(sums, key=sums.get)
    label = dict(SLOTS)[top]
    return _name_share(label, sums[top], grand)


def _area_profile(area_rows: list[dict], trdar: str) -> dict:
    first = area_rows[0]
    names = _area_names()
    total = sum(traffic_total for traffic_total in (_traffic_total(row) for row in area_rows[:1]) if traffic_total is not None)

    weekday = {day: 0.0 for day in WEEKDAYS}
    for row in area_rows[:1]:  # 유동인구는 상권 단위 값이라 한 줄만 쓴다
        for day, value in (_profile(row).get("요일") or {}).items():
            if value is not None:
                weekday[day] = float(value)
    week_total = sum(weekday.values())
    weekend = weekday["토"] + weekday["일"]

    stores = sum(row["store_count"] for row in area_rows)
    operate = next((row["operate_months"] for row in area_rows if row.get("operate_months") is not None), None)
    close = next((row["close_months"] for row in area_rows if row.get("close_months") is not None), None)
    change_code = next((row.get("change_indicator") for row in area_rows if row.get("change_indicator")), None)
    return {
        "areaName": names.get(trdar),
        "areaType": next((_profile(row).get("상권구분") for row in area_rows if _profile(row).get("상권구분")), None),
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
    others = [row for row in area_rows if row["industry_code"] != my_code]
    if not others:
        return None
    others.sort(key=lambda row: (_profile(row).get("매출") is None, -(_profile(row).get("매출") or 0)))
    items = [{
        "industryCode": row["industry_code"],
        "industryName": label_by_code(row["industry_code"]),
        "sales": _profile(row).get("매출"),
        "storeCount": row["store_count"],
        "closeRate": row.get("close_rate_calc"),
    } for row in others[:OTHER_TOP_N]]
    return {"basis": "sales", "items": items}


def _similar(context_data: ContextData, trdar: str, my_code: str, my_total: float) -> list[dict]:
    names = _area_names()
    band = my_total * SIMILAR_BAND
    cands = []
    for row in context_data.rows_by_industry.get(my_code, []):
        if row["trdar_cd"] == trdar:
            continue
        traffic_total = _traffic_total(row)
        if traffic_total is None or abs(traffic_total - my_total) > band:
            continue
        cands.append((abs(traffic_total - my_total), row, traffic_total))
    cands.sort(key=lambda entry: entry[0])
    return [{"row": row, "traffic": traffic_total, "name": names.get(row["trdar_cd"])} for _, row, traffic_total in cands]


def _similar_areas(cands: list[dict]) -> dict | None:
    if not cands:
        return None
    rows = [candidate["row"] for candidate in cands]
    closes = [row["close_rate_calc"] for row in rows if row.get("close_rate_calc") is not None]
    opens = [row["open_rate_calc"] for row in rows if row.get("open_rate_calc") is not None]
    store_counts = [row["store_count"] for row in rows]
    summary = {
        "basis": "sales",
        "count": len(rows),
        "closeRateAvg": round(statistics.fmean(closes), 1) if closes else None,
        "storeCountMedian": statistics.median(store_counts),
        "storeCountAvg": round(statistics.fmean(store_counts), 1) if store_counts else None,
        "topCustomerAge": _top_age(rows),
        "topSalesTimeBand": _top_time(rows),
        "femaleShare": None,
        "openRateAvg": round(statistics.fmean(opens), 1) if opens else None,
        "franchiseShare": None,
    }
    top5 = [{
        "areaCode": candidate["row"]["trdar_cd"],
        "areaName": candidate["name"],
        "sales": _profile(candidate["row"]).get("매출"),
        "storeCount": candidate["row"]["store_count"],
        "closeRate": candidate["row"].get("close_rate_calc"),
        "openRate": candidate["row"].get("open_rate_calc"),
        "floatingPopulation": candidate["traffic"],
    } for candidate in cands[:SIMILAR_TOP_N]]
    return {"summary": summary, "top5": top5}


def _reference_sales(cands: list[dict]) -> dict | None:
    sales = [_profile(candidate["row"]).get("매출") for candidate in cands]
    sales = [sale for sale in sales if sale is not None]
    if not sales:
        return None
    sales.sort()
    count = len(sales)

    def percentile_at(percentile: float) -> float:
        # 선형 보간 (numpy 기본과 같은 방식)
        position = (count - 1) * percentile
        low_index, high_index = int(position), min(int(position) + 1, count - 1)
        return sales[low_index] + (sales[high_index] - sales[low_index]) * (position - low_index)

    return {
        "median": round(statistics.median(sales)),
        "low": round(percentile_at(0.25)),
        "high": round(percentile_at(0.75)),
        "count": count,
        "basis": f"유동인구가 비슷한 상권 {count}곳의 같은 업종 당월 매출 중앙값과 25~75% 범위 (실제 데이터, 예측 아님)",
    }


def build_info(context_data: ContextData | None, trdar_cd: int, industry_code: str) -> tuple[dict | None, dict | None]:
    """(info_panel, reference_sales). 데이터가 없으면 (None, None)."""
    if context_data is None:
        return None, None
    trdar = str(trdar_cd)
    area_rows = context_data.rows_by_area.get(trdar)
    if not area_rows:
        return None, None

    my_total = _traffic_total(area_rows[0]) or 0.0
    cands = _similar(context_data, trdar, industry_code, my_total)

    info = {
        "industryName": label_by_code(industry_code),
        "areaProfile": _area_profile(area_rows, trdar),
        "otherIndustries": _other_industries(area_rows, industry_code),
        "similarAreas": _similar_areas(cands),
    }
    reference = _reference_sales(cands)
    return info, reference


# ======================================================================
# 점수 계산 (6개 항목, 총점)  (scoring.py)
# ======================================================================
UNAVAILABLE_REASON = {
    "예산 대비 비용": "추정 창업비용 계산에 필요한 데이터를 불러오지 못해 점수를 내지 않았습니다.",
    "경쟁 환경": "행정동별 같은 업종 점포 수 데이터를 불러오지 못해 점수를 내지 않았습니다.",
    "상권 안정성": "운영·폐업 영업 개월 데이터를 불러오지 못해 점수를 내지 않았습니다.",
}


def _item(name: str, score: float | None, basis: str | None, reason: str | None = None) -> dict:
    return {
        "항목": name,
        "점수": None if score is None else round(score, 1),
        "근거": basis,
        "사유": reason,
    }


def _percentile_below(values: dict, my_key) -> float:
    """0~100: 나보다 낮은 상권(행정동)의 비율"""
    my_value = values[my_key]
    below = sum(1 for other_value in values.values() if other_value < my_value)
    return below / len(values) * 100


def _top_percent(values: dict, my_key) -> float:
    """상위 X%: 나보다 높은 상권 + 나 자신을 전체로 나눈 비율"""
    my_value = values[my_key]
    greater = sum(1 for other_value in values.values() if other_value > my_value)
    return (greater + 1) / len(values) * 100


def per_store(value: float | None, trdar, industry: str) -> float | None:
    """상권 전체 금액 → 가게 1곳당 금액 (÷ 이 상권·소분류의 점포 수). 점포 수가 없으면 None."""
    if value is None:
        return None
    row = _latest_rows().get((str(trdar), industry))
    stores = row.get("점포_수") if row else None
    if stores is None or stores != stores or float(stores) <= 0:
        return None
    return float(value) / float(stores)


def adjusted_sales_sums(raw_sums: dict[int, float], industry: str, cond: Condition) -> dict[int, float]:
    """상권별 가게 1곳당 예측 매출을 화면의 '예측 매출'과 같은 방식으로 맞춘다:
    기준 분기 실제 매출 × 과거 증감 비율 (÷ 점포 수). 증감 비율이 없으면 모델 값을 쓴다."""
    adjusted: dict[int, float] = {}
    for trdar, raw in raw_sums.items():
        actual = condition_actual(trdar, industry, cond)
        ratio = growth_ratio(trdar, industry)
        value = actual * ratio if actual is not None and ratio is not None else raw
        value = per_store(value, trdar, industry)
        if value is not None:
            adjusted[trdar] = value
    return adjusted


def sales_potential(sums: dict[int, float], trdar: int,
                    neighbor_avg: int | None = None, neighbor_basis: str | None = None) -> dict:
    if trdar not in sums:
        return _item("매출 잠재력", None, None, "이 상권의 예측 데이터가 없습니다.")
    count = len(sums)
    mine = sums[trdar]
    top = _top_percent(sums, trdar)
    basis = f"같은 업종 상권 {count}곳 중 상위 {top:.1f}%입니다. 이 상권에서 가게 1곳의 예측 매출은 {_won(mine)}입니다."
    return _item("매출 잠재력", _percentile_below(sums, trdar), basis)


def _won(value: float) -> str:
    """원 단위 금액을 읽기 쉽게 (예: 1억 2,345만 원, 6,410만 원)"""
    value = float(value)
    if abs(value) >= 100_000_000:
        eok_count, rest_manwon = divmod(round(value / 10_000), 10_000)
        return f"{eok_count:,}억 {rest_manwon:,}만 원" if rest_manwon else f"{eok_count:,}억 원"
    return f"{round(value / 10_000):,}만 원"


def _top_text(shares: dict[str, float], label: str) -> str | None:
    """이 상권에서 비중이 가장 큰 값 한 줄 (예: '저녁 매출 비중이 가장 높습니다 (38.2%)')"""
    if not shares:
        return None
    top, share = max(shares.items(), key=lambda item: item[1])
    return f"{top} {label} 비중이 가장 높습니다 ({share * 100:.1f}%)"


def _profile_fit(area: dict[str, float], avg: dict[str, float]) -> float | None:
    """업종 평균 구성과 얼마나 비슷한지 (0~100). 100 = 완전히 같음."""
    if not area or not avg:
        return None
    keys = set(area) | set(avg)
    gap = 0.5 * sum(abs(area.get(field_name, 0.0) - avg.get(field_name, 0.0)) for field_name in keys)
    return (1 - gap) * 100


OUT_OF_TARGET_WEIGHT = 0.3  # 고르지 않은 연령·성별 손님도 이 비율만큼 점수에 반영 (임시)
AGE_BUCKET_COLS = {"10": "연령대_10_매출_금액", "20": "연령대_20_매출_금액", "30": "연령대_30_매출_금액",
                   "40": "연령대_40_매출_금액", "50": "연령대_50_매출_금액", "60": "연령대_60_이상_매출_금액"}
AGE_BUCKET_LABEL = {"10": "10대", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60": "60대 이상"}
AGE_BUCKET_GROUP = {"10": "청년", "20": "청년", "30": "청년", "40": "중년", "50": "중년", "60": "장년"}
CUSTOMER_GENDER_COLS = {"남성": "남성_매출_금액", "여성": "여성_매출_금액"}


def _share_map(row: dict, cols: dict[str, str]) -> dict[str, float]:
    """이 상권 한 행에서 항목별 손님 비중 (0~1). 합계가 0이면 빈 값."""
    values = {key: float(row[column] or 0) for key, column in cols.items()}
    total = sum(values.values())
    return {key: value / total for key, value in values.items()} if total > 0 else {}


def _customer_part(shares: dict[str, float], chosen: set[str], labels: dict[str, str],
                   chosen_name: str) -> tuple[float, str]:
    """고른 손님층이 얼마나 많은지로 점수(0~100)를 내고, 사람이 읽을 설명을 돌려준다.
    고르지 않은 손님층도 OUT_OF_TARGET_WEIGHT만큼 점수에 반영한다 (0점이 되지 않도록)."""
    inside = sum(share for key, share in shares.items() if key in chosen)
    score = (inside + (1 - inside) * OUT_OF_TARGET_WEIGHT) * 100
    ranked = sorted(shares.items(), key=lambda item: item[1], reverse=True)
    top_key, top_share = ranked[0]
    text = (f"고르신 {chosen_name} 손님은 이 상권 전체의 {inside * 100:.0f}%입니다. "
            f"가장 많은 손님은 {labels[top_key]}({top_share * 100:.0f}%)")
    text += "로, 고르신 대상과 잘 맞습니다." if top_key in chosen else "입니다."
    outside = [(key, share) for key, share in ranked if key not in chosen]
    if outside and outside[0][1] >= 0.15:
        key, share = outside[0]
        text += (f" {labels[key]}도 {share * 100:.0f}%로 많은데 타깃에서 빼셔서 점수가 낮아졌습니다. "
                 f"{labels[key]}까지 함께 노리면 손님층이 넓어져 점수가 올라갈 수 있습니다.")
    elif outside:
        text += " 타깃 밖 손님은 적은 편이라, 지금 선택이 이 상권과 잘 맞습니다."
    return score, text


def customer_fit(repo: PredictionRepository, trdar: int, group: str, cond: Condition) -> dict:
    """고른 성별·연령대의 손님 비중으로 점수를 낸다 (상권의 실제 연령대·성별 분포 기준).
    고르지 않았거나 전부 고르면, 이 상권의 손님 구성이 업종 평균과 얼마나 비슷한지로 점수를 낸다."""
    name = "고객층 적합성"
    gender_chosen = set(cond.genders) != {"남성", "여성"}
    age_chosen = set(cond.ages) != {"청년", "중년", "장년"}
    if gender_chosen or age_chosen:
        row = _latest_rows().get((str(trdar), group))
        if row is None:
            return _item(name, None, None, "이 상권의 손님 연령·성별 데이터가 없습니다.")
        scores, texts = [], []
        if gender_chosen:
            shares = _share_map(row, CUSTOMER_GENDER_COLS)
            if shares:
                score, text = _customer_part(shares, set(cond.genders), {k: k for k in CUSTOMER_GENDER_COLS}, " · ".join(cond.genders))
                scores.append(score)
                texts.append(text)
        if age_chosen:
            shares = _share_map(row, AGE_BUCKET_COLS)
            if shares:
                chosen = {bucket for bucket, age_group in AGE_BUCKET_GROUP.items() if age_group in cond.ages}
                score, text = _customer_part(shares, chosen, AGE_BUCKET_LABEL, " · ".join(cond.ages))
                scores.append(score)
                texts.append(text)
        if not scores:
            return _item(name, None, None, "이 상권의 손님 연령·성별 데이터가 없습니다.")
        return _item(name, sum(scores) / len(scores), " ".join(texts))

    gender = repo.area_breakdown(trdar, group, "성별")
    age = repo.area_breakdown(trdar, group, "연령대")
    g_fit = _profile_fit(gender, repo.group_breakdown(group, "성별"))
    a_fit = _profile_fit(age, repo.group_breakdown(group, "연령대"))
    if g_fit is None or a_fit is None:
        return _item(name, None, None, "이 상권의 손님 구성 데이터가 없습니다.")
    score = (g_fit + a_fit) / 2
    text = " / ".join(part for part in (_top_text(gender, "성별 손님"), _top_text(age, "연령대 손님")) if part)
    basis = f"{text}. 업종 평균 손님 구성과 {score:.1f}점 비슷함 (특정 성별·연령대를 고르면 그 기준으로 다시 점수)"
    return _item(name, score, basis)

def time_fit(context_data: ContextData | None, trdar: int, group: str, cond: Condition) -> dict:
    """운영 시간대의 평균 유동인구가 같은 업종 상권들 중 몇 %인지.
    사람이 많은 시간에 운영할수록 점수가 높고, 한가한 곳에서 긴 시간 운영하면 낮아진다.
    시간대를 고르지 않았거나 전부 고르면 하루 전체 평균으로 비교한다."""
    name = "시간대 적합성"
    if context_data is None:
        return _item(name, None, None, UNAVAILABLE_REASON.get(name, "시간대별 유동인구 데이터를 불러오지 못했습니다."))
    all_slots = ("새벽", "오전", "오후", "저녁")
    chosen = cond.slots if cond.slots_chosen and set(cond.slots) != set(all_slots) else all_slots

    def mean_traffic(area) -> float | None:
        vals = [area.traffic[slot] for slot in chosen if area.traffic.get(slot) is not None]
        return sum(vals) / len(vals) if len(vals) == len(chosen) else None

    values = {}
    for (area_code, area_group), area in context_data.by_area_group.items():
        if area_group != group:
            continue
        avg_traffic = mean_traffic(area)
        if avg_traffic is not None:
            values[area_code] = avg_traffic
    area = context_data.by_area_group.get((str(trdar), group))
    key = str(trdar)
    if area is None or key not in values:
        return _item(name, None, None, "이 상권의 시간대별 유동인구 데이터가 없습니다.")
    mine = values[key]
    label = "+".join(chosen) if cond.slots_chosen and set(cond.slots) != set(all_slots) else "하루 전체"
    crowd_pct = _percentile_below(values, key)
    busy = "사람이 많이 다니는 편이라 이 시간대 장사에 유리합니다." if crowd_pct >= 50 else "사람이 적게 다니는 편이라 이 시간대 매출을 기대하기 어렵습니다."
    basis = f"{label} 평균 유동인구는 {mine:,.0f}명입니다. 같은 업종 상권 중 {crowd_pct:.0f}%보다 많아서 {busy}"
    return _item(name, crowd_pct, basis)

# 업종별 설비 추가 금액 (원). 데이터 없음 → 전부 0원. 팀에서 금액이 오면 여기만 채운다.
EQUIPMENT_EXTRA_WON: dict[str, int] = {}
OPERATING_MONTHS = 3  # 초기 운영 자금 = 월 임대료 × 3개월 (임시)
# 예산 ÷ 필요 자금 → 점수: 0.7 이하 0점, 1.0 70점 (딱 맞음), 1.3 이상 90점 (사이는 부드럽게)
# 최고점은 90점: 추가 비용(설비 등)이 더 있을 수 있어 예산이 넉넉해도 100점은 주지 않는다
BUDGET_POINTS = ((0.7, 0.0), (1.0, 70.0), (1.3, 90.0))


def _ratio_score(ratio: float, anchor_points=BUDGET_POINTS) -> float:
    """비율을 점수로 바꾼다. 기준점 사이를 부드럽게 잇는다 (각 기준점에서 기울기 0 → 꺾이는 점이 없음).
    anchor_points: (비율, 점수) 목록. 예산 기본값은 BUDGET_POINTS."""
    if ratio <= anchor_points[0][0]:
        return anchor_points[0][1]
    for (start_ratio, start_score), (end_ratio, end_score) in zip(anchor_points, anchor_points[1:]):
        if ratio <= end_ratio:
            progress = (ratio - start_ratio) / (end_ratio - start_ratio)
            smooth = 3 * progress * progress - 2 * progress ** 3  # smoothstep: 0→1, 양끝 기울기 0
            return start_score + (end_score - start_score) * smooth
    return anchor_points[-1][1]


def budget_fit(context_data: ContextData | None, trdar: int, group: str, budget_max: int | None,
               store_size: str | None = None) -> dict:
    """필요 자금 = 보증금 + 인테리어 + 권리금 + 설비 추가 + 초기 운영 자금.
    - 보증금 = 행정동 월 임대료 × 12개월
    - 인테리어 = 매장 대표 면적 × 단가 (임시 가정)
    - 권리금 = 업종 대분류 평균 (만원 → 원)
    - 설비 추가 = 업종별 금액 (데이터 없음, 0원)
    - 초기 운영 자금 = 월 임대료 × 3개월 (임시)
    점수 기준 (예산 ÷ 필요 자금): 0.7배 0점, 1배 70점, 1.3배 이상 90점 (100점 없음)."""
    name = "예산 대비 비용"
    if context_data is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    area = context_data.by_area_group.get((str(trdar), group))
    if area is None:
        return _item(name, None, None, "이 상권의 임대료 데이터가 없습니다.")
    if area.dong_rent is None:
        return _item(name, None, None, "이 상권의 행정동 임대료 데이터가 없습니다.")
    category = RIGHTS_CATEGORY_OF_GROUP[group]
    rights = context_data.rights_manwon.get(category)
    if rights is None:
        return _item(name, None, None, f"권리금 데이터({category})가 없습니다.")
    if store_size not in STORE_SIZE_AREA_M2:
        return _item(name, None, None, "매장 규모를 입력하지 않아 점수를 내지 않았습니다.")
    if budget_max is None or budget_max <= 0:
        return _item(name, None, None, "예산을 입력하지 않아 점수를 내지 않았습니다.")

    size_m2 = STORE_SIZE_AREA_M2[store_size]
    deposit = area.dong_rent * DEPOSIT_MONTHS
    interior = size_m2 * INTERIOR_WON_PER_M2
    right_fee = rights * 10_000
    equipment = EQUIPMENT_EXTRA_WON.get(group, 0)
    operating = area.dong_rent * OPERATING_MONTHS
    cost = deposit + interior + right_fee + equipment + operating
    ratio = budget_max / cost
    score = _ratio_score(ratio)

    def manwon_text(amount_won: float) -> str:
        """10만 원 단위로 줄여서 '약 N만원' 형태로 쓴다"""
        return f"약 {round(amount_won / 100_000) * 10:,}만원"

    verdict = "예산이 필요한 금액보다 여유가 있습니다." if ratio >= 1.0 else "예산이 필요한 금액보다 부족합니다."
    basis = (f"이 지역 평균을 바탕으로 한 대략적인 예측으로, 창업 초기에 필요한 자금은 {manwon_text(cost)}로 보고 있습니다. "
             f"입력하신 예산은 {manwon_text(budget_max)}이라 {verdict} "
             f"다만 초기 자금에 들어가는 비용은 가게마다 차이가 커서 실제와 다를 수 있으니, 견적을 직접 확인해 보시기 바랍니다.")
    return _item(name, score, basis)


COMP_RANK_WEIGHT = 0.3  # 경쟁 환경 점수에서 행정동 점포 수 순위가 차지하는 비중 (나머지는 점포당 유동인구)


def competition(context_data: ContextData | None, trdar: int, group: str, industry: str | None = None) -> dict:
    """같은 상권 같은 소분류(industry)의 점포 수를 상권끼리 비교한다. 점포가 적을수록 점수가 높다.
    점수가 낮으면 주변에 비슷한 상권이 많다는 뜻이고, 매출 잠재력·시간대 점수를 깎는 데 쓴다.
    industry 가 없으면 예전처럼 업종 묶음 단위로 센다. 두 경우 모두 상권 단위다."""
    name = "경쟁 환경"
    if context_data is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    key = str(trdar)
    area = context_data.by_area_group.get((key, group))
    if area is None:
        return _item(name, None, None, "이 상권의 업종 정보가 없어 점수를 내지 않았습니다.")
    if industry is not None:
        counts: dict[str, int] = {}
        for row in context_data.rows_by_industry.get(industry, []):
            trdar_key = str(row["trdar_cd"])
            counts[trdar_key] = counts.get(trdar_key, 0) + row["store_count"]
    else:
        counts = {area_key: other.store_count for (area_key, area_group), other in context_data.by_area_group.items() if area_group == group}
    if key not in counts:
        return _item(name, None, None, "이 상권의 같은 업종 점포 수 데이터가 없습니다.")
    mine = counts[key]
    below = _percentile_below(counts, key)  # 나보다 점포가 적은 상권 비율
    base = 100 - below
    if below >= 50:
        basis = (f"선택한 상권에는 같은 업종 점포가 {mine}개 있습니다. "
                 f"같은 업종이 있는 다른 상권과 비교하면 점포가 많은 편입니다. "
                 f"주변에 같은 업종이 많으면 손님을 나눠 가져야 하므로, 경쟁이 힘들 수 있습니다.")
    else:
        basis = (f"선택한 상권에는 같은 업종 점포가 {mine}개 있습니다. "
                 f"같은 업종이 있는 다른 상권과 비교하면 점포가 적은 편입니다. "
                 f"경쟁 부담이 상대적으로 작아, 자리를 잡기 수월할 수 있습니다.")
    # 점포당 유동인구 가점: 같은 업종 묶음 상권 중 점포 한 곳이 맡는 유동인구가 많을수록 최대 COMP_TRAFFIC_BONUS_MAX 점
    if industry is not None:
        # 소분류 기준: 같은 소분류 행만 골라 점포당 유동인구를 구한다
        tps_all = {}
        for row in context_data.rows_by_industry.get(industry, []):
            value = _code_traffic_per_store(row)
            if value is not None:
                tps_all[str(row["trdar_cd"])] = value
        mine_tps = tps_all.get(str(trdar))
    else:
        mine_tps = _traffic_per_store(area)
        tps_all = {}
        for (area_key, area_group), other in context_data.by_area_group.items():
            if area_group == group:
                value = _traffic_per_store(other)
                if value is not None:
                    tps_all[area_key] = value
    if mine_tps is not None and str(trdar) in tps_all and len(tps_all) >= 2:
        traffic_score = _percentile_below(tps_all, str(trdar))
        base = COMP_RANK_WEIGHT * base + (1 - COMP_RANK_WEIGHT) * traffic_score  # 행정동 순위 30%, 점포당 유동인구 70%
        basis += (f" 이 상권은 가게 한 곳당 유동인구가 같은 업종 상권의 {traffic_score:.0f}%보다 많아서, "
                  f"손님을 나눠 가져도 여유가 있는 편입니다.")
    return _item(name, base, basis)


def _code_traffic_per_store(row: dict) -> float | None:
    """소분류 행 한 줄의 점포 한 곳당 하루 유동인구 (새벽·오전·오후·저녁 합 ÷ 그 소분류 점포 수)"""
    values = [row.get(key) for key in ("traffic_dawn", "traffic_morning", "traffic_afternoon", "traffic_evening")]
    stores = row.get("store_count")
    if any(value is None or value != value for value in values) or not stores:
        return None
    return sum(values) / stores


def _traffic_per_store(area) -> float | None:
    """상권 한 곳의 점포 한 곳당 하루 유동인구 (새벽·오전·오후·저녁 합 ÷ 점포 수)"""
    values = [area.traffic.get(key) for key in ("새벽", "오전", "오후", "저녁")]
    if any(value is None or value != value for value in values) or not area.store_count:
        return None
    return sum(values) / area.store_count


def stability(context_data: ContextData | None, trdar: int, group: str) -> dict:
    """운영 영업 개월 평균을 같은 업종 상권들과 비교한다. 서울 평균과 함께 보여준다."""
    name = "상권 안정성"
    if context_data is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    area = context_data.by_area_group.get((str(trdar), group))
    if area is None or area.operate_months is None or area.close_months is None:
        return _item(name, None, None, "이 상권의 운영·폐업 영업 개월 데이터가 없습니다.")
    op_ratio = area.operate_months / area.seoul_operate_months
    close_ratio = area.close_months / area.seoul_close_months
    ratio = (op_ratio + close_ratio) / 2  # 서울 평균을 1로 본 운영·폐업 기간 비율의 평균
    basis = (f"이 상권 가게들은 평균 {area.operate_months:.0f}개월 운영됐습니다. 서울 평균 {area.seoul_operate_months:.0f}개월보다 "
             f"{'깁니다' if op_ratio >= 1 else '짧은 편입니다'}. "
             f"문을 닫은 가게는 평균 {area.close_months:.0f}개월 만에 닫혀서, 서울 평균 {area.seoul_close_months:.0f}개월보다 "
             f"{'오래 버틴 편입니다' if close_ratio >= 1 else '빨리 닫히는 편입니다'}. ")
    basis += ("가게가 오래 유지되는 상권이라 비교적 안정적입니다." if ratio >= 1
              else "가게 교체가 잦은 상권이라, 처음 자리 잡을 때 가격과 홍보 전략이 특히 중요합니다.")
    return _item(name, _ratio_score(ratio), basis)


def evaluate_items(repo: PredictionRepository, trdar: int, industry: str, group: str, cond: Condition,
                   context_data: ContextData | None = None, budget_max: int | None = None,
                   store_size: str | None = None, neighbor_avg: int | None = None,
                   neighbor_basis: str | None = None, sales_sums: dict[int, float] | None = None) -> list[dict]:
    """표의 항목 순서대로 6개 결과를 돌려준다. 예측 표는 소분류(industry), 상권 통계 기준은 묶음(group)을 쓴다.
    sales_sums: 상권별 예측 매출 (화면 '예측 매출'과 같은 기준). 없으면 모델 값을 쓴다."""
    if sales_sums is None:
        sales_sums = repo.group_area_sums(industry, cond)
    items = [
        sales_potential(sales_sums, trdar, neighbor_avg, neighbor_basis),
        budget_fit(context_data, trdar, group, budget_max, store_size),
        competition(context_data, trdar, group, industry),
        customer_fit(repo, trdar, industry, cond),
        time_fit(context_data, trdar, group, cond),
        stability(context_data, trdar, group),
    ]
    predicted = sales_sums.get(trdar)
    sales_above_avg = bool(neighbor_avg and neighbor_avg > 0 and predicted is not None and predicted >= neighbor_avg)
    _apply_demand_boost(items, predicted, neighbor_avg)
    return _apply_competition(items, sales_above_avg)


# 수요 보정: 같은 업종 주변 실제 매출 평균이 이 상권의 예측 매출보다 높으면 수요가 충분하다고 보고 경쟁 점수를 올린다.
# 올리는 폭은 차이 비율에 비례하고 최대 DEMAND_BOOST_MAX 점 (100점 상한).
DEMAND_BOOST_MAX = 15.0


def _apply_demand_boost(items: list[dict], predicted: float | None, neighbor_avg: int | None) -> None:
    comp = next(item for item in items if item["항목"] == "경쟁 환경")
    if comp["점수"] is None or not predicted or predicted <= 0 or not neighbor_avg or neighbor_avg <= predicted:
        return
    gap = (neighbor_avg - predicted) / predicted
    bonus = min(DEMAND_BOOST_MAX, gap * DEMAND_BOOST_MAX)
    base = comp["점수"]
    comp["점수"] = round(min(100.0, base + bonus), 1)
    comp["근거"] = (f"{comp['근거'].rstrip('. ')}. 주변 같은 업종 가게의 실제 매출이 예측 매출보다 높아서, "
                    f"수요가 충분한 상권으로 보고 점수를 보정했습니다.")


# 주변 경쟁이 심하면 깎는다. 경쟁 점수 0점이면 감점 최대, 100점이면 감점 없음 (기준 숫자, 팀 확정 전)
MAX_TIME_PENALTY = 0.30    # 시간대 적합성 최대 감점
MAX_SALES_PENALTY = 0.20   # 매출 잠재력 최대 감점: 예상매출이 주변 같은 업종 평균 이상일 때만 적용


def _apply_competition(items: list[dict], sales_above_avg: bool) -> list[dict]:
    comp_item = next(item for item in items if item["항목"] == "경쟁 환경")
    if comp_item["점수"] is None:
        return items
    comp = comp_item["점수"]
    rules = [("시간대 적합성", MAX_TIME_PENALTY,
              "같은 행정동에 같은 업종 점포가 많아 이 시간대의 유동 인구를 나눠 갖게 되므로, 실제로 기대할 수 있는 손님은 더 적을 수 있습니다")]
    if sales_above_avg:
        rules.append(("매출 잠재력", MAX_SALES_PENALTY,
                      "예측 매출은 주변 평균보다 높지만, 같은 행정동 경쟁 점포가 손님을 나눠 가져서 실제 매출은 예측보다 낮을 수 있습니다"))
    for name, max_penalty, reason in rules:
        item = next(item for item in items if item["항목"] == name)
        if item["점수"] is None:
            continue
        factor = 1 - max_penalty * (1 - comp / 100)
        item["점수"] = round(item["점수"] * factor, 1)
        item["근거"] = f"{item['근거'].rstrip('. ')}. {reason}."
    return items


# 총점 가중치 (임시 값, 팀 확정 전). 점수가 있는 항목만 골라 가중 평균을 낸다.
TOTAL_WEIGHTS = {
    "매출 잠재력": 25,
    "예산 대비 비용": 20,
    "경쟁 환경": 15,
    "고객층 적합성": 15,
    "시간대 적합성": 15,
    "상권 안정성": 10,
}


def total_score(*, items: list[dict] | None = None) -> float | None:
    """총점 = 점수가 있는 항목의 가중 평균 (없는 항목의 가중치는 나머지 항목에 비례 배분)."""
    scored = [(TOTAL_WEIGHTS[item["항목"]], item["점수"]) for item in (items or []) if item.get("점수") is not None]
    if not scored:
        return None
    total_weight = sum(weight for weight, _ in scored)
    return round(sum(weight * value for weight, value in scored) / total_weight, 1)


# ======================================================================
# 예측 실행 (진입점)  (service.py)
# ======================================================================
ALL_DAYS = ("월", "화", "수", "목", "금", "토", "일")
ALL_SLOTS = ("새벽", "오전", "오후", "저녁")
ALL_GENDERS = ("남성", "여성")
ALL_AGES = ("청년", "중년", "장년")
ANY = "상관없음"


class InvalidCondition(ValueError):
    """입력 조건 값이 목록에 없을 때"""


class UnknownIndustry(ValueError):
    """업종 소분류 코드가 목록에 없을 때"""


@dataclass(frozen=True)
class ForecastInput:
    trdar_cd: int
    industry_code: str
    budget_max: int | None = None  # 예산 최대 (원)
    store_size: str | None = None  # 매장 규모 (소/중/대)


def _pick(values: list[str], allowed: tuple[str, ...], name: str) -> tuple[str, ...]:
    """빈 목록이면 전체, 아니면 허용 값만 골라 원래 순서대로 정렬"""
    if not values:
        return allowed
    invalid_values = [value for value in values if value not in allowed]
    if invalid_values:
        raise InvalidCondition(f"{name} 값이 올바르지 않습니다: {invalid_values} (가능한 값: {list(allowed)})")
    return tuple(item for item in allowed if item in values)


def build_condition(
    days: list[str] | None,
    slots: list[str] | None,
    gender: str | None,
    ages: list[str] | str | None,
) -> Condition:
    """입력 값 -> 예측 조건 (빈 값은 전체로 채운다)"""
    selected_days = _pick(list(days or []), ALL_DAYS, "영업 요일")
    selected_slots = _pick(list(slots or []), ALL_SLOTS, "운영 시간대")

    if gender in (None, "", ANY):
        selected_genders = ALL_GENDERS
    elif gender in ALL_GENDERS:
        selected_genders = (gender,)
    else:
        raise InvalidCondition(f"타깃 성별 값이 올바르지 않습니다: {gender} (남성/여성/상관없음)")

    if ages is None or ages == ANY or ages == []:
        selected_ages = ALL_AGES
    elif isinstance(ages, str):
        raise InvalidCondition(f"타깃 연령대 값이 올바르지 않습니다: {ages} (청년/중년/장년 목록 또는 상관없음)")
    elif ANY in ages:
        selected_ages = ALL_AGES
    else:
        selected_ages = _pick(list(ages), ALL_AGES, "타깃 연령대")

    # 점수 계산용: 사용자가 실제로 고른 것만 표시한다 (상관없음·빈 선택은 고르지 않은 것으로 본다)
    slots_chosen = bool(slots)
    gender_chosen = gender not in (None, "", ANY)
    ages_chosen = not (ages is None or ages == ANY or ages == [] or (isinstance(ages, list) and ANY in ages))
    customer_label = " ".join(part for part in (
        gender if gender_chosen else "",
        "·".join(selected_ages) if ages_chosen else "",
    ) if part)

    return Condition(
        days=selected_days,
        slots=selected_slots,
        genders=selected_genders,
        ages=selected_ages,
        slots_chosen=slots_chosen,
        customer_chosen=gender_chosen or ages_chosen,
        slot_label="·".join(selected_slots) if slots_chosen else "",
        customer_label=customer_label,
    )


def quarter_label(quarter: str) -> str:
    """'20261' -> '2026년 1분기'"""
    return f"{int(quarter[:4])}년 {int(quarter[4])}분기"


def previous_quarter_code(quarter: str) -> str:
    """'20261' -> '20254' (예측 분기 직전 분기 = 기준 데이터 분기)"""
    year, quarter_number = int(quarter[:4]), int(quarter[4])
    if quarter_number == 1:
        return f"{year - 1}4"
    return f"{year}{quarter_number - 1}"


def previous_quarter_label(quarter: str) -> str:
    """'20261' -> '2025년 4분기'"""
    code = previous_quarter_code(quarter)
    return f"{code[:4]}년 {code[4]}분기"


def run_forecast(data: ForecastInput, cond: Condition, context_data=None, model=None) -> dict:
    """예측 결과 (응답 형식 그대로). 모델(최종모델2)로 소분류별 예측 표를 만들어 계산한다.
    데이터가 없으면 '데이터 없음'으로 돌려준다 (추정하지 않는다)."""

    industry = data.industry_code
    group = group_of(industry)
    if group is None or model is None or industry not in model.categories:
        raise UnknownIndustry(f"지원하지 않는 업종 소분류 코드입니다: {industry}")

    features = load_model_features()
    if not features:
        raise FileNotFoundError("상권 특성 데이터(area_industry_stat)가 없습니다.")
    path = ensure_live_db(industry, model, features, context_data)
    repo = SqlitePredictionRepository(path)

    quarter = repo.quarter()
    labels = (quarter_label(quarter), previous_quarter_label(quarter)) if quarter else (None, None)

    if not repo.area_group_exists(data.trdar_cd, industry):
        # 이 상권에 데이터가 없으면 예측과 점수는 내지 않고, 서울 전체 같은 업종의 평균 매출만 보여 준다
        from app.util.industry_map_util import label_by_code
        result = _response("데이터 없음", data.trdar_cd, group, labels, None, None, 0, None, None)
        avg, count = seoul_average(context_data, industry, cond)
        industry_label = label_by_code(industry) or industry
        result["서울_평균_매출"] = None if avg is None else {
            "금액": avg, "상권_수": count,
            "설명": f"이 상권은 데이터가 없어 서울 전체 같은 업종({industry_label}) 상권 {count}곳의 기준 분기(최근 3개월) 실제 매출 평균을 보여 줍니다 (선택 조건 기준)",
        }
        return result

    total, count = repo.area_sum(data.trdar_cd, industry, cond)
    total = max(total, 0.0)
    total = per_store(total, data.trdar_cd, industry) or 0.0  # 가게 1곳당 모델 예측

    neighbor_avg, neighbor_basis = neighbor_condition_avg(context_data, data.trdar_cd, industry, cond)

    sales_sums = adjusted_sales_sums(repo.group_area_sums(industry, cond), industry, cond)
    items = evaluate_items(repo, data.trdar_cd, industry, group, cond, context_data=context_data, budget_max=data.budget_max,
                           store_size=data.store_size, neighbor_avg=neighbor_avg,
                           neighbor_basis=neighbor_basis, sales_sums=sales_sums)
    score = total_score(items=items)
    result = _response("정상", data.trdar_cd, group, labels, int(round(total)), neighbor_avg, count, score, items)
    own_actual = per_store(condition_actual(data.trdar_cd, industry, cond), data.trdar_cd, industry)  # 가게 1곳당
    result["기준_분기_실제_매출"] = int(round(own_actual)) if own_actual is not None else None
    # 예측 합계: 과거 분기 증감 비율(past_quarters.json)을 기준 분기 실제 매출(선택 조건 기준)에 곱한다. 데이터가 없으면 모델 값을 쓴다
    result["모델_예측_합계"] = result["예측_매출_합계"]
    ratio = growth_ratio(data.trdar_cd, industry)
    if own_actual is not None and ratio is not None:
        result["예측_매출_합계"] = int(round(own_actual * ratio))
        result["예측_방식"] = "과거 분기 증감 비율"
    from app.util.industry_map_util import label_by_code
    industry_label = label_by_code(industry) or industry
    result["예측_매출_설명"] = f"이 상권에서 {industry_label} 가게 1곳이 다음 3개월에 벌 것으로 예측한 매출 (선택 조건 기준, 점포 수로 나눈 값)"
    result["기준_분기_실제_매출_설명"] = f"이 상권에서 {industry_label} 가게 1곳이 기준 분기(최근 3개월)에 실제로 번 매출 (선택 조건 기준, 점포 수로 나눈 값)"

    # 서울 전체 같은 업종 상권 중 이 상권의 순위 (가게 1곳당 실제 매출, 같은 조건 기준).
    seoul_vals = {}
    for row in (context_data.rows_by_industry.get(industry, []) if context_data is not None else []):
        value = per_store(condition_actual(str(row["trdar_cd"]), industry, cond), str(row["trdar_cd"]), industry)
        if value is not None:
            seoul_vals[str(row["trdar_cd"])] = value
    if own_actual is not None and str(data.trdar_cd) in seoul_vals:
        count = len(seoul_vals)
        rank = 1 + sum(1 for other_value in seoul_vals.values() if other_value > own_actual)
        top = rank / count * 100
        result["서울_상위"] = {
            "순위": rank, "전체": count, "상위_퍼센트": round(top, 1),
            "설명": f"서울 전체 같은 업종({industry_label}) 상권 {count}곳 중 {rank}위 (상위 {top:.1f}%), 실제 매출 기준",
        }
    else:
        result["서울_상위"] = None
    result["주변_평균"] = None  # 화면에서 빼기로 함 (점수 감점 계산에는 내부적으로 그대로 쓴다)
    result.pop("주변_평균_설명", None)
    return result


def _response(status, trdar_cd, group, labels, predicted, neighbor_avg, count, score, items) -> dict:
    predict_label, base_label = labels
    return {
        "상태": status,
        "상권_코드": trdar_cd,
        "업종_묶음": group,
        "예측_분기": predict_label,
        "기준_데이터": base_label,
        "예측_매출_합계": predicted,
        "주변_평균": neighbor_avg,
        "선택_조합_수": count,
        "점수": score,
        "항목별_점수": items,  # 매출 잠재력, 예산 대비 비용, 경쟁 환경, 고객층 적합성, 시간대 적합성, 상권 안정성 (순서 고정)
    }
