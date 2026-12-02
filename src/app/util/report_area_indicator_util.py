# 상권 적합도 카드의 핵심 지표 4줄 (주 고객층 · 피크 시간 · 여성 비율 · 예상 월매출)
# analysis 의 값은 읽기만 하고, 결과 화면 응답을 만들 때마다 계산한다 (저장하지 않음).
# 계산할 수 없는 항목은 목록에서 뺀다. 오류는 내지 않는다.

AGE_ORDER = ["10", "20", "30", "40", "50", "60_이상"]   # customer_by_age 의 키 순서
AGE_NAME = {"10": "10대", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60_이상": "60대 이상"}
ADJACENT_RATIO = 0.8   # 바로 옆 연령대가 1등의 80% 이상이면 "20~30대"처럼 묶어서 보여 준다


def _positive_numbers(d) -> dict[str, float]:
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if n > 0:
            out[str(k)] = n
    return out


def _main_customer(detail: dict) -> dict | None:
    ages = _positive_numbers(detail.get("customer_by_age"))
    ages = {k: v for k, v in ages.items() if k in AGE_ORDER}
    total = sum(ages.values())
    if not ages or total <= 0:
        return None
    top = max(ages, key=ages.get)
    group = [top]
    # 1등 바로 옆(앞·뒤) 연령대 중 가장 큰 것이 1등의 80% 이상이면 함께 묶는다
    i = AGE_ORDER.index(top)
    neighbors = [AGE_ORDER[j] for j in (i - 1, i + 1) if 0 <= j < len(AGE_ORDER) and AGE_ORDER[j] in ages]
    if neighbors:
        second = max(neighbors, key=ages.get)
        if ages[second] >= ages[top] * ADJACENT_RATIO:
            group = sorted([top, second], key=AGE_ORDER.index)
    share = round(sum(ages[k] for k in group) / total * 100)
    if len(group) == 1:
        value = AGE_NAME[group[0]]
    else:
        a, b = AGE_NAME[group[0]], AGE_NAME[group[1]]
        value = f"{a[:-1]}~{b}"   # "20대" + "30대" → "20~30대"
    return {"key": "mainCustomer", "label": "주 고객층", "value": value,
            "note": f"매출 비중이 높은 연령대 ({share}%)"}


def _peak_hour(detail: dict) -> dict | None:
    hours = _positive_numbers((detail.get("foot_traffic") or {}).get("hour"))
    if not hours:
        return None
    top = max(hours, key=hours.get)
    # 저장된 키는 "11~14" 모양이고, 코드에는 "11_14"도 있어 둘 다 받는다
    start_end = top.replace("_", "~").split("~")
    if len(start_end) != 2:
        return None
    return {"key": "peakTime", "label": "피크 시간", "value": f"{int(start_end[0])}~{int(start_end[1])}시",
            "note": "유동인구가 가장 많은 시간대"}


def _female_ratio(detail: dict) -> dict | None:
    gender = detail.get("customer_by_gender")
    try:
        female, male = float(gender["여"]), float(gender["남"])
    except (TypeError, KeyError, ValueError):
        return None
    if female + male <= 0:
        return None
    return {"key": "femaleRatio", "label": "여성 비율", "value": f"{round(female / (female + male) * 100)}%",
            "note": "남녀 매출 건수 중 여성 비중"}


def _predicted_sales(analysis) -> dict | None:
    sales = getattr(analysis, "analysis_predicted_sales", None)
    if sales is None:
        return None
    quarter = getattr(analysis, "analysis_predict_quarter", None)
    return {"key": "predictedSales", "label": "예상 월매출", "value": f"{int(sales):,}원",
            "note": f"{quarter} 예측" if quarter else "예측 매출"}


def build_key_indicators(analysis) -> list[dict]:
    detail = getattr(analysis, "analysis_result_detail", None)
    detail = detail if isinstance(detail, dict) else {}
    result = []
    for build in (lambda: _main_customer(detail), lambda: _peak_hour(detail),
                  lambda: _female_ratio(detail), lambda: _predicted_sales(analysis)):
        try:
            item = build()
        except Exception:
            item = None
        if item:
            result.append(item)
    return result
