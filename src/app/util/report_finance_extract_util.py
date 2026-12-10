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


def result_amount(text: str, keyword_pattern: str) -> int | None:
    """키워드 뒤의 금액. 키워드 뒤에 산식이 이어지면("월 예상 매출 = 객단가 12,000원 × 100명 × 26일 = 3,120만 원",
    "월 예상 순이익 = 3,120만 원 - 2,260만 원 = 860만 원") 첫 금액이 아니라 마지막 '=' 뒤의 결과를 읽는다.
    (PDF 는 빼기 기호가 \x00 으로 읽히기도 한다)"""
    k = re.search(keyword_pattern, text)
    if not k:
        return None
    rest = text[k.end():]
    eq = rest.rfind("=")
    if eq >= 0 and re.search(r"[×÷+\-−*\x00]", rest[:eq]):
        after = find_amounts(rest[eq + 1:])
        if after:
            return after[0][0]
    return amount_after(text, keyword_pattern)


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
    ("monthly", r"임대료|월세|인건비|급여|재료비|원재료|자재비|공과금|관리비|통신비|소모품|수수료"),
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


# "창업 비용 항목 금액", "자금 조달 금액" 처럼 번호 없이 표 바로 위에 적은 짧은 표 제목은 20자 미만이라 문단에서 버려진다.
# 그러면 그 표의 행이 어느 구역(창업 비용/자금 조달/월 운영 비용)인지 알 수 없어서, 제목 줄 앞에 표시를 붙여 구역 제목으로 쓴다.
SUBTABLE_PREFIX = "0-0. "
SUBTABLE_MAX_LEN = 25


def mark_finance_subtables(text: str) -> str:
    out = []
    for line in text.split("\n"):
        bare = line.strip()
        # 표 제목은 "…금액 / …항목 / …내역 / …표" 로 끝나는 짧은 한 줄이다. 괄호가 있거나 "원 (창업 비용에 포함)"처럼 줄바꿈으로 잘린 문장 조각은 제목이 아니다.
        if (bare and len(bare) <= SUBTABLE_MAX_LEN and not re.search(r"[\d()（）]", bare) and re.search(r"(?:금액|항목|내역|표)$", bare)
                and re.match(r"[가-힣]", bare) and _section_kind(bare)):
            out.append(SUBTABLE_PREFIX + bare)
        else:
            out.append(line)
    return "\n".join(out)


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


def _is_result_row(text: str) -> bool:
    """첫 금액 앞의 이름이 매출·이익·손익분기·회수·객단가면 결과 행이다 ("월 예상 순이익 841만 원 3,000만 원 − 운영 비용 2,159만 원").
    이런 행에 재료비·인건비 같은 말이 같이 있어도 그 안의 금액은 비용 항목이 아니다."""
    spans = _amount_spans(text)
    if not spans:
        return False
    label = re.sub(r"[(（][^)）]*[)）]", "", text[:spans[0][1]])   # "재료비 (매출의 35%) 1,006만 원"의 괄호 속 말은 보지 않는다
    # 이름이 결과 말로 시작하면 결과 행. 이름 중간에만 있고 비용 말("매출 대비 재료비")이 같이 있으면 비용 항목으로 본다
    head = re.sub(r"^[\W\d]*(?:월\s*)?(?:총\s*)?(?:예상\s*)?", "", label)
    if re.match(SUMMARY_LINE_PATTERN, head):
        return True
    return re.search(SUMMARY_LINE_PATTERN, label) is not None and re.search(COST_WORD, label) is None


def _is_fixed_variable_row(text: str) -> bool:
    """운영 비용 표의 "구분" 칸이 이름 바로 뒤에 붙은 행: "임대료 고정 280만 원", "재료비 변동 900만 원", "마케팅 고정 50만 원".
    이름에 재료비·임대료 같은 말이 없어도("포장재", "마케팅", "대출 원리금 상환") 월 운영 비용 항목이다."""
    spans = _amount_spans(text)
    if not spans:
        return False
    return re.search(r"(?:^|\s)(?:고정|변동)\s*$", text[:spans[0][1]]) is not None


def _row_kind(section: str, text: str, has_finance_section: bool) -> str | None:
    if _is_result_row(text):
        return None
    if _is_fixed_variable_row(text) and not re.search(TOTAL_PATTERN, text):
        return "monthly"
    if section.startswith(SUBTABLE_PREFIX) and _section_kind(section):
        return _section_kind(section)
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


