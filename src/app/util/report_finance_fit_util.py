import re
from typing import Callable

from app.schema.report_ai_schema import FinanceCheck, FinanceRaw
from app.util.report_finance_util import sum_items

# 재무 점검의 '내용 기준 적합성' (2026-12-04, 검토 보고서 문체 가이드 기준)
#  - 기존 result(일치/불일치/근거 누락)는 계산이 맞는지만 본다. 여기서는 계산이 맞아도 내용이 빠졌는지를 본다.
#  - 불일치 → REVIEW(계산 다시 확인) / 근거 누락 → UNKNOWN(정보 누락) / 일치 → 아래 내용 점검을 모두 통과해야 FIT
#  - 기획서 전체 글에서 정규식으로 찾는다. 특정 기획서의 이름이나 값은 쓰지 않는다.
#  - 화면 표시: FIT=적합 / REVIEW=검토 필요 / UNKNOWN=확인 불가
# 내용 점검 한 건: name(빠진 것 이름, reason 에 쓴다), ask(수정 요청, '적' 앞까지), note(있으면 name 대신 쓰는 사실 문장)
Issue = dict

LOAN_WORDS = r"대출|융자|차입"
DEDUCTION = r"이자|세금|소득세|법인세|대표\s*(?:자\s*)?(?:보수|급여|인건비|인출)|영업이익"


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


def _loan_context(text: str, finance: FinanceRaw) -> str | None:
    """대출 항목이 있으면 그 줄과 앞뒤 줄을 돌려준다 (금리·기간·상환 방식을 찾을 범위). 없으면 None."""
    has_loan = any(re.search(LOAN_WORDS, i.name) and (i.amount or 0) > 0 for i in finance.funding)
    if not has_loan:
        return None
    lines = text.split("\n")
    picked: list[str] = []
    for idx, ln in enumerate(lines):
        if re.search(LOAN_WORDS, ln):
            picked += lines[max(0, idx - 1): idx + 2]
    return "\n".join(picked)


def _issues_startup(finance: FinanceRaw, text: str) -> list[Issue]:
    if _has(r"운전자금|개업\s*전|예비비|여유\s*자금", text) or any(re.search(r"운전|예비", i.name) for i in finance.startup_costs):
        return []
    return [dict(name="운전자금·개업 전 비용 항목", ask="운전자금과 개업 전 비용을 창업 비용 항목에")]


def _issues_funding(finance: FinanceRaw, text: str) -> list[Issue]:
    issues: list[Issue] = []
    fund, cost = sum_items(finance.funding), sum_items(finance.startup_costs)
    if fund is not None and cost is not None and fund == cost \
            and not any(re.search(r"운전|예비", i.name) for i in finance.startup_costs):
        issues.append(dict(name="여유 자금 0원", ask="운전자금을 조달 계획에",
                           note="조달 합계와 창업 비용 합계가 같아 여유 자금이 0원입니다."))
    loan = _loan_context(text, finance)
    if loan is not None:
        if not _has(r"금리|이자율|\d\s*%", loan):
            issues.append(dict(name="대출 금리", ask="대출 금리를"))
        if not _has(r"\d+\s*년", loan):
            issues.append(dict(name="대출 기간", ask="대출 기간을"))
        if not _has(r"상환|거치", loan):
            issues.append(dict(name="상환 방식", ask="상환 방식을"))
        if not any(re.search(r"이자|금융비용|상환", i.name) for i in finance.monthly_costs):
            issues.append(dict(name="운영 비용의 이자 항목", ask="운영 비용에 대출 이자 항목을"))
    return issues


def _issues_sales(finance: FinanceRaw, text: str) -> list[Issue]:
    issues: list[Issue] = []
    if not _has(r"부가세|부가가치세|VAT|공급가액", text):
        issues.append(dict(name="객단가의 부가세 포함 여부", ask="객단가가 부가세 포함인지 제외인지"))
    if not _has(r"좌석|석\b|회전|가동률", text):
        issues.append(dict(name="방문객 산출 근거", ask="좌석 수 × 회전율 × 가동률로 방문객을 계산해"))
    return issues


def _issues_monthly_cost(finance: FinanceRaw, text: str) -> list[Issue]:
    if _has(r"4대\s*보험|사대\s*보험|퇴직", text) or any(re.search(r"보험|퇴직", i.name) for i in finance.monthly_costs):
        return []
    return [dict(name="4대 보험·퇴직금 기준", ask="인건비에 4대 보험과 퇴직금을 포함하는지")]


def _issues_profit(finance: FinanceRaw, text: str) -> list[Issue]:
    if not _has(r"순이익", text) or _has(DEDUCTION, text):
        return []
    return [dict(name="이자·세금·대표 보수 차감 언급", ask="영업이익으로 용어를 바꾸거나 이자·세금·대표 보수를 차감한 금액을")]


def _issues_payback(finance: FinanceRaw, text: str) -> list[Issue]:
    if _has(r"세후|인출|현금흐름", text):
        return []
    return [dict(name="세후·대표 인출 후 현금흐름 기준", ask="회수 기간을 세후·대표 인출 후 현금흐름 기준으로 계산해")]


def _issues_break_even(finance: FinanceRaw, text: str) -> list[Issue]:
    if _has(r"고정비|변동비", text):
        return []
    return [dict(name="고정비·변동비 구분 기준", ask="비용을 고정비와 변동비로 나눈 표를")]


