import re

from app.schema.report_ai_schema import (
    CostItem,
    FinanceCheck,
    FinanceRaw,
    ItemGrade,
    ItemReview,
    Suggestion,
)


# 1. 일치로 볼 허용 오차 (원문은 "약 670만 원"처럼 반올림이 많음)
TOLERANCE_RATE = 0.01    # 1% 이내면 일치

# 1-1. 투자금 회수 기간 허용 오차 (원문은 "약 8개월"처럼 반올림이 많아 1%로는 너무 엄격함)
PAYBACK_TOLERANCE_MONTHS = 0.5    # 0.5개월 차이까지 일치

# 1-2. 손익분기점 허용 오차 (원문은 "약 3,150만 원"처럼 어림값이 많음)
BREAK_EVEN_TOLERANCE_RATE = 0.05    # 5% 이내면 일치

# 1-3. 월 운영 비용 중 매출에 따라 변하는 비용(변동비) 항목 이름 → 손익분기점 계산 때 고정비에서 뺀다
VARIABLE_COST_PATTERN = r"재료|자재|원가|식자재|원재료|생화|매입|부자재"

# 2. 항목별 배점 (예시 PDF 기준 가안, 합계 100)
ITEM_WEIGHTS = {
    "item_differentiation": 20,
    "market_customer": 20,
    "business_model_profit": 20,
    "marketing": 15,
    "operation_plan": 15,
    "risk_management": 10,
}


# 비용 항목 금액의 합 (금액이 하나도 없으면 None)
def sum_items(items: list[CostItem]) -> int | None:
    total = 0
    found = False          # 금액이 하나라도 있었는지

    for item in items:
        if item.amount is None:
            continue       # 금액 없는 항목은 건너뜀
        total += item.amount
        found = True

    return total if found else None


# 원 → "7,000만 원" 글자 (계산은 원 단위 정수로 하고, 표시만 만 원 단위로 반올림)
def to_manwon(won: int | float) -> str:
    return f"{round(won / 10000):,}만 원"


def to_months(months: int | float) -> str:
    # 10.0 → "10", 11.4 → "11.4" (PDF에 "10.0개월"로 찍히지 않게)
    if float(months).is_integer():
        return f"{int(months)}"
    return f"{months}"


# 원문 수치와 계산값이 허용 오차(TOLERANCE_RATE) 안에서 같은지
def is_match(original: float, calculated: float) -> bool:
    if original == 0:
        return original == calculated

    diff = abs(original - calculated) / original
    return diff <= TOLERANCE_RATE


# 창업 비용 세부 항목의 합 = 적힌 합계?
#  - 합계 행은 항목에서 이미 빠져 있다. 합산에 쓴 항목 수와 목록을 계산식에 같이 보여 준다 ("7개 항목 합산: 2,000만 원 + … = 6,500만 원").
#  - 표 행 수와 읽은 항목 수가 다르면 불일치가 아니라 "검산 불가"(표를 다 읽지 못함)로 두고 감점하지 않는다.
def check_startup_total(finance: FinanceRaw) -> FinanceCheck:
    label = "창업 비용 합계"
    items = [item for item in finance.startup_costs if item.amount is not None]
    calculated = sum_items(finance.startup_costs)
    original = finance.startup_cost_total

    # 계산할 값이나 원문 합계가 없으면 근거 누락
    if calculated is None or original is None:
        return FinanceCheck(
            label=label,
            original=to_manwon(original) if original is not None else None,
            formula=None,
            result="근거 누락",
        )

    parts = [to_manwon(item.amount) for item in items]
    formula = f"{len(items)}개 항목 합산: " + " + ".join(parts) + f" = {to_manwon(calculated)}"

    rows = finance.startup_row_count
    if rows is not None and rows != len(items):
        return FinanceCheck(
            label=label,
            original=to_manwon(original),
            formula=f"표 {rows}행 중 {len(items)}개 항목만 읽어 검산할 수 없음 ({formula})",
            result="검산 불가",
        )

    result = "일치" if is_match(original, calculated) else "불일치"

    return FinanceCheck(
        label=label,
        original=to_manwon(original),
        formula=formula,
        result=result,
    )