# 월 영업일 수: "× 25일", "영업일 25일", "월 25일 영업" 순으로 믿는다.
# 예전에는 "월 N일"만 찾아서 "창업 예정일 2027년 3월 2일"의 "월 2일"을 영업일로 잘못 읽었다 (25일이 2일로 검산되던 원인).
STRONG_DAYS_PATTERNS = (
    r"[×xX*]\s*(\d{1,2})\s*일",                                                   # 산식의 마지막 곱: × 25일
    r"영업일(?:\s*수)?\s*[은는:：]?\s*(?:월\s*|한\s*달\s*)?(?:약\s*)?(\d{1,2})\s*일",   # 영업일 25일
    r"(?:한\s*달|매월|월)\s*(?:약\s*)?(\d{1,2})\s*일\s*(?:을\s*)?(?:영업|운영|근무|오픈|가동)",   # 월 25일 영업
)
WEAK_DAYS_PATTERN = r"(?:한\s*달|매월|월)\s*(?:약\s*)?(\d{1,2})\s*일"   # 월 25일 (날짜와 구분해서 쓴다)


def _valid_days(n: int | None) -> int | None:
    return n if n is not None and 1 <= n <= 31 else None


def find_operating_days(text: str, strong_only: bool = False) -> int | None:
    """월 영업일 수. "3월 2일" 같은 날짜는 영업일로 보지 않는다. 없으면 None."""
    for pattern in STRONG_DAYS_PATTERNS:
        days = _valid_days(_find_count(text, pattern))
        if days:
            return days
    if strong_only:
        return None
    for m in re.finditer(WEAK_DAYS_PATTERN, text):
        if m.group(0).startswith("월") and re.search(r"\d\s*$", text[:m.start()]):
            continue   # 바로 앞이 숫자면 "3월 2일"의 "월"(달 이름)
        return _valid_days(int(m.group(1)))
    return None


