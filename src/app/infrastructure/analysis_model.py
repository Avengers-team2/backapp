"""예측 모델 로드 & 예측

- weights/analysis_model.pth : 매출 예측 (타깃 연령 반영, 입력 44개). 매출 계산에 쓴다.
- weights/closure_model.pth  : 폐업 확률 예측 (입력 34개). 폐업 위험에 쓴다.
- weights/sales_model.pth    : 이전 매출 모델. 지금은 쓰지 않고 남겨만 둔다.
- 파일은 torch.save 로 저장한 dict 이며, 안에 XGBoost 모델(JSON 바이트)과 features 목록이 있다.
- 입력 열 순서는 파일의 features 를 그대로 따른다. 스케일 변환은 하지 않는다.
- analysis_model 의 매출은 로그 값이므로 np.expm1 로 원 단위로 바꾼다.
- 타깃 연령은 숫자로 넣는다: 10대=10, 20대=20, ..., 60대 이상=60 (ML팀 확인 전 임시 값)
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Mapping

import numpy as np
import pandas as pd
import torch
import xgboost as xgb

WEIGHTS_DIR = Path(__file__).resolve().parents[1] / "weights"
ANALYSIS_PATH = WEIGHTS_DIR / "analysis_model.pth"
CLOSURE_PATH = WEIGHTS_DIR / "closure_model.pth"

# 폐업 위험 판정 기준 (폐업 확률이 이 값 이상이면 위험). 사용자 결정: 0.7
CLOSURE_THRESHOLD = 0.7

MODEL_VERSION = "analysis+closure-v1"  # DB 열 길이 30자 이내

AGE_LABELS = ["10대", "20대", "30대", "40대", "50대", "60대 이상"]
AGE_CODE = {"10대": 10, "20대": 20, "30대": 30, "40대": 40, "50대": 50, "60대 이상": 60}
AGE_POP_KEY = {"10대": "10", "20대": "20", "30대": "30", "40대": "40", "50대": "50", "60대 이상": "60_이상"}

# 타깃 연령에 따라 바뀌는 입력 열 (나머지는 상권 통계 열)
SELECTED_COLS = [
    "선택연령",
    "선택연령_유동인구",
    "선택연령_이전분기_log_매출",
    "선택연령_두분기전_log_매출",
    "선택연령_증감률",
]


class MissingModelInput(ValueError):
    """모델 입력 열이 빠졌을 때 (어떤 열이 없는지 메시지에 담는다)"""


@dataclass
class _XgbPack:
    """.pth 한 개를 불러온 것 (XGBoost booster + 입력 열 목록)"""
    features: list[str]
    booster: xgb.Booster

    @classmethod
    def load(cls, path: Path) -> "_XgbPack":
        pack = torch.load(path, weights_only=False)
        booster = xgb.Booster()
        booster.load_model(bytearray(pack["model_json"]))
        return cls(features=list(pack["features"]), booster=booster)

    def build_input(self, values: Mapping[str, float]) -> pd.DataFrame:
        """입력 값 dict -> 이 모델의 입력 1행 (열 순서 = features)"""
        missing = [c for c in self.features if c not in values]
        if missing:
            raise MissingModelInput(f"모델 입력 열이 빠졌습니다: {missing}")
        return pd.DataFrame([{c: float(values[c]) for c in self.features}], columns=self.features)

    def predict(self, x: pd.DataFrame) -> float:
        dm = xgb.DMatrix(x, feature_names=self.features)
        return float(self.booster.predict(dm)[0])

    def contributions(self, x: pd.DataFrame) -> dict[str, float]:
        """열별 기여도 (XGBoost pred_contribs). 매출 모델은 로그 단위이고, 마지막 bias 는 뺀다."""
        dm = xgb.DMatrix(x, feature_names=self.features)
        contrib = self.booster.predict(dm, pred_contribs=True)[0]
        return {name: float(v) for name, v in zip(self.features, contrib[:-1])}


@lru_cache(maxsize=1)
def load_models() -> dict:
    """서버 시작 후 첫 호출 때 한 번만 읽는다."""
    return {"analysis": _XgbPack.load(ANALYSIS_PATH), "closure": _XgbPack.load(CLOSURE_PATH)}


def sales_features() -> list[str]:
    return list(load_models()["analysis"].features)


def _with_age(df: pd.DataFrame, age: str) -> pd.DataFrame:
    """상권 통계 행(들)에 타깃 연령 열을 채운 복사본. 연령 열은 df 의 연령별 열에서 가져온다."""
    key = AGE_POP_KEY[age]
    prev = df[f"이전_{age}_log"].astype(float)
    prev2 = df[f"두분기전_{age}_log"].astype(float)
    out = df.copy()
    out["선택연령"] = float(AGE_CODE[age])
    out["선택연령_유동인구"] = df[f"연령대_{key}_유동인구_수"].astype(float)
    out["선택연령_이전분기_log_매출"] = prev
    out["선택연령_두분기전_log_매출"] = prev2
    out["선택연령_증감률"] = prev - prev2  # 로그 값끼리 뺀다
    return out


def predict_sales_frame(df: pd.DataFrame, age: str) -> np.ndarray:
    """여러 행 × 한 연령 -> 예상 매출(원) 배열"""
    pack = load_models()["analysis"]
    x = _with_age(df, age)[pack.features]
    log_sales = pack.booster.predict(xgb.DMatrix(x, feature_names=pack.features))
    return np.expm1(np.asarray(log_sales))


def predict_result(stats: Mapping[str, float], ages: list[str], top_n: int = 5) -> dict:
    """상권 통계 한 줄 + 타깃 연령들 -> 예상 매출, 연령별 매출, 폐업 확률, 요인 기여도.

    - 연령을 여러 개 고르면 연령마다 예측한 뒤 합계를 낸다 (ML팀 기준). 매출 0인 연령은 합계에 거의 영향이 없다.
    - 요인 기여도는 첫 번째 연령 기준이다 (로그 단위).
    """
    models = load_models()
    analysis, closure = models["analysis"], models["closure"]

    frame = pd.DataFrame([dict(stats)])
    sales_by_age = {}
    top: list[dict] = []
    for i, age in enumerate(ages):
        sales_by_age[age] = float(predict_sales_frame(frame, age)[0])
        if i == 0:
            x = analysis.build_input(_with_age(frame, age).iloc[0].to_dict())
            contrib = analysis.contributions(x)
            top = [
                {"feature": k, "effect": v}
                for k, v in sorted(contrib.items(), key=lambda kv: abs(kv[1]), reverse=True)[:top_n]
            ]

    closure_prob = closure.predict(closure.build_input(stats))
    return {
        "predicted_sales": float(np.sum(list(sales_by_age.values()))),
        "sales_by_age": sales_by_age,
        "closure_probability": closure_prob,
        "closure_risk": closure_prob >= CLOSURE_THRESHOLD,
        "top_factors": top,
    }


def industry_sales_distribution(df: pd.DataFrame, ages: list[str]) -> np.ndarray:
    """업종 안 모든 상권의 예상 매출(원), 정렬 배열. 연령이 여러 개면 연령별 예측의 합계로 본다 (predict_result 와 같은 기준)."""
    per_age = [predict_sales_frame(df, age) for age in ages]
    return np.sort(np.sum(per_age, axis=0))
