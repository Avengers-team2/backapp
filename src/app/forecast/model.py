"""XGBoost 07c 모델 로드 (final_model_07c.json -> Booster).

지금 예측 응답은 예측표 DB 값으로 만든다. 이 모델은 로드 가능 여부 확인과 나중의 실시간 예측용으로 둔다.
"""
from functools import lru_cache

from app.forecast import config


@lru_cache(maxsize=1)
def load_booster():
    import xgboost as xgb

    if not config.MODEL_PATH.exists():
        raise FileNotFoundError(f"모델 파일이 없습니다: {config.MODEL_PATH}")
    booster = xgb.Booster()
    booster.load_model(str(config.MODEL_PATH))
    return booster


def predict_sales(booster, features: dict[str, float]) -> float:
    """입력 23개(열 이름 -> 값) -> 예측 매출. 나무는 MODEL_TREE_LIMIT 개까지만 쓴다 (예측표와 같은 값)."""
    import pandas as pd
    import xgboost as xgb

    columns = list(booster.feature_names)
    row = pd.DataFrame([[float(features[c]) for c in columns]], columns=columns)
    dm = xgb.DMatrix(row, feature_names=columns)
    return float(booster.predict(dm, iteration_range=(0, config.MODEL_TREE_LIMIT))[0])