def extract_finance_values(paragraphs: list[tuple[str, str]]) -> dict:
    """[(section, 문단), ...] → FinanceRaw 필드 이름별 값 (dict)."""
    values = {
        "startup_costs": [], "startup_cost_total": None, "startup_row_count": None, "funding": [],
        "unit_price": None, "daily_customers": None, "operating_days": None,
        "monthly_sales": None, "material_ratio": None,
        "monthly_costs": [], "monthly_cost_total": None,
        "monthly_profit": None, "payback_months": None, "break_even_sales": None,
        "break_even_quantity": None, "break_even_unit": None, "fixed_cost_total": None,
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
        # 손익분기 문장의 "하루 40잔"은 하루 고객 수가 아니라 손익분기 판매량이다 (아래에서 따로 읽는다)
        if values["daily_customers"] is None and not re.search(r"손[익의]\s*분기", text):
            values["daily_customers"] = _find_count(text, r"하루[^×x*=,.]*?(\d+)\s*(?:명|마리|건|팀|잔|개|인)")
        if values["break_even_quantity"] is None:
            m = re.search(r"손[익의]\s*분기[^.\n]*?(?:하루|일\s*평균|일)\s*(?:고객\s*|판매\s*|판매량\s*)?(?:약\s*)?(\d+)\s*(잔|명|건|개|팀|마리|인)", text)
            if m:
                values["break_even_quantity"], values["break_even_unit"] = int(m.group(1)), m.group(2)
        if values["fixed_cost_total"] is None and re.search(r"(?:월\s*)?고정비(?:\s*합계)?\s*[은는:：]?\s*(?:약\s*)?\d", text):
            values["fixed_cost_total"] = amount_after(text, r"(?:월\s*)?고정비(?:\s*합계)?")
        if values["operating_days"] is None:
            values["operating_days"] = find_operating_days(text)
        if values["material_ratio"] is None:
            m = (re.search(r"매출(?:액)?의\s*(?:약\s*)?(\d+(?:\.\d+)?)\s*%", text)
                 or re.search(r"(?:재료비|원가)\s*(?:비율|율)\s*[은는:：]?\s*(?:약\s*)?(\d+(?:\.\d+)?)\s*%", text))   # "재료비 비율 30%"도 읽는다
            values["material_ratio"] = float(m.group(1)) if m else None
        if values["payback_months"] is None:
            m = re.search(r"회수[^.]*?(\d+(?:\.\d+)?)\s*개월", text)
            values["payback_months"] = float(m.group(1)) if m else None
        # "손의"는 OCR이 "손익"을 잘못 읽은 경우
        if values["break_even_sales"] is None:
            values["break_even_sales"] = result_amount(text, r"손[익의]\s*분기")
        if values["monthly_sales"] is None and not re.search(r"손[익의]\s*분기", text):
            values["monthly_sales"] = result_amount(text, r"(?:월\s*(?:예상\s*)?|예상\s*월?\s*)매출")
        if values["monthly_profit"] is None:
            values["monthly_profit"] = result_amount(text, r"순\s*이익|순\s*수익")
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
        # 창업 비용 표 행 수 (검산 때 읽은 항목 수와 맞는지 보려고 센다). 창업 비용 목차 아래의 금액 행만, 합계·결과 행은 제외
        if (not is_sentence and _section_kind(section) == "startup" and not _is_result_row(text)
                and not re.search(TOTAL_PATTERN, text)):
            values["startup_row_count"] = (values["startup_row_count"] or 0) + max(1, len(_row_items(text)))
        if kind is None:
            # 목차 없는 기획서의 "창업 비용은 약 5천만 원" 같은 합계 문장
            if not has_finance_section and values["startup_cost_total"] is None and re.search(r"창업\s*비용|창업\s*자금", text):
                values["startup_cost_total"] = amounts[0][0]
            continue

        won, start = amounts[0]
        is_total = bool(re.search(TOTAL_PATTERN, text))
        rows = [{"name": name, "amount": amount} for name, amount in _row_items(text)]
        # 한 줄에 월 비용과 창업 비용이 같이 있으면("임대료 고정 280만 원 보증금 2,500만 원") 항목 이름으로 칸을 따로 정한다.
        # 줄 단위로만 정하면 월세가 창업 비용으로 들어가 손익분기점의 고정비에서 빠진다.
        if len(rows) >= 2 and not is_total:
            if _is_fixed_variable_row(text):
                # "대출 원리금 상환 고정 54만 원 3,000만 원, 연 3%…", "배달 수수료 고정 135만 원 배달 매출 750만 원 × 18%":
                # 첫 금액만 이 줄의 월 비용이고, 뒤의 금액은 설명이다 (보증금처럼 이름이 분명한 창업·조달 항목만 따로 읽는다)
                per_item = ["monthly"] + [k if k in ("startup", "funding") else None for k in (_item_kind(r["name"]) for r in rows[1:])]
            else:
                per_item = [_item_kind(r["name"]) or kind for r in rows]
            if len(set(per_item)) > 1 or None in per_item:
                for target in ("startup", "funding", "monthly"):
                    picked = [r for r, k in zip(rows, per_item) if k == target]
                    if picked:
                        values[{"startup": "startup_costs", "funding": "funding", "monthly": "monthly_costs"}[target]].extend(picked)
                continue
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
    return sanitize_finance(FinanceRaw(**values), "\n".join(para for _, para in paragraphs))


# ─────────────────────────────────────────
# 항목 목록 정리 (규칙 추출·Gemini 추출 공통)
# 비용 항목에 "합계·결과 행"(월 매출, 월 운영 비용 합계, 월 순이익, 손익분기, 회수 기간 …)이 섞이면
# 검산 합계가 부풀려진다. 항목 이름을 보고 세부 항목만 남기고, 뺀 행은 로그로 남긴다.
# ─────────────────────────────────────────
TOTAL_WORD = r"합\s*계|총\s*계|소\s*계|총\s*액|총\s*금액"
# 비용 항목처럼 보이는 이름 (이 말이 있으면 "매출 대비 재료비" 같은 이름은 합계 행으로 보지 않는다)
COST_WORD = r"재료|원가|인건|급여|임대|월세|임차|공과|관리비|통신|소모|마케팅|광고|보험|감가|대출|이자|수수료|포장재|포장비|세금|보증금|권리|인테리어|시설|설비|장비|집기|간판|가맹|자기\s*자[본금]|자부담|지원금|운영\s*자금|예비"
# 결과·합계 이름: 매출·이익·손익분기·회수 기간·객단가, "월 운영 비용"처럼 합계만 가리키는 말, 고정비·변동비 소계
RESULT_WORD = r"매출|이익|순\s*수익|손[익의]\s*분기|회수|객단가"
LABEL_ONLY = r"^\W*(?:월\s*)?(?:총\s*)?(?:운영\s*|고정\s*|변동\s*)?(?:비용|지출|비)\W*$|^\W*(?:월\s*)?(?:고정|변동)\s*비(?:용)?\W*$"
MIN_ITEM_WON = 10_000   # 1만 원 미만은 비용 항목이 아니라 메뉴 가격·단가가 섞인 것으로 본다


def _summary_reason(name: str) -> str | None:
    """항목 이름이 합계·결과 행이면 이유를, 세부 항목이면 None."""
    bare = re.sub(r"[(（][^)）]*[)）]", "", name or "").strip()   # "재료비 (매출의 35%)" → "재료비"
    if re.search(TOTAL_WORD, bare):
        return "합계 행"
    if re.search(COST_WORD, bare):
        return None
    if re.search(RESULT_WORD, bare):
        return "매출·이익·손익분기·회수 행"
    if re.search(LABEL_ONLY, bare):
        return "비용 합계·소계 행"
    return None


def _name_words(name: str) -> set[str]:
    bare = re.sub(r"[(（][^)）]*[)）]", " ", name or "")
    return set(re.findall(r"[가-힣A-Za-z]{3,}", bare))


def _clean_list(label: str, items: list[CostItem], excluded: list[str]) -> tuple[list[CostItem], list[CostItem]]:
    """(남긴 항목, 합계로 본 항목). 뺀 행은 excluded 에 이유와 함께 적는다."""
    kept, totals, seen = [], [], set()
    for item in items:
        won = item.amount
        reason = _summary_reason(item.name)
        if reason:
            excluded.append(f"{label} '{item.name}' {won:,}원 → {reason}" if won is not None else f"{label} '{item.name}' → {reason}")
            if reason in ("합계 행", "비용 합계·소계 행"):
                totals.append(item)
            continue
        if won is not None and won < MIN_ITEM_WON:
            excluded.append(f"{label} '{item.name}' {won:,}원 → 1만 원 미만(단가로 판단)")
            continue
        key = (re.sub(r"\s+", "", item.name), won)
        if key in seen:
            excluded.append(f"{label} '{item.name}' {won:,}원 → 같은 항목이 두 번 들어 있음")
            continue
        # 자금 조달은 같은 대출이 요약 줄과 상세 줄에 이름만 조금 다르게 두 번 적히기 쉽다
        # ("정책자금 3,000만 원" / "소상공인 정책자금 대출 (연 3%, 5년 상환) 3,000만 원"). 금액이 같고 이름에 같은 낱말이 있으면 한 번만 센다.
        if label in ("자금 조달", "창업 비용") and won is not None:
            words = _name_words(item.name)
            twin = next((k for k in kept if k.amount == won and words & _name_words(k.name)), None)
            if twin is not None:
                excluded.append(f"{label} '{item.name}' {won:,}원 → '{twin.name}'과 같은 항목으로 보고 한 번만 셈")
                continue
        seen.add(key)
        kept.append(item)
    return kept, totals


def _drop_total_like(label: str, items: list[CostItem], known_total: int | None, excluded: list[str]) -> tuple[list[CostItem], int | None]:
    """나머지 항목의 합(또는 이미 읽은 합계)과 같은 금액인 항목은 합계 행이 항목으로 들어온 것으로 보고 뺀다."""
    for item in list(items):
        others = [i for i in items if i is not item and i.amount is not None]
        if len(others) < 2 or item.amount is None:
            continue
        if item.amount == sum(i.amount for i in others) or (known_total is not None and item.amount == known_total):
            excluded.append(f"{label} '{item.name}' {item.amount:,}원 → 다른 항목의 합계와 같아 합계 행으로 판단")
            items = [i for i in items if i is not item]
            known_total = known_total if known_total is not None else item.amount
    return items, known_total


def sanitize_finance(finance: FinanceRaw, text: str | None = None) -> FinanceRaw:
    """추출된 재무 값에서 합계·결과 행을 비용 항목에서 빼고, 영업일 수를 원문으로 다시 확인한다. 뺀 내용은 로그로 남긴다."""
    excluded: list[str] = []
    data = finance.model_dump()

    startup, startup_totals = _clean_list("창업 비용", finance.startup_costs, excluded)
    funding, funding_totals = _clean_list("자금 조달", finance.funding, excluded)
    monthly, monthly_totals = _clean_list("월 운영 비용", finance.monthly_costs, excluded)

    startup_total = finance.startup_cost_total
    if startup_total is None and startup_totals:
        startup_total = startup_totals[0].amount
    monthly_total = finance.monthly_cost_total
    if monthly_total is None and monthly_totals:
        monthly_total = monthly_totals[0].amount

    startup, startup_total = _drop_total_like("창업 비용", startup, startup_total, excluded)
    # 자금 조달은 창업 비용 합계와 같은 금액의 줄("총 필요 자금")이 항목으로 들어오기 쉬워 그 합계도 함께 본다
    funding, _ = _drop_total_like("자금 조달", funding, startup_total, excluded)
    monthly, monthly_total = _drop_total_like("월 운영 비용", monthly, monthly_total, excluded)

    data.update(startup_costs=startup, funding=funding, monthly_costs=monthly,
                startup_cost_total=startup_total, monthly_cost_total=monthly_total)

    if text:
        strong = find_operating_days(re.sub(r"[ \t ]+", " ", text), strong_only=True)
        days = finance.operating_days
        if strong and days != strong:
            excluded.append(f"월 영업일 수 {days} → {strong}일로 바로잡음 (원문 산식·영업일 표기 기준)")
            data["operating_days"] = strong
        elif days is not None and _valid_days(days) is None:
            excluded.append(f"월 영업일 수 {days} → 31일을 넘거나 1일 미만이라 비움")
            data["operating_days"] = None

    for line in excluded:
        print(f"[재무 추출] 제외·보정: {line}")
    return FinanceRaw(**data)