# 재무 점검 label(report_finance_util 의 7개) → 내용 점검
FIT_RULES: dict[str, Callable[[FinanceRaw, str], list[Issue]]] = {
    "창업 비용 합계": _issues_startup,
    "자금 조달": _issues_funding,
    "예상 매출": _issues_sales,
    "운영 비용": _issues_monthly_cost,
    "월 순이익": _issues_profit,
    "투자금 회수 기간": _issues_payback,
    "손익분기점": _issues_break_even,
}


def _josa(word: str, with_batchim: str, without: str) -> str:
    last = word.strip()[-1:]
    if "가" <= last <= "힣":
        return word + (with_batchim if (ord(last) - 0xAC00) % 28 else without)
    return word + with_batchim


_QUOTE_TAIL = " \t\r\n.,，。)）]}\"'”’…"
_DIGIT_BATCHIM = set("013678")   # 영·일·삼·육·칠·팔 → 받침 있음


def quote_josa(quote: str) -> str:
    """인용문 뒤 '이라고/라고'. 끝의 공백·마침표·쉼표·닫는 괄호·말줄임표를 빼고 마지막 글자로 고른다."""
    s = (quote or "").rstrip(_QUOTE_TAIL)
    last = s[-1:]
    if "가" <= last <= "힣":
        return "이라고" if (ord(last) - 0xAC00) % 28 else "라고"
    if last.isdigit():
        return "이라고" if last in _DIGIT_BATCHIM else "라고"
    return "이라고"


def _opening(check: FinanceCheck) -> str:
    if check.original:
        return f'기획서는 {_josa(check.label, "을", "를")} "{check.original}"{quote_josa(check.original)} 적었습니다.'
    return f"기획서에 {_josa(check.label, '이', '가')} 없습니다."


def _fix_text(check: FinanceCheck, issues: list[Issue]) -> str:
    first = "계산은 맞아요."   # 원문 수치는 표의 '원문 수치' 칸에 이미 있으므로 다시 인용하지 않는다
    missing = [i["name"] for i in issues if "note" not in i]
    notes = [i["note"] for i in issues if "note" in i]
    second_parts = []
    if missing:
        names = ", ".join(missing[:-1] + [_josa(missing[-1], "이", "가")]) if len(missing) > 1 else _josa(missing[0], "이", "가")
        second_parts.append(f"다만 {names} 없습니다.")
    second_parts += notes
    asks = [i["ask"] for i in issues]
    third = ("고, ".join(a + " 적" for a in asks) + "어 두면 더 좋아요.") if len(asks) <= 2 else "빠진 항목을 기획서에 적어 두면 더 좋아요."
    return " ".join([first, *second_parts, third])


def build_finance_fit(finance: FinanceRaw, checks: list[FinanceCheck], plan_text: str) -> list[dict]:
    """재무 점검(checks)마다 내용 기준 적합성을 계산한다. checks 와 같은 순서의 dict 목록
    (label, fit, fit_reason, fix). fit: FIT / REVIEW / UNKNOWN. 실패해도 그 줄만 UNKNOWN 으로 두고 계속한다."""
    text = re.sub(r"[ \t ]+", " ", plan_text or "")
    out: list[dict] = []
    for c in checks:
        try:
            if c.result == "불일치":
                fit, reason = "REVIEW", "계산 불일치 · 계산을 다시 확인"
                # 검산식은 표의 '검산 · 수정 방법' 칸에 이미 있으므로 문단에서는 반복하지 않는다
                fix = "적힌 값과 검산 값이 다릅니다. 계산을 다시 확인해 주세요."
            elif c.result == "검산 불가":
                fit, reason = "UNKNOWN", "검산 불가 · 표를 다 읽지 못함"
                fix = "표의 일부 행을 읽지 못해 합계를 검산하지 못했습니다. 항목마다 한 줄씩 '항목 이름 + 금액(만 원)'으로 적어 주세요."
            elif c.result == "근거 누락":
                fit, reason = "UNKNOWN", "정보 누락 · 계산에 필요한 값이 없음"
                if c.missing_note:   # 어떤 값이 없는지 구체적으로 안내 (예전 결과·값 구분이 안 되는 경우는 아래 기본 문장)
                    fix = c.missing_note
                    if not c.missing_inputs:   # 월 순이익이 0 이하라 계산 못 한 경우는 '값 없음'이 아니다
                        reason = "계산 불가 · 월 순이익이 0 이하"
                else:
                    fix = f"{_opening(c)} 계산에 필요한 값이 없어 검산하지 못했습니다. 계산에 쓴 항목과 금액을 기획서에 적어 주세요."
            else:
                rule = FIT_RULES.get(c.label)
                issues = rule(finance, text) if rule else []
                if issues:
                    fit = "FIT"   # 계산이 맞으면 근거만 빠져도 적합 (보완하면 좋은 점으로만 안내)
                    reason = "계산 일치 · 보완하면 좋은 점 있음"
                    fix = _fix_text(c, issues)
                else:
                    fit, reason, fix = "FIT", "계산 일치 · 내용 기준 충족", None
        except Exception:
            fit, reason, fix = "UNKNOWN", "확인 불가", None
        out.append(dict(label=c.label, fit=fit, fit_reason=reason, fix=fix))
    return out