# 자금 조달 합계가 창업 비용 이상인가? (모자랄 때만 불일치)
def check_funding(finance: FinanceRaw) -> FinanceCheck:
    label = "자금 조달"

    fund = sum_items(finance.funding)
    cost = sum_items(finance.startup_costs)

    if fund is None or cost is None:
        return FinanceCheck(label=label, original=None, formula=None, result="근거 누락")

    parts = [to_manwon(item.amount) for item in finance.funding if item.amount is not None]
    original = to_manwon(fund)   # 원문 수치 칸에는 합계만 (구성 항목은 계산식 칸에)

    # 계산식: "4,500만 원 + 3,000만 원 = 7,500만 원"
    formula = " + ".join(parts) + f" = {to_manwon(fund)}"

    # 모은 돈이 쓸 돈보다 많은지/적은지 설명 붙이기
    gap = fund - cost
    if gap > 0:
        formula += f" (비용 합계보다 {to_manwon(gap)} 많음)"
    elif gap < 0:
        formula += f" (비용 합계보다 {to_manwon(-gap)} 부족)"

    # 모은 돈이 쓸 돈보다 모자랄 때만 불일치 (남는 돈은 운전자금·예비비라 오류가 아님)
    result = "일치" if (fund >= cost or is_match(cost, fund)) else "불일치"

    return FinanceCheck(label=label, original=original, formula=formula, result=result)


# 예상 월 매출 = 객단가 × 하루 고객 수 × 월 영업일?
def check_sales(finance: FinanceRaw) -> FinanceCheck:
    label = "예상 매출"

    price = finance.unit_price
    customers = finance.daily_customers
    days = finance.operating_days
    original = finance.monthly_sales

    if price is None or customers is None or days is None or original is None:
        original_text = to_manwon(original) if original is not None else None

        return FinanceCheck(label=label, original=original_text, formula=None, result="근거 누락")

    calculated = price * customers * days
    formula = f"{price:,}원 × {customers}명 × {days}일 = {to_manwon(calculated)}"

    if is_match(original, calculated):
        result = "일치"
    else:
        result = "불일치"

    return FinanceCheck(label=label, original=to_manwon(original), formula=formula, result=result)


# 월 운영 비용 세부 항목의 합 = 적힌 합계?
def check_monthly_cost(finance: FinanceRaw) -> FinanceCheck:
    label = "운영 비용"

    calculated = sum_items(finance.monthly_costs)
    original = finance.monthly_cost_total

    if calculated is None or original is None:
        original_text = to_manwon(original) if original is not None else None
        return FinanceCheck(label=label, original=original_text, formula=None, result="근거 누락")

    parts = [to_manwon(item.amount) for item in finance.monthly_costs if item.amount is not None]
    formula = f"{len(parts)}개 항목 합산: " + " + ".join(parts) + f" = {to_manwon(calculated)}"

    if is_match(original, calculated):
        result = "일치"
    else:
        result = "불일치"

    return FinanceCheck(label=label, original=to_manwon(original), formula=formula, result=result)


# 월 순이익 = 월 매출 - 월 운영 비용?
def check_profit(finance: FinanceRaw) -> FinanceCheck:
    label = "월 순이익"

    sales = finance.monthly_sales
    cost = finance.monthly_cost_total
    original = finance.monthly_profit

    if sales is None or cost is None or original is None:
        original_text = to_manwon(original) if original is not None else None
        return FinanceCheck(label=label, original=original_text, formula=None, result="근거 누락")

    calculated = sales - cost
    formula = to_manwon(sales) + " - " + to_manwon(cost) + " = " + to_manwon(calculated)

    if is_match(original, calculated):
        result = "일치"
    else:
        result = "불일치"

    return FinanceCheck(label=label, original=to_manwon(original), formula=formula, result=result)


