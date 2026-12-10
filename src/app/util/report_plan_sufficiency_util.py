import re

from app.schema.report_job_schema import PlanInsufficientDTO, PlanItemStatusDTO
from app.util.report_paragraph_util import split_finance_paragraphs
from app.util.report_plan_section_util import (
    chapter_titles, is_chapter_form, item_for_title, next_chapter_state, parse_numbered_heading,
)

# 상권 연결 없이 시작할 때 기획서가 검토할 만큼 갖췄는지 보는 검사 (글자 규칙만 쓴다. Gemini·모델은 부르지 않는다)
#  - 6개 항목: 장 제목이 항목 매핑(data/report_ai/section_item_map.json)에 맞는 장이 있고, 본문이 MIN_BODY_CHARS 글자 이상이며 숫자가 하나라도 있어야 '충분'
#  - 재무 검산: 규칙 추출(report_finance_extract_util)로 월 매출(객단가·하루 고객·영업일 또는 월 매출 문장)과 월 비용(항목 또는 합계)을 읽을 수 있어야 '충분'
MIN_BODY_CHARS = 100   # 공백 뺀 글자 수. 정상 기획서의 장은 수백 자 이상이라 한두 줄짜리 장만 걸러낸다

ITEM_LABELS = [
    ("item_differentiation", "사업 아이템 및 차별성"),
    ("market_customer", "시장성 및 고객 분석"),
    ("business_model_profit", "사업 모델 및 수익성"),
    ("marketing", "마케팅 전략"),
    ("operation_plan", "운영 및 실행 계획"),
    ("risk_management", "위험 관리"),
]
FINANCE_KEY, FINANCE_LABEL = "finance_check", "재무 검산"
FINANCE_NOTE = "객단가·하루 고객·영업일 또는 비용 항목이 없어 재무 검산을 할 수 없어요"


def item_bodies(text: str) -> dict[str, str]:
    """평가 항목 key → 그 항목에 배정된 장(하위 장 포함)의 본문. 장 구조를 따라 읽는다."""
    bodies: dict[str, list[str]] = {}
    current: str | None = None
    last_top = -1
    chapters = chapter_titles(text)
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        parsed = parse_numbered_heading(raw)
        state = next_chapter_state(parsed, last_top)
        if state is not None:
            last_top = state
            if "-" not in parsed[0]:
                current = item_for_title(chapters.get(parsed[0], parsed[1]))
            continue
        line = raw.strip()
        if current and line:
            bodies.setdefault(current, []).append(line)
    return {k: "\n".join(v) for k, v in bodies.items()}


def _body_enough(body: str | None) -> bool:
    return bool(body) and len(re.sub(r"\s", "", body)) >= MIN_BODY_CHARS and bool(re.search(r"\d", body))


def finance_enough(text: str) -> bool:
    from app.util.report_finance_extract_util import extract_finance

    paragraphs = split_finance_paragraphs(text)
    f = extract_finance([(section, para) for _, section, para in paragraphs])
    sales_ok = f.monthly_sales is not None or all(v is not None for v in (f.unit_price, f.daily_customers, f.operating_days))
    cost_ok = f.monthly_cost_total is not None or bool(f.monthly_costs)
    return sales_ok and cost_ok


def check_plan_sufficiency(text: str) -> PlanInsufficientDTO | None:
    """부족한 게 있으면 409 data, 모두 충분하거나 장 양식이 아니라 판단할 수 없으면 None."""
    if not is_chapter_form(text):
        return None   # 장 제목이 없는 자유 형식은 항목별로 나눌 수 없어 검사하지 않는다 (다음 단계 검토로 보낸다)
    bodies = item_bodies(text)
    items = [PlanItemStatusDTO(key=k, label=label, enough=_body_enough(bodies.get(k))) for k, label in ITEM_LABELS]
    fin_ok = finance_enough(text)
    items.append(PlanItemStatusDTO(key=FINANCE_KEY, label=FINANCE_LABEL, enough=fin_ok))
    if all(i.enough for i in items):
        return None
    return PlanInsufficientDTO(kind="plan_insufficient", items=items, finance_note=None if fin_ok else FINANCE_NOTE)
