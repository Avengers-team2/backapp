"""소분류 -> 업종 묶음 번호 -> 모델 입력 23개 -> 예측 매출 (모델 직접 계산).

- 묶음 번호: 업종 묶음 순서 (group_mapping.json 과 같은 순서, 0~10)
- 상권 특성 6개: area_industry_stat 테이블 값을 묶음 소분류 기준으로 합친다
  - 총_유동인구, 임대료, 상권_면적: 상권 값 (소분류마다 같음)
  - 점포_수: 묶음 안 점포 수 합
  - 개업률, 폐업률: 개업/폐업 점포 합 / 점포 수 합
- 사용자 입력 17개: 요일 7, 시간대 4, 성별 2, 연령대 3 (선택한 조합마다 원핫 1)
"""
import itertools

import numpy as np

from app.forecast import config
from app.forecast.industry_group import GROUPS
from app.forecast.repository import Condition

AREA_FEATURES = ("총_유동인구", "점포_수", "개업률", "폐업률", "임대료", "상권_면적")


def group_number(group: str) -> int:
    return list(GROUPS).index(group)


def area_features(stat_rows: list) -> dict[str, float] | None:
    """묶음 소분류 행들(AreaIndustryStat)을 받아 상권 특성 6개를 만든다. 행이 없으면 None."""
    if not stat_rows:
        return None
    stores = sum(r.store_count for r in stat_rows)
    if stores <= 0:
        return None
    first = stat_rows[0]
    return {
        "총_유동인구": float(first.floating_population),
        "점포_수": float(stores),
        "개업률": sum(r.open_store_count for r in stat_rows) / stores,
        "폐업률": sum(r.close_store_count for r in stat_rows) / stores,
        "임대료": float(first.rent),
        "상권_면적": float(first.area_m2),
    }


def combo_rows(group: str, features: dict[str, float], cond: Condition, columns: list[str]) -> tuple[np.ndarray, int]:
    """선택 조합 하나당 입력 행 1개를 만든다 (열 순서는 모델 열 순서)."""
    base = {c: 0.0 for c in columns}
    base["묶음_번호"] = float(group_number(group))
    for name in AREA_FEATURES:
        base[name] = features[name]
    rows = []
    for day, slot, gender, age in itertools.product(cond.days, cond.slots, cond.genders, cond.ages):
        row = dict(base)
        row[f"요일_{day}"] = 1.0
        row[f"시간대_{slot}"] = 1.0
        row[f"성별_{gender}"] = 1.0
        row[f"연령대_{age}"] = 1.0
        rows.append([row[c] for c in columns])
    return np.array(rows, dtype=np.float32), len(rows)


def predict_group_sum(booster, group: str, features: dict[str, float], cond: Condition) -> tuple[float, int]:
    """선택 조합 전체의 예측 매출 합계와 조합 수. 나무는 MODEL_TREE_LIMIT 개까지만 쓴다."""
    import xgboost as xgb

    columns = list(booster.feature_names)
    matrix, count = combo_rows(group, features, cond, columns)
    dm = xgb.DMatrix(matrix, feature_names=columns)
    preds = booster.predict(dm, iteration_range=(0, config.MODEL_TREE_LIMIT))
    # 음수 예측은 0으로 보정한다 (예측표의 예측_매출_보정과 같은 규칙, final_logic.md)
    preds = np.maximum(preds, 0.0)
    return float(np.sum(preds, dtype=np.float64)), count
