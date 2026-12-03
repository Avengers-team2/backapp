"""최종모델2(소분류 63개) 로드. final_model2_10.pth -> XGBoost Booster + 소분류 목록 + 나무 개수."""
from dataclasses import dataclass
from functools import lru_cache

from app.forecast import config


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

    if not config.MODEL_PATH.exists():
        raise FileNotFoundError(f"모델 파일이 없습니다: {config.MODEL_PATH}")
    package = torch.load(config.MODEL_PATH, map_location="cpu", weights_only=True)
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
