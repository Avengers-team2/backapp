import re

from app.schema.report_ai_schema import CostItem, FinanceRaw

# 문단 분류 모델 모드에서 Gemini 대신 기획서 문단에서 재무 수치를 규칙으로 뽑는다.
# 뽑은 값은 Gemini 모드와 같은 FinanceRaw에 담아 기존 재무 검산(build_finance_checks)을 그대로 쓴다.
# 못 뽑은 칸은 None으로 남고, 검산 결과는 "근거 누락"이 된다.


# ─────────────────────────────────────────
# 금액·숫자 읽기
# ─────────────────────────────────────────
# "2억 5,000만 원", "4,250 만 원", "5 천만 원", "32,000 원" (PDF는 숫자와 단위 사이에 공백이 낄 수 있음)
NUM = r"\d{1,3}(?:,\s?\d{3})+|\d+(?:\.\d+)?"
AMOUNT_PATTERN = re.compile(
    rf"(?:(?P<eok>{NUM})\s*억\s*)?(?:(?P<num>{NUM})\s*(?P<unit>천만|백만|만|천)?\s*)?원"
)
UNIT_VALUES = {None: 1, "천": 1_000, "만": 10_000, "백만": 1_000_000, "천만": 10_000_000}


def _to_number(text: str) -> float:
    return float(text.replace(",", "").replace(" ", ""))


def _amount_spans(text: str) -> list[tuple[int, int, int]]:
    """문단 안의 금액을 (원 단위 금액, 시작 위치, 끝 위치) 목록으로 돌려준다."""
    spans = []
    for m in AMOUNT_PATTERN.finditer(text):
        if not m.group("eok") and not m.group("num"):
            continue
        won = 0.0
        if m.group("eok"):
            won += _to_number(m.group("eok")) * 100_000_000
        if m.group("num"):
            won += _to_number(m.group("num")) * UNIT_VALUES[m.group("unit")]
        spans.append((int(won), m.start(), m.end()))
    return spans


def find_amounts(text: str) -> list[tuple[int, int]]:
    """문단 안의 금액을 (원 단위 금액, 금액이 시작하는 위치) 목록으로 돌려준다."""
    return [(won, start) for won, start, _ in _amount_spans(text)]


def amount_after(text: str, keyword_pattern: str) -> int | None:
    """키워드가 나온 뒤에 처음 나오는 금액."""
    k = re.search(keyword_pattern, text)
    if not k:
        return None
    for won, start in find_amounts(text):
        if start >= k.end():
            return won
    return None


# ─────────────────────────────────────────
# 규칙: 목차 제목 → 재무 구역
# ─────────────────────────────────────────
SECTION_RULES = [
    ("startup", r"창업\s*비용|창업\s*자금\s*소요|초기\s*투자|투자\s*비용|소요\s*자금"),
    ("funding", r"자금\s*조달|조달\s*계획"),
    ("monthly", r"운영\s*비용|운영비|고정비|월\s*비용|지출\s*계획"),
]

# 목차가 없는 기획서용: 항목 이름 키워드 → 재무 구역 ("보증금 ○○원"처럼 항목 이름과 금액이 같이 있는 문단)
ITEM_RULES = [
    ("startup", r"보증금|권리금|인테리어|시설비|설비|장비|집기|초기\s*(?:재고|자재|재료|물품)|간판|가맹비"),
    ("funding", r"자기\s*자본|자기\s*자금|자부담|대출|차입|정책\s*자금|지원금|투자\s*유치"),
    ("monthly", r"임대료|월세|인건비|급여|재료비|원재료|자재비|공과금|관리비|통신비|소모품"),
]

TOTAL_PATTERN = r"^\W*(합계|총계|총액|계)\b|합\s*계"

# "월 비용 3,400만원", "월 운영 비용 합계 700만 원" 처럼 월 비용 합계를 적은 줄
MONTHLY_TOTAL_PATTERN = r"^\W*월\s*(?:총\s*)?(?:운영\s*|고정\s*)?(?:비용|지출)"

# "(재료비 1,500 / 인건비 1,200 / 임대료 400 기타 300)" 처럼 단위(원)를 뺀 월 비용 항목
BARE_MONTHLY_ITEM = re.compile(
    r"(재료비|원재료비?|식재료비?|인건비|급여|임대료|월세|관리비|공과금|통신비|소모품비?|마케팅비|광고비|기타)"
    r"\s*[:：]?\s*(\d{1,3}(?:,\d{3})+|\d+)(?!\s*[%만천억원\d,.])"
)

# 시간대별 객단가·고객 수 ("점심 객단가 15,000원, 저녁 객단가 35,000원" + "점심 40명 저녁 30명")
TIME_LABEL = r"(점심|저녁|아침|오전|오후|평일|주중|주말)"

# 월 비용 중 재료비 (재료비 비율 계산용)
MATERIAL_ITEM_PATTERN = r"재료|원가|매입"


