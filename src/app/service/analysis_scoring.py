"""항목별 점수 · 근거 문장 계산 (모델 결과 + 상권 데이터 + 사용자 입력 비교)

점수 규칙 (사용자 결정 반영)
- 매출 잠재력  : 예상 매출의 업종 내 순위(70%) + 창업 예산이 필요 비용(임대료+권리금)을 감당하는 정도(30%)
- 경쟁 환경    : 같은 업종 유사 점포가 업종 내에서 얼마나 적은지 (적을수록 높음)
- 고객층 적합성: 타깃 연령·성별 유동인구 비중이 상권 평균 대비 얼마나 큰지 (입력한 경우만)
- 시간대 적합성: 영업 시간대에 해당하는 유동인구 비중이 상권 평균 대비 얼마나 큰지 (입력한 경우만)
- 폐업 위험    : 100 - 폐업 확률(%)
- 상권 안정성  : 상권 영업 개월 평균 / 서울 평균 개월

비율 점수 공통 식: 비율 1.0(평균 수준) -> 67점, 1.5 이상 -> 100점.
임대료·권리금 열은 만원 단위라고 가정한다.
"""
from functools import lru_cache

import numpy as np

from app.infrastructure import analysis_serving as serving
from app.infrastructure.analysis_model import CLOSURE_THRESHOLD, industry_sales_distribution

SCORING_VERSION = "rule-v2"  # 점수 규칙·문장이 바뀌면 올린다 (저장된 예전 결과를 다시 계산하게 함)

AGE_KEYS = ["10", "20", "30", "40", "50", "60_이상"]
TARGET_AGE_TO_KEY = {"10대": "10", "20대": "20", "30대": "30", "40대": "40", "50대": "50", "60대 이상": "60_이상"}
HOUR_BANDS = [("00_06", 0, 6), ("06_11", 6, 11), ("11_14", 11, 14), ("14_17", 14, 17), ("17_21", 17, 21), ("21_24", 21, 24)]
GENDER_COL = {"여성": "여성_유동인구_수", "남성": "남성_유동인구_수"}

KEY_INDUSTRY = serving.KEY_INDUSTRY
KEY_TRDAR = serving.KEY_TRDAR


def _ratio_score(ratio: float | None) -> float | None:
    if ratio is None:
        return None
    return float(min(100.0, 100.0 * ratio / 1.5))


@lru_cache(maxsize=256)
def _industry_frame(industry_cd: str):
    t = serving.table()
    return t[t[KEY_INDUSTRY] == industry_cd]


@lru_cache(maxsize=512)
def _industry_sales(industry_cd: str, ages: tuple[str, ...]) -> np.ndarray:
    """업종 내 모든 상권의 예상 매출(원), 정렬된 배열 (순위 계산용). 같은 연령 조건끼리 비교한다."""
    return industry_sales_distribution(_industry_frame(industry_cd), list(ages))


def _percentile_below(sorted_values: np.ndarray, value: float) -> float:
    """값보다 작거나 같은 비율 (0~100)"""
    if sorted_values.size == 0:
        return 50.0
    return float(np.searchsorted(sorted_values, value, side="right") / sorted_values.size * 100)


def _operating_hours(open_hour: int | None, close_hour: int | None) -> set[int] | None:
    if open_hour is None or close_hour is None:
        return None
    end = close_hour + 24 if close_hour <= open_hour else close_hour
    return {h % 24 for h in range(open_hour, end)}


