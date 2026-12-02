"""상권 매출 예측 설정값.

경로는 환경변수로 바꿀 수 있고, 없으면 아래 기본값(src/app 밑 폴더)을 쓴다.
"""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]  # src/app

# 예측표 DB (SQLite, 테이블 조합_예측)
PREDICTION_DB_PATH = Path(os.getenv("FORECAST_DB_PATH", APP_DIR / "data" / "analysis_result" / "prediction_combo.db"))
PREDICTION_TABLE = "조합_예측"

# 모델 파일 (XGBoost Booster, json 형식)
MODEL_PATH = Path(os.getenv("FORECAST_MODEL_PATH", APP_DIR / "weights" / "final_model_07c.json"))

# 모델 예측에 쓰는 나무 개수. 검증에서 가장 좋았던 값(2,649)이며, 예측표 값과 맞추려면 이 개수까지만 쓴다.
# 전체 나무(2,699개)를 쓰면 값이 달라진다.
MODEL_TREE_LIMIT = 2649

# analysis 테이블에 저장하는 모델 버전 (30자 이내). 이 값이 다르면 옛 결과로 보고 다시 계산한다.
MODEL_VERSION = "forecast-07c-v13"  # v13: 시간대 점수에 경쟁 감점 반영. v12: 위험·개선 문장 추가. v11: analysis_result_detail 추가. v10: 예산 금액 10만원 단위 표기. v9: 정보판(info_panel), 참고 매출 추가. v8: 예산 = 보증금(12개월)+인테리어+권리금, 점수 구간 변경. v7: 매출 근거에 주변 평균, 예산 문구. v6: 시간대=유동인구, 고객층=업종 평균 비교, 총점 가중 평균 (옛 결과는 다시 계산한다)

# 점수 구간 기준. 팀이 정하기 전까지 비워 둔다. (항목별 몇 % 이상이면 몇 점인지)
SCORE_CRITERIA: dict = {}
