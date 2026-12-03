"""예측표 DB 접근 (SQLite, 읽기 전용).

서비스 로직은 PredictionRepository 인터페이스만 쓴다.
나중에 서버 DB(PostgreSQL 등)로 바꿀 때는 아래 SqlitePredictionRepository 와 같은 메서드를 가진 클래스를 새로 만들고
get_prediction_repository() 만 고치면 된다.
"""
import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.forecast import config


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
    def __init__(self, path: Path = config.PREDICTION_DB_PATH):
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
            clause, p = _in_clause(column, values)
            parts.append(clause)
            params += p
        return " AND ".join(parts), params

    def quarter(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT 예측_분기 FROM {config.PREDICTION_TABLE} LIMIT 1").fetchone()
        return None if row is None else str(row[0])

    def area_group_exists(self, trdar_cd: int, group: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM {config.PREDICTION_TABLE} WHERE 상권_코드 = ? AND 업종_묶음 = ? LIMIT 1",
                (trdar_cd, group),
            ).fetchone()
        return row is not None

    def area_sum(self, trdar_cd: int, group: str, cond: Condition) -> tuple[float, int]:
        where, params = self._where(cond)
        with self._connect() as conn:
            total, count = conn.execute(
                f"SELECT COALESCE(MAX(0, SUM(예측_매출)), 0), COUNT(*) FROM {config.PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? AND {where}",
                [trdar_cd, group, *params],
            ).fetchone()
        return float(total), int(count)

    def dong_of(self, trdar_cd: int, group: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT 행정동_코드 FROM {config.PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? AND 행정동_코드 IS NOT NULL LIMIT 1",
                (trdar_cd, group),
            ).fetchone()
        return None if row is None else str(row[0])

    def neighbor_sums(self, dong: str, group: str, exclude_trdar: int, cond: Condition) -> list[float]:
        where, params = self._where(cond)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT MAX(0, SUM(예측_매출)) FROM {config.PREDICTION_TABLE} "
                f"WHERE 행정동_코드 = ? AND 업종_묶음 = ? AND 상권_코드 != ? AND {where} "
                f"GROUP BY 상권_코드",
                [dong, group, exclude_trdar, *params],
            ).fetchall()
        return [float(r[0]) for r in rows]

    def groups_for_area(self, trdar_cd: int) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT 업종_묶음 FROM {config.PREDICTION_TABLE} WHERE 상권_코드 = ?",
                (trdar_cd,),
            ).fetchall()
        return {r[0] for r in rows}

    def all_area_codes(self) -> set[str]:
        if self._area_cache is None:
            with self._connect() as conn:
                rows = conn.execute(f"SELECT DISTINCT 상권_코드 FROM {config.PREDICTION_TABLE}").fetchall()
            self._area_cache = {str(r[0]) for r in rows}
        return set(self._area_cache)

    def group_area_sums(self, group: str, cond: Condition) -> dict[int, float]:
        where, params = self._where(cond)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT 상권_코드, MAX(0, SUM(예측_매출)) FROM {config.PREDICTION_TABLE} "
                f"WHERE 업종_묶음 = ? AND {where} GROUP BY 상권_코드",
                [group, *params],
            ).fetchall()
        return {int(r[0]): float(r[1]) for r in rows}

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
                f"SELECT {column}, MAX(0, SUM(예측_매출)) FROM {config.PREDICTION_TABLE} "
                f"WHERE 업종_묶음 = ? GROUP BY {column}",
                (group,),
            ).fetchall()
        total = sum(float(v or 0) for _, v in rows)
        if total <= 0:
            return {}
        return {str(k): float(v or 0) / total for k, v in rows}

    def area_breakdown(self, trdar_cd: int, group: str, column: str) -> dict[str, float]:
        if column not in ("시간대", "성별", "연령대"):
            raise ValueError(column)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {column}, MAX(0, SUM(예측_매출)) FROM {config.PREDICTION_TABLE} "
                f"WHERE 상권_코드 = ? AND 업종_묶음 = ? GROUP BY {column}",
                (trdar_cd, group),
            ).fetchall()
        total = sum(float(v or 0) for _, v in rows)
        if total <= 0:
            return {}
        return {str(k): float(v or 0) / total for k, v in rows}

    def _shares(self, group: str, cond_sql: str, params: list[str]) -> dict[int, float]:
        """상권별 (조건에 맞는 합계 / 전체 합계). CASE 식의 ? 값을 앞에, 업종 묶음 값을 뒤에 넣는다."""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT 상권_코드, MAX(0, SUM(CASE WHEN {cond_sql} THEN 예측_매출 ELSE 0 END)), MAX(0, SUM(예측_매출)) "
                f"FROM {config.PREDICTION_TABLE} WHERE 업종_묶음 = ? GROUP BY 상권_코드",
                [*params, group],
            ).fetchall()
        out: dict[int, float] = {}
        for trdar, num, den in rows:
            if den and den > 0:
                out[int(trdar)] = float(num or 0) / float(den)
        return out


@lru_cache(maxsize=1)
def get_prediction_repository() -> PredictionRepository:
    return SqlitePredictionRepository()
