"""상권 매출 예측 계산 (예측표 DB 조회 기준)

흐름
1) 입력 조건을 정리한다 (빈 선택 = 전체, 상관없음 = 남성·여성 / 청년·중년·장년 모두)
2) 업종 소분류 -> 업종 묶음
3) 내 상권의 선택 조합 예측_매출을 모두 더하고, 합계가 0 미만이면 0으로 한다 -> 예측 매출 합계
4) 같은 행정동·같은 업종 묶음의 다른 상권들 각각의 같은 조건 합계를 구해 평균 -> 주변 평균 (없으면 None)
5) 점수 (기준 미정이라 None)
"""
from dataclasses import dataclass

from app.forecast import industry_group
from app.forecast.repository import Condition, PredictionRepository
from app.forecast.scoring import evaluate_items, total_score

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
    bad = [v for v in values if v not in allowed]
    if bad:
        raise InvalidCondition(f"{name} 값이 올바르지 않습니다: {bad} (가능한 값: {list(allowed)})")
    return tuple(a for a in allowed if a in values)


def build_condition(
    days: list[str] | None,
    slots: list[str] | None,
    gender: str | None,
    ages: list[str] | str | None,
) -> Condition:
    """입력 값 -> 예측 조건 (빈 값은 전체로 채운다)"""
    days_t = _pick(list(days or []), ALL_DAYS, "영업 요일")
    slots_t = _pick(list(slots or []), ALL_SLOTS, "운영 시간대")

    if gender in (None, "", ANY):
        genders_t = ALL_GENDERS
    elif gender in ALL_GENDERS:
        genders_t = (gender,)
    else:
        raise InvalidCondition(f"타깃 성별 값이 올바르지 않습니다: {gender} (남성/여성/상관없음)")

    if ages is None or ages == ANY or ages == []:
        ages_t = ALL_AGES
    elif isinstance(ages, str):
        raise InvalidCondition(f"타깃 연령대 값이 올바르지 않습니다: {ages} (청년/중년/장년 목록 또는 상관없음)")
    elif ANY in ages:
        ages_t = ALL_AGES
    else:
        ages_t = _pick(list(ages), ALL_AGES, "타깃 연령대")

    # 점수 계산용: 사용자가 실제로 고른 것만 표시한다 (상관없음·빈 선택은 고르지 않은 것으로 본다)
    slots_chosen = bool(slots)
    gender_chosen = gender not in (None, "", ANY)
    ages_chosen = not (ages is None or ages == ANY or ages == [] or (isinstance(ages, list) and ANY in ages))
    customer_label = " ".join(p for p in (
        gender if gender_chosen else "",
        "·".join(ages_t) if ages_chosen else "",
    ) if p)

    return Condition(
        days=days_t,
        slots=slots_t,
        genders=genders_t,
        ages=ages_t,
        slots_chosen=slots_chosen,
        customer_chosen=gender_chosen or ages_chosen,
        slot_label="·".join(slots_t) if slots_chosen else "",
        customer_label=customer_label,
    )


def quarter_label(q: str) -> str:
    """'20261' -> '2026년 1분기'"""
    return f"{int(q[:4])}년 {int(q[4])}분기"


def previous_quarter_code(q: str) -> str:
    """'20261' -> '20254' (예측 분기 직전 분기 = 기준 데이터 분기)"""
    year, qtr = int(q[:4]), int(q[4])
    if qtr == 1:
        return f"{year - 1}4"
    return f"{year}{qtr - 1}"


def previous_quarter_label(q: str) -> str:
    """'20261' -> '2025년 4분기'"""
    code = previous_quarter_code(q)
    return f"{code[:4]}년 {code[4]}분기"