def score_all(
    *,
    trdar_cd: str,
    industry_cd: str,
    stats: dict,
    predicted_sales: float,
    closure_probability: float,
    target_ages: list[str],
    target_gender: str | None,
    open_hour: int | None,
    close_hour: int | None,
    budget_manwon: float | None,
    ages: list[str],
) -> dict:
    """항목별 점수·근거·문장을 계산한다. 입력이 없는 항목은 score 를 None 으로 둔다.
    ages: 매출 예측에 쓴 타깃 연령 목록 (업종 내 순위도 같은 연령 기준으로 비교한다)."""
    indicators: dict[str, dict] = {}
    risks: list[str] = []
    improvements: list[str] = []

    # 1) 매출 잠재력 (순위 70% + 예산 적합 30%)
    rank_pct = _percentile_below(_industry_sales(industry_cd, tuple(ages)), predicted_sales)
    needed = float(stats.get("환산임대료_전체", 0.0)) + float(stats.get("서울_권리금_평균_만원", 0.0))
    budget_part = None
    if budget_manwon and needed > 0:
        budget_part = float(min(100.0, 100.0 * budget_manwon / needed))
    sales_score = rank_pct if budget_part is None else 0.7 * rank_pct + 0.3 * budget_part
    indicators["sales"] = {
        "score": round(sales_score, 1),
        "detail": f"예상 매출이 이 업종 상권 중 상위 {100 - rank_pct:.0f}%" + (
            f", 창업 예산이 필요 비용의 {budget_manwon / needed * 100:.0f}%" if budget_part is not None else ""),
        "reason": None if budget_part is not None else "창업 예산이 없어 예산 부분은 빼고 계산했습니다",
    }
    if rank_pct < 50:
        improvements.append("같은 업종 상권 중 예상 매출이 낮은 편입니다. 매출이 높은 상권과 비교해 보세요.")

    # 2) 경쟁 환경 (유사 업종 점포가 적을수록 높음)
    frame = _industry_frame(industry_cd)
    mine_similar = float(stats.get("유사_업종_점포_수", 0.0))
    crowd_pct = float(np.mean(frame["유사_업종_점포_수"].to_numpy() >= mine_similar) * 100)
    fewer_pct = float(np.mean(frame["유사_업종_점포_수"].to_numpy() < mine_similar) * 100)
    indicators["competition"] = {
        "score": round(crowd_pct, 1),
        "detail": (
            f"이 상권에 비슷한 업종 점포가 {mine_similar:.0f}개로, 같은 업종 상권 중 {fewer_pct:.0f}%보다 많아 "
            + ("경쟁이 치열한 편" if crowd_pct < 50 else "경쟁이 적은 편")
        ),
        "reason": None,
    }
    if crowd_pct < 50:
        risks.append(f"유사 업종 점포가 {mine_similar:.0f}개로 많은 편입니다.")

    # 3) 고객층 적합성 (입력한 타깃 기준)
    age_total = sum(float(stats.get(f"연령대_{k}_유동인구_수", 0.0)) for k in AGE_KEYS)
    chosen_keys = [TARGET_AGE_TO_KEY[a] for a in target_ages if a in TARGET_AGE_TO_KEY]
    ratios = []
    if chosen_keys and age_total > 0:
        age_sum = sum(float(stats.get(f"연령대_{k}_유동인구_수", 0.0)) for k in chosen_keys)
        ratios.append((age_sum / age_total) / (len(chosen_keys) / len(AGE_KEYS)))
    if target_gender == "상관없음":
        ratios.append(1.0)
    elif target_gender in GENDER_COL:
        male, female = float(stats.get("남성_유동인구_수", 0.0)), float(stats.get("여성_유동인구_수", 0.0))
        if male + female > 0:
            share = float(stats.get(GENDER_COL[target_gender], 0.0)) / (male + female)
            ratios.append(share / 0.5)
    if ratios:
        cust = _ratio_score(float(np.mean(ratios)))
        indicators["customer"] = {"score": round(cust, 1), "detail": "입력한 타깃 연령·성별의 상권 손님 비중 기준", "reason": None}
        if cust < 50:
            risks.append("입력한 타깃 고객층이 이 상권의 주 손님층과 다릅니다.")
            improvements.append("이 상권에서 많은 연령대·성별에 맞춰 메뉴나 홍보를 조정해 보세요.")
    else:
        indicators["customer"] = {"score": None, "detail": None, "reason": "타깃 고객층을 입력하지 않아 점수를 계산하지 않았습니다"}

    # 4) 시간대 적합성 (영업 시간 기준)
    hours = _operating_hours(open_hour, close_hour)
    hour_total = sum(float(stats.get(f"시간대_{b}_유동인구_수", 0.0)) for b, _, _ in HOUR_BANDS)
    if hours and hour_total > 0:
        covered = [b for b, a, e in HOUR_BANDS if any(h in hours for h in range(a, e))]
        cover_sum = sum(float(stats.get(f"시간대_{b}_유동인구_수", 0.0)) for b in covered)
        time_ratio = (cover_sum / hour_total) / (len(covered) / len(HOUR_BANDS)) if covered else 0.0
        time_score = _ratio_score(time_ratio)
        indicators["time"] = {"score": round(time_score, 1), "detail": "영업 시간대의 상권 유동인구 비중 기준", "reason": None}
        if time_score < 50:
            risks.append("영업 시간대에 이 상권의 유동인구가 적은 편입니다.")
            improvements.append("유동인구가 많은 시간대(상권 시간대별 데이터 참고)로 영업 시간을 조정해 보세요.")
    else:
        indicators["time"] = {"score": None, "detail": None, "reason": "영업 시간을 정하지 않아 점수를 계산하지 않았습니다"}

    # 5) 폐업 위험 (확률이 높을수록 낮은 점수)
    closure_score = 100.0 * (1.0 - closure_probability)
    indicators["closure"] = {
        "score": round(closure_score, 1),  # 종합 점수 계산용 (위험이 높을수록 낮음)
        "risk_percent": round(closure_probability * 100, 1),  # 화면 표시용 폐업 위험도 (높을수록 위험)
        "detail": f"다음 분기 폐업 확률 {closure_probability * 100:.1f}%",
        "reason": None,
    }
    if closure_probability >= CLOSURE_THRESHOLD:
        risks.append(f"다음 분기 폐업 확률이 {closure_probability * 100:.1f}%로 높습니다.")

    # 6) 상권 안정성 (운영 영업 개월이 서울 평균보다 길수록 높음)
    own_months = float(stats.get("운영_영업_개월_평균", 0.0))
    seoul_months = float(stats.get("서울_운영_영업_개월_평균", 0.0))
    stab = _ratio_score(own_months / seoul_months) if seoul_months > 0 else None
    indicators["stability"] = {
        "score": None if stab is None else round(stab, 1),
        "detail": f"평균 운영 영업 {own_months:.1f}개월 (서울 평균 {seoul_months:.1f}개월)" if stab is not None else None,
        "reason": None if stab is not None else "서울 평균 데이터가 없어 점수를 계산하지 않았습니다",
    }

    scored = [v["score"] for v in indicators.values() if v["score"] is not None]
    total = round(float(np.mean(scored)), 1) if scored else None
    closure_grade = "낮음" if closure_probability < 0.3 else "보통" if closure_probability < CLOSURE_THRESHOLD else "높음"

    return {
        "indicators": indicators,
        "total_score": total,
        "closure_grade": closure_grade,
        "risks": risks,
        "improvements": improvements,
        "rank_percent": round(100 - rank_pct, 1),
        "store_count": int(float(stats.get("점포_수", 0.0))),
        "similar_store_count": int(mine_similar),
        "trdar_cd": trdar_cd,
    }