# 투자금 회수 기간 = 창업 비용 ÷ 월 순이익? (순이익이 0 이하면 계산할 수 없어 근거 누락)
#  - 기재값 기준(적힌 창업 비용 합계 ÷ 적힌 월 순이익)과 검산값 기준(항목 합 ÷ 월 매출 − 월 운영 비용)을 둘 다 계산한다.
#    계산할 수 있는 기준이 모두 맞아야 "일치"다. 창업 비용 표를 다 읽지 못했으면(검산 불가) 검산값 기준은 쓰지 않는다.
def check_payback(finance: FinanceRaw) -> FinanceCheck:
    label = "투자금 회수 기간"

    original = finance.payback_months
    original_text = f"약 {to_months(original)}개월" if original is not None else None

    startup_ok = finance.startup_row_count is None or finance.startup_row_count == len(
        [item for item in finance.startup_costs if item.amount is not None])
    cost_sum = sum_items(finance.startup_costs) if startup_ok else None
    monthly_sum = sum_items(finance.monthly_costs)
    monthly_cost = monthly_sum if monthly_sum is not None else finance.monthly_cost_total
    profit_calc = (finance.monthly_sales - monthly_cost
                   if finance.monthly_sales is not None and monthly_cost is not None else None)

    bases = []   # (이름, 창업 비용, 월 순이익)
    if finance.startup_cost_total is not None and finance.monthly_profit is not None:
        bases.append(("기재값 기준", finance.startup_cost_total, finance.monthly_profit))
    if cost_sum is not None and profit_calc is not None:
        bases.append(("검산값 기준", cost_sum, profit_calc))
    if not bases and cost_sum is not None and finance.monthly_profit is not None:
        bases.append(("기재값 기준", cost_sum, finance.monthly_profit))   # 합계를 적지 않은 기획서: 항목 합 ÷ 적힌 순이익

    if original is None or not bases or any(profit <= 0 for _, _, profit in bases):
        return FinanceCheck(label=label, original=original_text, formula=None, result="근거 누락")

    lines, ok = [], True
    for name, cost, profit in bases:
        calculated = round(cost / profit, 1)
        lines.append(f"{name}: {to_manwon(cost)} ÷ {to_manwon(profit)} = 약 {to_months(calculated)}개월")
        if abs(original - calculated) > PAYBACK_TOLERANCE_MONTHS:
            ok = False
    unique = list(dict.fromkeys(line.split(": ", 1)[1] for line in lines))
    formula = unique[0] if len(unique) == 1 else " / ".join(lines)   # 두 기준 값이 같으면 한 줄만

    return FinanceCheck(label=label, original=original_text, formula=formula, result="일치" if ok else "불일치")


# 손익분기 매출 = 고정비 ÷ (1 - 재료비 비율)?
def check_break_even(finance: FinanceRaw) -> FinanceCheck:
    label = "손익분기점"

    # 1) 원문에 손익분기 매출이 없으면 근거 누락
    original = finance.break_even_sales
    if original is None:
        return FinanceCheck(label=label, original=None, formula=None, result="근거 누락")
    original_text = to_manwon(original)

    # 2) 고정비 = 월 운영 비용 항목 중 변동비(재료비 등)를 뺀 합
    fixed_items = [item.amount for item in finance.monthly_costs
                   if item.amount is not None and not re.search(VARIABLE_COST_PATTERN, item.name)]
    ratio = finance.material_ratio
    # 3) 고정비 항목이나 재료비 비율이 없으면 검산할 수 없음
    if not fixed_items or ratio is None or not 0 < ratio < 100:
        return FinanceCheck(label=label, original=original_text, formula=None, result="근거 누락")

    # 4) 손익분기 매출 = 고정비 ÷ (1 - 재료비 비율)
    fixed = sum(fixed_items)
    calculated = round(fixed / (1 - ratio / 100))
    formula = f"{to_manwon(fixed)} ÷ (1 - {ratio:g}%) = 약 {to_manwon(round(calculated, -4))}"

    if abs(original - calculated) <= calculated * BREAK_EVEN_TOLERANCE_RATE:
        result = "일치"
    else:
        result = "불일치"

    return FinanceCheck(label=label, original=original_text, formula=formula, result=result)


# 재무 검산 7개를 정해진 순서로 만든다 (화면·PDF에 이 순서로 나옴)
def build_finance_checks(finance: FinanceRaw) -> list[FinanceCheck]:
    checks = []

    checks.append(check_startup_total(finance))
    checks.append(check_funding(finance))
    checks.append(check_sales(finance))
    checks.append(check_monthly_cost(finance))
    checks.append(check_profit(finance))
    checks.append(check_payback(finance))
    checks.append(check_break_even(finance))

    return checks


# 항목 점수(5점 만점) → 등급
def score_to_grade(score: int) -> str:
    if score >= 4:
        return "우수"
    elif score == 3:
        return "보통"
    elif score == 2:
        return "미흡"
    else:
        return "매우 미흡"


# 항목별 점수 → 항목별 등급 목록
def build_grades(items: list[ItemReview]) -> list[ItemGrade]:
    grades = []

    for item in items:
        grade = score_to_grade(item.score)
        grades.append(ItemGrade(item_key=item.item_key, grade=grade))

    return grades


