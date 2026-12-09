# 검토 점수·등급 기준 (상아·희수 합의, 2026-11-25)
# - 항목 점수: Gemini 평가 1~5단계 × 20 (20~100점)
# - 항목 등급: report_finance_util.score_to_grade (4·5 우수 / 3 보통 / 2 미흡 / 1 매우 미흡)
# - 종합 점수: report_finance_util.calc_total_score (가중치 20·20·20·15·15·10, 100점)
# - 종합 등급: 80↑ 우수 / 60~79 보통 / 40~59 미흡 / 40↓ 매우 미흡
# - 보완 필요: 등급 "미흡" 이하 (점수 60 미만)
# - 재무 검산 "불일치"가 1건이라도 있으면 "사업 모델 및 수익성"은 최대 3단계(보통)
# - 5단계(100점)는 검증을 통과해야 받는다 (2026-12, 점수 변별력): 수익성 = 재무 7행 일치 + 내용 점검 보완 0건, 위험 관리 = 위험 3개 이상 각각 대응 있음

from app.schema.report_ai_schema import ReportAiResult
from app.util.report_area_metrics_util import load_config
import re

from app.util.report_finance_fit_util import build_finance_fit
from app.util.report_finance_util import build_grades, calc_total_score, total_to_grade
from app.util.report_plan_section_util import find_sections, sections_text

FINANCE_CAP_ITEM = "business_model_profit"   # 재무 불일치 시 상한을 거는 항목
FINANCE_CAP_LEVEL = 3                          # 최대 3단계 (보통)
WEAK_SCORE = 60                                # 이 점수 미만이면 보완 필요 (미흡 이하)


# 1~5단계 → 100점 환산
def item_score(level: int) -> int:
    return level * 20


# 종합 점수 → 종합 등급
def total_grade(score: int | None) -> str | None:
    if score is None:
        return None
    if score >= 80:
        return "우수"
    if score >= 60:
        return "보통"
    if score >= 40:
        return "미흡"
    return "매우 미흡"


# 재무 검산 "불일치"가 있으면 수익성 항목을 최대 3단계로 낮추고, 등급·종합 점수를 다시 계산
def apply_finance_cap(result: ReportAiResult) -> ReportAiResult:
    has_mismatch = any(check.result == "불일치" for check in result.finance_checks)
    if not has_mismatch or not result.llm.items:
        return result

    changed = False
    for item in result.llm.items:
        if item.item_key == FINANCE_CAP_ITEM and item.score > FINANCE_CAP_LEVEL:
            item.score = FINANCE_CAP_LEVEL
            changed = True

    if changed:
        result.grades = build_grades(result.llm.items)
        result.total_score = calc_total_score(result.llm.items)

    return result



# ── 5단계(100점) 조건: 검증 통과 ──
# 문단에 숫자가 많다는 이유만으로 5단계가 되면 항목 대부분이 100점이라 변별력이 없다. 수익성·위험 관리는 내용 검증까지 통과해야 5단계를 준다.
PROFIT_ITEM = "business_model_profit"
RISK_ITEM = "risk_management"
FIVE = 5
CAPPED_TO = 4
RISK_MIN_ITEMS = 3     # 위험 관리 5단계: 위험 요인이 이 개수 이상이고 각각 대응이 적혀 있어야 한다
RISK_RESPONSE = re.compile(r"대응|대비|보완|줄이|늘려|늘리|확보|대책|전환|조정|예방|보험|점검|매뉴얼|도입|확대|분할|협의|위탁|보유|비교|조건|확인|운영|구독|할인|이내")
RISK_WORD = re.compile(r"위험|리스크|감소|하락|상승|고장|부족|미달|우려|변동|분쟁|사고")
RISK_HEADER = re.compile(r"^(?:위험|리스크)[^\n]*(?:대비책|대응)")


def risk_items(plan_text: str) -> tuple[int, int]:
    """(위험 요인 수, 그중 대응이 적힌 수). 위험 관리 섹션의 표 행·문장을 한 줄에 위험 하나로 본다.
    섹션 제목을 못 찾으면 기획서 전체에서 위험 낱말과 대응 낱말이 같이 있는 줄을 센다."""
    sections = find_sections(plan_text, r"위험|리스크")
    lines = [ln.strip() for ln in sections_text(sections).split("\n") if len(ln.strip()) >= 10 and not RISK_HEADER.match(ln.strip())]
    if not lines:
        lines = [ln.strip() for ln in (plan_text or "").split("\n") if RISK_WORD.search(ln) and RISK_RESPONSE.search(ln)]
    return len(lines), sum(1 for ln in lines if RISK_RESPONSE.search(ln))


def _cap_item(result: ReportAiResult, key: str, note: str) -> bool:
    for item in result.llm.items:
        if item.item_key == key and item.score >= FIVE:
            item.score = CAPPED_TO
            item.gaps.append(note)
            return True
    return False