def _section_kind(section: str) -> str | None:
    for kind, pattern in SECTION_RULES:
        if re.search(pattern, section):
            return kind
    return None


def _item_kind(text: str) -> str | None:
    for kind, pattern in ITEM_RULES:
        if re.search(pattern, text):
            return kind
    return None


# OCR이 "5-2. 자금 조달" 같은 소제목을 놓쳐도 되도록, 항목 줄은 그 줄의 단어를 먼저 보고 칸을 정한다.
# 매출·순이익·회수 기간·손익분기점 줄은 아래 문장 패턴이 따로 읽으므로 항목으로 넣지 않는다.
SUMMARY_LINE_PATTERN = r"매출|이익|순\s*수익|손[익의]\s*분기|회수|객단가"


def _row_kind(section: str, text: str, has_finance_section: bool) -> str | None:
    if not has_finance_section:
        return _item_kind(text)
    kind = _item_kind(text)
    # "대출 이자"·"대출 상환"은 월 비용이므로 자금 조달로 옮기지 않는다
    if kind == "funding" and re.search(r"이자|상환", text):
        kind = None
    if kind:
        return kind
    if re.search(SUMMARY_LINE_PATTERN, text):
        return None
    return _section_kind(section)


def _item_name(text: str, amount_start: int) -> str:
    """금액 앞 글자를 항목 이름으로 쓴다. 앞의 목록 기호·뒤의 조사·기호는 뗀다."""
    name = text[:amount_start]
    name = re.sub(r"^[\s◾•·▪■□○●◦※\-\*\d.)+/,&]+", "", name)
    name = re.sub(r"[\s:：=\-]+$", "", name)
    name = re.sub(r"(은|는|이|가|으로|로|약)$", "", name).strip()
    return name or "항목"


def _in_parens(text: str, pos: int) -> bool:
    return text.count("(", 0, pos) > text.count(")", 0, pos)


def _row_items(text: str) -> list[tuple[str, int]]:
    """항목 행의 (항목 이름, 금액) 목록. 한 줄에 "보증금 5,000만원 권리금 3,000만원"처럼 여러 개가 있으면 모두.
    두 번째 금액부터는 괄호 안 금액·"평당/1인당" 같은 단가는 항목으로 보지 않는다."""
    items = []
    prev_end = 0
    for i, (won, start, end) in enumerate(_amount_spans(text)):
        if i > 0 and (_in_parens(text, start) or re.search(r"당\s*$", text[:start])):
            continue
        items.append((_item_name(text[prev_end:], start - prev_end), won))
        prev_end = end
    return items


def _bare_monthly_items(text: str, unit: int) -> list[dict]:
    """단위가 빠진 월 비용 항목 → 앞 줄 단위(만 원 등)를 붙여 원 단위로."""
    return [{"name": m.group(1), "amount": int(_to_number(m.group(2)) * unit)}
            for m in BARE_MONTHLY_ITEM.finditer(text)]


def _split_daily_sales(paragraphs: list[tuple[str, str]]) -> tuple[int, int] | None:
    """시간대별 객단가와 고객 수가 짝이 맞으면 (평균 객단가, 하루 고객 수 합)."""
    prices, counts = {}, {}
    for _, text in paragraphs:
        for m in re.finditer(TIME_LABEL + r"\s*객단가", text):
            amount = amount_after(text[m.start():], r"객단가")
            if amount:
                prices.setdefault(m.group(1), amount)
        for m in re.finditer(TIME_LABEL + r"\s*(?:고객\s*|손님\s*)?(\d+)\s*(?:명|팀)", text):
            counts.setdefault(m.group(1), int(m.group(2)))
    if len(counts) < 2 or any(label not in prices for label in counts):
        return None
    daily = sum(prices[label] * counts[label] for label in counts)
    customers = sum(counts.values())
    return round(daily / customers), customers


# ─────────────────────────────────────────
# 문장 패턴: 매출·순이익·객단가 등
# ─────────────────────────────────────────
def _find_count(text: str, pattern: str) -> int | None:
    m = re.search(pattern, text)
    return int(_to_number(m.group(1))) if m else None