def run_forecast(data: ForecastInput, cond: Condition, ctx=None, model=None) -> dict:
    """예측 결과 (응답 형식 그대로). 모델(최종모델2)로 소분류별 예측 표를 만들어 계산한다.
    데이터가 없으면 '데이터 없음'으로 돌려준다 (추정하지 않는다)."""
    from app.forecast.actual import condition_actual, neighbor_condition_avg
    from app.forecast.context import load_model_features
    from app.forecast.live_db import ensure_live_db
    from app.forecast.repository import SqlitePredictionRepository

    industry = data.industry_code
    group = industry_group.group_of(industry)
    if group is None or model is None or industry not in model.categories:
        raise UnknownIndustry(f"지원하지 않는 업종 소분류 코드입니다: {industry}")

    features = load_model_features()
    if not features:
        raise FileNotFoundError("상권 특성 데이터(area_industry_stat)가 없습니다.")
    path = ensure_live_db(industry, model, features, ctx)
    repo = SqlitePredictionRepository(path)

    quarter = repo.quarter()
    labels = (quarter_label(quarter), previous_quarter_label(quarter)) if quarter else (None, None)

    if not repo.area_group_exists(data.trdar_cd, industry):
        # 이 상권에 데이터가 없으면 예측과 점수는 내지 않고, 서울 전체 같은 업종의 평균 매출만 보여 준다
        from app.forecast.actual import seoul_average
        from app.util.industry_map_util import label_by_code
        result = _response("데이터 없음", data.trdar_cd, group, labels, None, None, 0, None, None)
        avg, n = seoul_average(ctx, industry, cond)
        up = label_by_code(industry) or industry
        result["서울_평균_매출"] = None if avg is None else {
            "금액": avg, "상권_수": n,
            "설명": f"이 상권은 데이터가 없어 서울 전체 같은 업종({up}) 상권 {n}곳의 기준 분기(최근 3개월) 실제 매출 평균을 보여 줍니다 (선택 조건 기준)",
        }
        return result

    total, count = repo.area_sum(data.trdar_cd, industry, cond)
    total = max(total, 0.0)

    neighbor_avg, neighbor_basis = neighbor_condition_avg(ctx, data.trdar_cd, industry, cond)

    items = evaluate_items(repo, data.trdar_cd, industry, group, cond, ctx=ctx, budget_max=data.budget_max,
                           store_size=data.store_size, neighbor_avg=neighbor_avg,
                           neighbor_basis=neighbor_basis)
    score = total_score(items=items)
    result = _response("정상", data.trdar_cd, group, labels, int(round(total)), neighbor_avg, count, score, items)
    own_actual = condition_actual(data.trdar_cd, industry, cond)
    result["기준_분기_실제_매출"] = int(round(own_actual)) if own_actual is not None else None
    from app.util.industry_map_util import label_by_code
    up = label_by_code(industry) or industry
    result["예측_매출_설명"] = f"이 상권에서 사용자가 고른 업종({up})이 다음 3개월에 벌 것으로 모델이 예측한 값 (선택 조건 기준)"
    result["기준_분기_실제_매출_설명"] = f"이 상권에서 같은 업종({up})이 기준 분기(최근 3개월)에 실제로 번 값 (선택 조건 기준)"

    # 서울 전체 같은 업종 상권 중 이 상권의 순위 (실제 매출, 같은 조건 기준). 주변 평균 대신 보여준다.
    seoul_vals = {}
    for r in (ctx.rows_by_industry.get(industry, []) if ctx is not None else []):
        v = condition_actual(str(r["trdar_cd"]), industry, cond)
        if v is not None:
            seoul_vals[str(r["trdar_cd"])] = v
    if own_actual is not None and str(data.trdar_cd) in seoul_vals:
        n = len(seoul_vals)
        rank = 1 + sum(1 for x in seoul_vals.values() if x > own_actual)
        top = rank / n * 100
        result["서울_상위"] = {
            "순위": rank, "전체": n, "상위_퍼센트": round(top, 1),
            "설명": f"서울 전체 같은 업종({up}) 상권 {n}곳 중 {rank}위 (상위 {top:.1f}%), 실제 매출 기준",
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