def apply_verification_caps(result: ReportAiResult, plan_text: str) -> ReportAiResult:
    """수익성·위험 관리가 5단계(100점)면 검증을 통과했는지 보고, 못 했으면 4단계로 낮추고 사유를 '보완할 점'에 적는다.
    종합 점수·등급·항목 등급을 다시 계산한다."""
    if not result.llm.items:
        return result
    changed = False
    profit = next((i for i in result.llm.items if i.item_key == PROFIT_ITEM), None)
    if profit is not None and profit.score >= FIVE:
        checks = result.finance_checks
        all_match = bool(checks) and all(c.result == "일치" for c in checks)
        try:
            fit = build_finance_fit(result.llm.finance, checks, plan_text)
        except Exception:
            fit = None
        leftover = [f for f in (fit or []) if f.get("fix")]
        if not all_match:
            changed |= _cap_item(result, PROFIT_ITEM, "재무 검산 7개가 모두 일치하지 않아 우수(100점)가 아닌 80점까지만 인정됩니다")
        elif fit is None or leftover:
            names = ", ".join(f.get("label") for f in leftover[:3])
            why = f"재무 내용 점검에서 보완할 점이 남아 있어({names})" if leftover else "재무 내용 점검을 하지 못해"
            changed |= _cap_item(result, PROFIT_ITEM, f"계산은 맞지만 {why} 우수(100점)가 아닌 80점까지만 인정됩니다")
    risk = next((i for i in result.llm.items if i.item_key == RISK_ITEM), None)
    if risk is not None and risk.score >= FIVE:
        total, answered = risk_items(plan_text)
        if total < RISK_MIN_ITEMS or answered < total:
            reason = (f"위험 요인이 {total}개뿐이어서" if total < RISK_MIN_ITEMS else f"위험 요인 {total}개 중 {total - answered}개에 대응이 적혀 있지 않아")
            changed |= _cap_item(result, RISK_ITEM, f"{reason} 우수(100점)가 아닌 80점까지만 인정됩니다 (위험 {RISK_MIN_ITEMS}개 이상, 각각 대응 필요)")
    if changed:
        result.grades = build_grades(result.llm.items)
        result.total_score = calc_total_score(result.llm.items)
        result.total_grade = total_to_grade(result.total_score)
    return result


ITEM_NAME = {"item_differentiation": "사업 아이템 및 차별성", "market_customer": "시장성 및 고객 분석",
             "business_model_profit": "사업 모델 및 수익성", "marketing": "마케팅 전략",
             "operation_plan": "운영 및 실행 계획", "risk_management": "위험 관리"}


# 상권 비교 결과를 항목 점수에 반영한다 (상권을 연결했을 때만).
#  - 완성도 점수·등급(result.total_score·grades)은 바꾸지 않는다. 항목마다 '상권 반영 점수'를 따로 계산해 돌려준다.
#  - 감점 규칙은 data/report_ai/area_fit_config.json 의 item_deduction. 감점 사유는 항목의 '보완할 점'에 "[상권] …" 문장으로 더한다.
def apply_area_adjustment(result: ReportAiResult, area_comparison: dict | None) -> dict | None:
    rows = {r.get("key"): r for r in (area_comparison or {}).get("rows") or [] if isinstance(r, dict) and r.get("grade")}
    if not rows or not result.llm.items:
        return None
    rules = load_config().get("item_deduction", [])
    out_items, adjusted_copies = [], []
    for item in result.llm.items:
        steps, reasons = 0, []
        for rule in rules:
            row = rows.get(rule["row"])
            if rule["item"] != item.item_key or not row:
                continue
            hit = rule["flag"] in (row.get("flags") or []) if rule.get("flag") else row.get("grade") in rule.get("grades", [])
            if not hit:
                continue
            if rule["steps"] > steps:
                steps = rule["steps"]
            gap = f"({row.get('gapText')})" if row.get("gapText") else ""
            reasons.append(f"[상권] {row.get('label')} 판정이 '{row.get('grade')}'{gap}이라 {ITEM_NAME.get(item.item_key, item.item_key)} 점수를 낮췄어요.")
        adjusted = max(1, item.score - steps)
        applied = item.score - adjusted
        if applied and reasons:
            reason = reasons[0] if len(reasons) == 1 else reasons[-1]
            item.gaps.append(reason.replace("점수를 낮췄어요.", f"점수를 {applied}단계 낮췄어요."))
        out_items.append(dict(item_key=item.item_key, base_score=item_score(item.score), adjusted_score=item_score(adjusted),
                              deduction_steps=applied, reasons=reasons if applied else []))
        copy = item.model_copy(update={"score": adjusted})
        adjusted_copies.append(copy)
    return dict(items=out_items, total_score_base=result.total_score,
                total_score_adjusted=calc_total_score(adjusted_copies),
                note="완성도 점수·등급은 그대로이고, 상권 반영 점수는 상권 비교 결과를 더한 참고 점수예요.")
