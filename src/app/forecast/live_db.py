"""업종 소분류별 예측 표 (최종모델2).

업종 하나에 대해 모든 상권 x 168개 조합을 모델로 계산해서 SQLite 파일로 저장한다.
파일 구조는 예측표(조합_예측)와 같아서 저장소 쿼리를 그대로 쓴다. 업종_묶음 열에는 소분류 코드를 넣는다.
모델 태그(config.MODEL_TAG)가 같으면 한 번 만든 파일을 다시 쓴다.
"""
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.forecast import config
from app.forecast.model import LoadedModel
from app.forecast.model_input import combos, predict_matrix
from app.forecast.repository import Condition

ALL_CONDITION = Condition(
    days=("월", "화", "수", "목", "금", "토", "일"), slots=("새벽", "오전", "오후", "저녁"),
    genders=("남성", "여성"), ages=("청년", "중년", "장년"),
)


def next_quarter(q: str) -> str:
    """기준 분기 다음 분기 (20254 -> 20261)"""
    year, qq = int(q[:4]), int(q[4])
    return f"{year + 1}1" if qq == 4 else f"{year}{qq + 1}"


def live_db_path(industry: str) -> Path:
    return config.LIVE_DIR / f"{config.MODEL_TAG}_{industry}.db"


def _base_quarter(features: dict) -> str:
    return max(q for q, _, _ in features)


def ensure_live_db(industry: str, model: LoadedModel, features: dict, ctx) -> Path:
    """업종의 예측 표 파일 경로. 없으면 모델로 계산해서 만든다."""
    path = live_db_path(industry)
    if path.exists():
        return path
    config.LIVE_DIR.mkdir(parents=True, exist_ok=True)

    base = _base_quarter(features)
    pred_quarter = next_quarter(base)
    areas = sorted((trdar, feats) for (q, trdar, code), feats in features.items()
                   if q == base and code == industry)
    combo_list = combos(ALL_CONDITION)
    preds = predict_matrix(model, industry, [f for _, f in areas], ALL_CONDITION)

    from app.forecast.industry_group import group_of
    group = group_of(industry)
    dong_of = {}
    if ctx is not None:
        for (trdar, g), area in ctx.by_area_group.items():
            if g == group:
                dong_of[trdar] = area.dong_code

    tmp = path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    now = datetime.now().isoformat(timespec="seconds")
    with closing(sqlite3.connect(tmp)) as conn, conn:
        conn.execute(
            "CREATE TABLE 조합_예측 (상권_코드 INTEGER, 행정동_코드 TEXT, 업종_묶음 TEXT, 요일 TEXT, "
            "시간대 TEXT, 성별 TEXT, 연령대 TEXT, 예측_매출 REAL, 예측_분기 TEXT, 생성_시각 TEXT)")
        rows = []
        for i, (trdar, _) in enumerate(areas):
            dong = dong_of.get(trdar)
            for j, (day, slot, gender, age) in enumerate(combo_list):
                rows.append((int(trdar), dong, industry, day, slot, gender, age,
                             float(preds[i, j]), pred_quarter, now))
        conn.executemany("INSERT INTO 조합_예측 VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        conn.execute("CREATE INDEX idx_area ON 조합_예측(상권_코드, 업종_묶음)")
        conn.execute("CREATE INDEX idx_dong ON 조합_예측(행정동_코드, 업종_묶음)")
    os.replace(tmp, path)
    return path