def extract_finance_values(paragraphs: list[tuple[str, str]]) -> dict:
    """[(section, 문단), ...] → FinanceRaw 필드 이름별 값 (dict)."""
    values = {
        "startup_costs": [], "startup_cost_total": None, "funding": [],
        "unit_price": None, "daily_customers": None, "operating_days": None,
        "monthly_sales": None, "material_ratio": None,
        "monthly_costs": [], "monthly_cost_total": None,
        "monthly_profit": None, "payback_months": None, "break_even_sales": None,
    }

    # 재무 목차가 하나라도 있으면 목차 기준, 없으면 항목 이름 키워드 기준
    # (목차가 있는데 키워드까지 쓰면 "마케팅 예산 80만 원"처럼 다른 목차의 금액이 두 번 더해짐)
    has_finance_section = any(_section_kind(section) for section, _ in paragraphs)
    prev_unit = None   # 바로 앞 문단 금액의 단위 (단위 없는 월 비용 항목에 붙임)

    for section, text in paragraphs:
        unit = prev_unit
        prev_unit = 10_000 if re.search(r"\d\s*만\s*원", text) else (1 if re.search(r"\d\s*원", text) else None)
        # 1) 문장 패턴 (목차와 관계없이)
        if values["unit_price"] is None:
            values["unit_price"] = amount_after(text, r"객단가")
        if values["daily_customers"] is None:
            values["daily_customers"] = _find_count(text, r"하루[^×x*=,.]*?(\d+)\s*(?:명|마리|건|팀|잔|개|인)")
        if values["operating_days"] is None:
            values["operating_days"] = _find_count(text, r"월\s*(\d+)\s*일")
        if values["material_ratio"] is None:
            m = re.search(r"매출(?:액)?의\s*(?:약\s*)?(\d+(?:\.\d+)?)\s*%", text)
            values["material_ratio"] = float(m.group(1)) if m else None
        if values["payback_months"] is None:
            m = re.search(r"회수[^.]*?(\d+(?:\.\d+)?)\s*개월", text)
            values["payback_months"] = float(m.group(1)) if m else None
        # "손의"는 OCR이 "손익"을 잘못 읽은 경우
        if values["break_even_sales"] is None:
            values["break_even_sales"] = amount_after(text, r"손[익의]\s*분기")
        if values["monthly_sales"] is None and not re.search(r"손[익의]\s*분기", text):
            values["monthly_sales"] = amount_after(text, r"(?:월\s*(?:예상\s*)?|예상\s*월?\s*)매출")
        if values["monthly_profit"] is None:
            values["monthly_profit"] = amount_after(text, r"순\s*이익|순\s*수익")
        if values["monthly_profit"] is None and re.search(r"남을|남는|남길|남겨", text):
            values["monthly_profit"] = amount_after(text, r"매달|매월|한\s*달|월")
        if values["monthly_profit"] is None:
            values["monthly_profit"] = amount_after(text, r"(?:월\s*(?:예상\s*)?|예상\s*(?:월\s*)?)이익")
        # "월 비용 3,400만원" → 월 비용 합계 (항목으로 또 더하지 않게 이 문단은 여기서 끝)
        if re.search(MONTHLY_TOTAL_PATTERN, text) and find_amounts(text):
            if values["monthly_cost_total"] is None:
                values["monthly_cost_total"] = find_amounts(text)[0][0]
            continue

        # 2) 항목·합계 (창업 비용 / 자금 조달 / 월 운영 비용)
        amounts = find_amounts(text)
        # "~다."로 끝나는 설명 문장은 표 행(항목 이름 + 금액)이 아니므로 항목으로 넣지 않는다
        is_sentence = text.rstrip().endswith(("다.", "다", "요.", "요"))
        if is_sentence:
            kind = None
        else:
            kind = _row_kind(section, text, has_finance_section)
        if not amounts:
            # 단위가 빠진 월 비용 항목 줄 → 바로 앞 문단의 단위를 붙인다
            if kind == "monthly" and unit:
                values["monthly_costs"].extend(_bare_monthly_items(text, unit))
            continue
        if kind is None:
            # 목차 없는 기획서의 "창업 비용은 약 5천만 원" 같은 합계 문장
            if not has_finance_section and values["startup_cost_total"] is None and re.search(r"창업\s*비용|창업\s*자금", text):
                values["startup_cost_total"] = amounts[0][0]
            continue

        won, start = amounts[0]
        is_total = bool(re.search(TOTAL_PATTERN, text))
        rows = [{"name": name, "amount": amount} for name, amount in _row_items(text)]
        if kind == "startup":
            if is_total:
                values["startup_cost_total"] = won
            else:
                values["startup_costs"].extend(rows)
        elif kind == "funding":
            if not is_total:
                values["funding"].extend(rows)
        elif kind == "monthly":
            if is_total:
                values["monthly_cost_total"] = won
            else:
                values["monthly_costs"].extend(rows)

    # 3) 시간대별로 나뉜 객단가·고객 수 → 평균 객단가 × 하루 고객 수
    if values["daily_customers"] is None:
        split = _split_daily_sales(paragraphs)
        if split:
            values["unit_price"], values["daily_customers"] = split

    # 4) 재료비 비율이 원문에 없으면 월 비용의 재료비 ÷ 월 매출로 계산
    if values["material_ratio"] is None and values["monthly_sales"]:
        material = sum(item["amount"] for item in values["monthly_costs"]
                       if item["amount"] and re.search(MATERIAL_ITEM_PATTERN, item["name"]))
        if material:
            values["material_ratio"] = round(material / values["monthly_sales"] * 100, 1)

    return values


def extract_finance(paragraphs: list[tuple[str, str]]) -> FinanceRaw:
    values = extract_finance_values(paragraphs)
    for key in ("startup_costs", "funding", "monthly_costs"):
        values[key] = [CostItem(**item) for item in values[key]]
    return FinanceRaw(**values)
