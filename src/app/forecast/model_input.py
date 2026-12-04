"""업종 소분류 + 상권 특성 6개 + 선택 조합 -> 예측 매출 (최종모델2).

- 소분류_코드: 범주형 (모델의 category_codes_business 순서)
- 상권 특성 6개: area_industry_stat 의 소분류 행 값 그대로 (총_유동인구, 점포_수, 개업률, 폐업률, 임대료, 상권_면적)
- 조합 원핫: 요일 7, 시간대 4(새벽/오전/오후/저녁), 성별 2(남성/여성), 연령대 3(청년/중년/장년)
"""
import itertools

import numpy as np
import pandas as pd
import xgboost as xgb

from app.forecast.model import LoadedModel
from app.forecast.repository import Condition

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
    area_block = pd.DataFrame([[a[name] for name in AREA_FEATURES] for a in areas], columns=list(AREA_FEATURES))
    frame[list(AREA_FEATURES)] = area_block.loc[np.repeat(np.arange(n_areas), n_combo)].to_numpy()
    for j, (day, slot, gender, age) in enumerate(combo_list):
        rows = np.arange(j, n_areas * n_combo, n_combo)
        for col in (f"요일_{day}", f"시간대_{slot}", f"성별_{gender}", f"연령대_{age}"):
            frame.loc[rows, col] = 1.0
    frame[CODE_COLUMN] = pd.Categorical([industry] * (n_areas * n_combo), categories=list(model.categories))
    frame = frame[list(model.feature_names)]

    dm = xgb.DMatrix(frame, enable_categorical=True)
    preds = model.booster.predict(dm, iteration_range=(0, model.tree_limit))
    return preds.reshape(n_areas, n_combo)