# 항목별 점수(5점 만점)에 배점을 곱해 100점 만점 종합 점수로 환산
def calc_total_score(items: list[ItemReview]) -> int:
    total = 0

    for item in items:
        weight = ITEM_WEIGHTS[item.item_key]
        total += (weight * item.score / 5)

    return round(total)


# 종합 점수 → 종합 등급 (80 이상 우수 / 60~79 보통 / 40~59 미흡 / 40 미만 매우 미흡)
def total_to_grade(total_score: int) -> str:
    if total_score >= 80:
        return "우수"
    elif total_score >= 60:
        return "보통"
    elif total_score >= 40:
        return "미흡"
    else:
        return "매우 미흡"


# 재무 불일치가 있으면 수익성 항목은 최대 3점(보통)까지만 준다
PROFIT_ITEM_KEY = "business_model_profit"
PROFIT_MAX_SCORE_WHEN_MISMATCH = 3


def cap_profit_score(items: list[ItemReview], checks: list[FinanceCheck]) -> None:
    if not any(check.result == "불일치" for check in checks):
        return
    for item in items:
        if item.item_key == PROFIT_ITEM_KEY and item.score > PROFIT_MAX_SCORE_WHEN_MISMATCH:
            item.score = PROFIT_MAX_SCORE_WHEN_MISMATCH


# 검산 항목(label)별 개선 방법 문구
FINANCE_ACTIONS = {
    "창업 비용 합계": "세부 항목의 합과 적힌 합계가 다릅니다. 빠진 비용 항목이 있으면 표에 추가하고, 없으면 합계를 고쳐 적으세요.",
    "자금 조달": "조달 자금과 창업 비용이 맞지 않습니다. 부족한 금액의 조달 방법을 추가하거나 창업 비용 계획을 조정하세요.",
    "예상 매출": "객단가 × 하루 고객 수 × 월 영업일로 계산한 값과 다릅니다. 세 값을 다시 확인해 매출을 고치거나, 다른 산출 방식이면 그 근거를 적으세요.",
    "운영 비용": "세부 항목의 합과 적힌 월 운영 비용 합계가 다릅니다. 빠진 비용 항목이 있으면 추가하고, 없으면 합계를 고쳐 적으세요.",
    "월 순이익": "월 매출에서 월 운영 비용을 뺀 값과 다릅니다. 매출과 비용 수치를 다시 확인해 순이익을 고쳐 적으세요.",
    "투자금 회수 기간": "창업 비용을 월 순이익으로 나눈 값과 다릅니다. 두 수치를 기준으로 회수 기간을 다시 계산해 적으세요.",
    "손익분기점": "고정비를 (1 - 재료비 비율)로 나눈 값과 다릅니다. 재료비처럼 매출에 따라 변하는 비용을 고정비에 함께 넣지 않았는지 확인하고 다시 계산해 적으세요.",
}
DEFAULT_FINANCE_ACTION = "원문 수치를 다시 계산해 고쳐 적으세요."


# 검산 결과 → 개선 제안 (불일치는 높음, 손익분기점 근거 누락은 보통)
def build_finance_suggestions(checks: list[FinanceCheck]) -> list[Suggestion]:
    suggestions = []

    for check in checks:
        # 원문 수치가 계산과 다르면 신뢰도에 직접 영향 → 높음
        if check.result == "불일치":
            suggestions.append(Suggestion(
                priority="높음",
                problem=f"{check.label} 수치 오류 (원문: {check.original})",
                action=f"검산 결과({check.formula})와 맞지 않습니다. {FINANCE_ACTIONS.get(check.label, DEFAULT_FINANCE_ACTION)}",
            ))
        # 손익분기점 근거 누락 → 보통 (원문에 없으면 미제시, 있으면 산출 근거 부족)
        elif check.label == "손익분기점" and check.result == "근거 누락":
            if check.original is None:
                suggestions.append(Suggestion(
                    priority="보통",
                    problem="손익분기점 미제시",
                    action="고정비와 재료비 비율로 손익분기 월 매출과 하루에 필요한 고객 수를 계산해 넣으세요.",
                ))
            else:
                suggestions.append(Suggestion(
                    priority="보통",
                    problem=f"손익분기점 산출 근거 부족 (원문: {check.original})",
                    action="월 운영 비용 항목과 재료비 비율(매출 대비 %)을 함께 적어 손익분기 매출을 어떻게 계산했는지 보여 주세요.",
                ))

    return suggestions
