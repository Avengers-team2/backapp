import re
from dataclasses import dataclass, field

from app.util.report_finance_fit_util import FIT_RULES, LOAN_WORDS
from app.util.report_finance_util import score_to_grade
from app.util.report_model_feedback_util import check_elements
from app.util.report_score_util import item_score

# 모델 모드(REVIEW_MODE=model) 최종 의견의 '규칙 초안'.
# 2~5번(항목별 평가·재무 점검·상권 비교·개선 제안)의 결과를 모아 결론 → 보완 제안 → 강점 활용 아이디어 → 첫 할 일 순으로 쓴다.
# - 재료에 있는 값만 조합한다. Gemini 없이도 완성된 문장이어야 한다 (Gemini 는 이 초안을 다듬기만 한다).
# - 상권 비교·재무 내용 기준(finance_fit)은 run_report_review 3단계에서 계산되므로 그 뒤에 호출한다.
# - 점수·등급·재무 검산·상권 비교 계산은 읽기만 하고 바꾸지 않는다.

ITEM_LABELS = {
    "item_differentiation": "사업 아이템 및 차별성",
    "market_customer": "시장성 및 고객 분석",
    "business_model_profit": "사업 모델 및 수익성",
    "marketing": "마케팅 전략",
    "operation_plan": "운영 및 실행 계획",
    "risk_management": "위험 관리",
}

MAX_ADVICE = 3      # 보완 제안으로 쓰는 문제 수
MAX_FINANCE = 2     # 그중 재무 문제 최대 개수 (재무만 줄줄이 나오지 않게)
MAX_IDEAS = 2       # 강점 활용 아이디어 수
MAX_DRAFT_LEN = 800  # 규칙 초안 길이 상한 (넘으면 보완 제안을 2개로 줄인다). 수치 문장이 들어가 600 → 800
QUOTE_MIN = 15      # 강점 아이디어에 인용하는 기획서 문장의 최소 길이 (이보다 짧으면 표 조각으로 보고 뺀다)

# 빠진 요소(ITEM_CHECKLIST 요소 이름) → 어떻게 채우면 되는지 방법 문장 ("~해 보세요"로 끝남)
ELEMENT_ADVICE = {
    "핵심 상품·서비스": "대표 상품 한두 가지의 구성과 판매 방식을 적어 보세요.",
    "경쟁사·기존 업체 대비 차이": "가까운 경쟁 매장 두세 곳을 직접 방문해 가격·메뉴·분위기를 비교하고, 우리만의 차이를 표로 정리해 보세요.",
    "가격·구성": "대표 상품의 가격과 구성을 표로 정리해 보세요.",
    "타깃 고객": "주 고객을 연령·직업·방문 시간대로 나눠 구체적으로 적어 보세요.",
    "상권·입지 범위": "가게 반경과 주변 주요 시설을 지도와 함께 적어 보세요.",
    "경쟁 점포 현황": "직접 걸어서 확인한 경쟁 점포 목록을 만들고, 우리 가게와 다른 점을 비교해 적어 보세요.",
    "수요 근거(조사·통계)": "후보지 앞 유동인구를 시간대별로 직접 세어 본 결과나 간단한 설문 응답을 근거로 넣어 보세요.",
    "가격(객단가)": "객단가를 메뉴 구성별로 계산해 한 줄로 적어 보세요.",
    "매출 산출 근거": "좌석 수 × 회전율 × 객단가 × 영업일로 월 매출을 풀어 적어 보세요.",
    "비용 구성": "임대료·인건비·재료비를 항목별 월 금액으로 나눠 적어 보세요.",
    "손익분기·회수 계획": "월 순이익으로 투자금을 몇 개월에 회수하는지 계산해 적어 보세요.",
    "홍보 채널": "주 고객이 많이 쓰는 채널을 한두 곳 정해 오픈 첫 달 게시 계획을 적어 보세요.",
    "실행 시기·기간": "오픈 전후 시기별로 무엇을 할지 일정표로 적어 보세요.",
    "혜택·예산": "첫 방문 혜택과 월 홍보 예산을 금액으로 정해 적어 보세요.",
    "인력 구성": "시간대별로 필요한 인원을 정해 근무표로 적어 보세요.",
    "영업시간·운영 방식": "영업 시간과 주문부터 제공까지의 흐름을 시간표로 적어 보세요.",
    "준비 일정": "계약부터 오픈까지의 준비 일정을 주 단위로 적어 보세요.",
    "재료·공급처": "주요 재료의 공급처와 발주 주기를 정해 적어 보세요.",
    "위험 요인": "비수기나 재료 가격 상승처럼 예상되는 위험부터 먼저 적어 보세요.",
    "대응 방안": "위험마다 미리 할 대응을 한 줄씩 짝지어 적어 보세요.",
}
NUMBER_ADVICE = "금액·인원·기간 같은 수치를 넣어 한 줄씩 구체적으로 적어 보세요."

# 빠진 요소가 가리키는 문제 묶음 (같은 묶음이면 하나로 합친다)
ELEMENT_TOPIC = {
    "수요 근거(조사·통계)": "customer", "타깃 고객": "customer",
    "경쟁 점포 현황": "competition",
    "가격(객단가)": "sales", "매출 산출 근거": "sales", "비용 구성": "sales", "손익분기·회수 계획": "sales",
}
ITEM_TOPIC = {
    "item_differentiation": "differentiation", "market_customer": "customer", "business_model_profit": "sales",
    "marketing": "marketing", "operation_plan": "operation", "risk_management": "risk",
}
# 상권 비교 행 key → 문제 묶음
AREA_TOPIC = {
    "mainAge": "customer", "genderShare": "customer", "peakTime": "operation", "topWeekday": "operation",
    "avgMonthlySales": "sales", "avgTicket": "sales", "avgRent": "sales",
    "sameStoreCount": "competition", "openCloseRate": "risk", "region": "area_required", "industry": "area_required",
}

# 강점 항목 → 새 시도 아이디어 ("~를 시도해 보는 건 어떨까요?" 앞부분). 기획서에 없는 사실은 넣지 않는 일반적인 확장 방향만 쓴다
STRENGTH_IDEAS = {
    "item_differentiation": "대표 상품 중심의 시즌 한정 구성이나 세트를",
    "market_customer": "주 고객이 많이 찾는 시간대에 맞춘 전용 구성이나 예약 메뉴를",
    "business_model_profit": "객단가를 높이는 세트나 추가 주문 메뉴를",
    "marketing": "계획한 홍보 채널에서 단골을 위한 적립이나 재방문 혜택을",
    "operation_plan": "사전 주문(픽업)처럼 회전율을 높이는 판매 방식을",
    "risk_management": "정리한 대응 방안을 운영 점검표로 만들어 정기적으로 확인하는 방식을",
}


@dataclass
class Candidate:
    topic: str       # 같은 문제를 가리키는 것끼리 묶는 이름
    headline: str    # '가장 큰 약점'·'가장 먼저 할 일' 문장에 쓰는 짧은 말
    advice: str      # 어떻게 설계하면 되는지 방법 문장
    severity: int    # 클수록 먼저
    source: str      # finance / area / item
    facts: list[str] = field(default_factory=list)   # advice 앞에 붙이는 실제 수치 문장 (재무 점검 결과값만)

    def text(self, facts: list[str] | None = None) -> str:
        return " ".join([*(self.facts if facts is None else facts), self.advice])


def _josa(word: str, with_batchim: str, without: str) -> str:
    last = word.strip()[-1:]
    if "가" <= last <= "힣":
        return word + (with_batchim if (ord(last) - 0xAC00) % 28 else without)
    return word + with_batchim


_DIGIT_EURO = {"0": "으로", "3": "으로", "6": "으로"}   # 영·삼·육은 받침이 있다


def _euro(word: str) -> str:
    """"(으)로" 붙이기: 받침 없음·ㄹ 받침 → 로, 그 밖의 받침 → 으로 (길동 → 길동으로, 서울 → 서울로)."""
    word = word.strip()
    last = word[-1:]
    if "가" <= last <= "힣":
        batchim = (ord(last) - 0xAC00) % 28
        return word + ("로" if batchim in (0, 8) else "으로")
    return word + _DIGIT_EURO.get(last, "로")


def _won(amount: int | None) -> str | None:
    return f"{amount // 10000:,}만 원" if amount else None


def _first_sentence(text: str, limit: int = 60) -> str:
    text = re.sub(r"^[◾•\-\s]+", "", (text or "").strip())
    first = re.split(r"(?<=[.다])\s", text, maxsplit=1)[0]
    return first if len(first) <= limit else first[:limit].rstrip() + "…"


# ─────────────────────────────────────────
# 재료 모으기 (3번 재무 · 4번 상권 · 2번 항목)
# ─────────────────────────────────────────
MAX_FACT_NUMBERS = 6   # 최종 의견 전체에 쓰는 수치 개수 상한
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _calc_value(check) -> str | None:
    """검산식 'A + B = C (설명)' 에서 이미 계산된 결과 C 만 꺼낸다. 직접 계산하지 않는다."""
    if not check.formula or "=" not in check.formula:
        return None
    tail = re.sub(r"\s*\(.*$", "", check.formula.rsplit("=", 1)[1].strip()).strip()
    won = re.fullmatch(r"([\d,]+)원", tail)   # 예상 매출 검산식은 원 단위
    if won:
        return _won(int(won.group(1).replace(",", "")))
    return tail or None


def _checks_by_label(result) -> dict:
    return {c.label: c for c in result.finance_checks}


def _payback_parts(check) -> tuple[str, str, str] | None:
    """'5,000만 원 ÷ 120만 원 = 약 42개월' → (창업 비용, 월 순이익, 회수 기간)"""
    found = re.fullmatch(r"\s*(.+?)\s*÷\s*(.+?)\s*=\s*(약 [\d.]+개월)\s*", check.formula or "")
    return found.groups() if found else None


def _fact_for(label: str, check, finance) -> str | None:
    """재무 점검 한 줄의 실제 값을 '무엇이 / 현재 몇' 문장으로. 값이 없으면 None (지어내지 않는다)."""
    orig = check.original
    if label == "투자금 회수 기간":
        parts = _payback_parts(check)
        if parts:
            cost, profit, months = parts
            return f"월 순이익 {profit} 기준으로 창업 비용 {cost}을 회수하는 데 {months}이 걸려요."
        return f"기획서는 투자금 회수 기간을 {orig}으로 적었어요." if orig else None
    if label == "자금 조달":
        loan = next((i for i in finance.funding if re.search(LOAN_WORDS, i.name) and (i.amount or 0) > 0), None)
        total = _calc_value(check)
        if loan and _won(loan.amount):
            if re.search(r"원리금|상환", loan.name):   # 매달 나가는 상환액
                return f"대출 원리금으로 매달 {_won(loan.amount)}이 고정으로 나가요."
            return f"자금 조달 중 {_josa(loan.name, '은', '는')} {_won(loan.amount)}이에요."
        return f"자금 조달 합계는 {total}이에요." if total else None
    templates = {
        "창업 비용 합계": "창업 비용은 {v}이에요.",
        "예상 매출": "월 매출은 {v}으로 잡혀 있어요.",
        "운영 비용": "월 운영 비용은 {v}이에요.",
        "월 순이익": "월 순이익은 {v}이에요.",
        "손익분기점": "손익분기 월 매출은 {v}이에요.",
    }
    return templates[label].format(v=orig) if label in templates and orig else None


def _mismatch_fact(check) -> str:
    calc = _calc_value(check)
    return f"{_josa(check.label, '은', '는')} 기재 {check.original}, 계산 {calc}이에요." if check.original and calc else \
        (f"{check.label} 검산 결과는 {check.formula}이에요." if check.formula else "")


def _finance_candidates(result, finance_fit, plan_text: str) -> list[Candidate]:
    out: list[Candidate] = []
    finance = result.llm.finance
    wrong = [c for c in result.finance_checks if c.result == "불일치"]
    if wrong:   # 불일치가 여러 건이어도 '계산을 다시 맞추라'는 하나의 문제로 묶는다
        shown = wrong[:2]
        names = ", ".join(c.label for c in shown) + (" 등" if len(wrong) > 2 else "")
        facts = [f for f in (_mismatch_fact(c) for c in shown) if f]
        # 수치 문장("A는 기재 X, 계산 Y예요.")이 이미 어긋남을 말하므로, 그게 있으면 "검산과 맞지 않아요" 문장은 되풀이하지 않는다
        fix = "항목별 금액을 표로 나눠 다시 합산하고, 합계와 월 순이익·회수 기간을 함께 고쳐 보세요."
        advice = fix if facts else f"{_josa(names, '이', '가')} 검산과 맞지 않아요. {fix}"
        out.append(Candidate("finance:mismatch", "재무 수치 계산", advice, 100, "finance", facts))
    for c in result.finance_checks:
        fact = None
        try:
            fact = _fact_for(c.label, c, finance)
        except Exception:
            pass
        facts = [fact] if fact else []
        if c.result == "근거 누락":
            out.append(Candidate(f"finance:{c.label}", f"{c.label}의 계산 근거",
                                 f"{_josa(c.label, '은', '는')} 계산에 쓴 항목과 금액을 한 표로 적어 두면 검산할 수 있어요. 항목별 금액을 적어 보세요.",
                                 75, "finance", facts))
        elif c.result == "일치" and finance_fit is not None:   # 계산은 맞지만 내용 기준으로 빠진 것 (finance_fit 계산이 실패했으면 건너뜀)
            rule = FIT_RULES.get(c.label)
            try:
                issues = rule(finance, re.sub(r"[ \t ]+", " ", plan_text or "")) if rule else []
            except Exception:
                issues = []
            if not issues:
                continue
            loan = next((i for i in finance.funding if re.search(LOAN_WORDS, i.name) and (i.amount or 0) > 0), None)
            interest = next((i for i in issues if i["name"] == "운영 비용의 이자 항목"), None)
            if interest and loan:
                checks = _checks_by_label(result)
                pay, prof = checks.get("투자금 회수 기간"), checks.get("월 순이익")
                loan_facts = ([f"대출 원리금으로 매달 {_won(loan.amount)}이 고정으로 나가요."] if re.search(r"원리금|상환", loan.name)
                              else [f"{_josa(loan.name, '은', '는')} {_won(loan.amount)}이에요."])
                parts = _payback_parts(pay) if pay else None
                if parts:
                    loan_facts.append(f"월 순이익 {parts[1]} 기준 회수 기간 {parts[2]}은 이자를 반영하기 전 값이에요.")
                elif prof and prof.original:
                    loan_facts.append(f"현재 월 순이익 {prof.original}은 이자를 반영하기 전 값이에요.")
                out.append(Candidate("finance:interest", "대출 이자 반영",
                                     "이 대출의 월 이자를 운영 비용 항목에 따로 적고, 월 순이익과 회수 기간을 다시 계산해 보세요.",
                                     78, "finance", loan_facts))
                continue
            first = issues[0]
            if "note" in first:
                advice = f"{first['note']} {first['ask']} 적어 보세요."
            else:
                advice = f"{c.label} 근거로 {first['ask']} 적어 보세요."
            # 대출 관련 보완은 먼저, 회수 기간·손익분기는 그다음, 나머지는 기본 순서
            severity = 72 if (c.label == "자금 조달" and loan) else 62 if c.label in ("투자금 회수 기간", "손익분기점") else 60
            out.append(Candidate(f"finance:{c.label}", f"{c.label}의 근거", advice, severity, "finance", facts))
    return out


def _area_advice(row: dict) -> tuple[str, str] | None:
    key, label = row.get("key"), row.get("label") or ""
    a, p = row.get("analysisValue") or "", row.get("planValue") or ""
    verdict = row.get("verdict")
    missing = row.get("basisMissing") or []
    differs = verdict in ("DIFF", "BIG_DIFF") or (row.get("group") == "required" and row.get("result") == "DIFF")
    if differs and a and p:
        if key == "mainAge":
            return (f"주 고객 연령대 근거",
                    f"상권 데이터에서 매출 비중이 가장 큰 연령대는 {_euro(a)} 나와요. 기획서가 주 고객으로 잡은 {p}의 근거로 인근 직장 인구 수나 "
                    f"점심 시간대 후보지 앞 유동인구를 직접 세어 본 결과를 넣고, {a} 고객을 위한 메뉴나 시간대도 함께 설계해 보세요.")
        if key == "genderShare":
            return ("고객 성별 근거", f"상권 매출은 {a}인데 기획서는 {_euro(p)} 잡았어요. 이 성별 고객을 끌어올 메뉴와 홍보 방식을 정해 적어 보세요.")
        if key == "peakTime":
            return ("피크 시간대 운영", f"상권의 피크 시간대는 {a}인데 기획서는 {_josa(p, '이에요', '예요')}. 영업 시간표를 피크 시간대에 맞춰 인력과 준비 시간을 다시 배치해 보세요.")
        if key == "topWeekday":
            return ("요일별 운영", f"상권에서 매출이 가장 높은 요일은 {_josa(a, '이에요', '예요')}. 이 요일의 인력과 재료 준비량을 다른 요일보다 넉넉하게 잡는 운영안을 적어 보세요.")
        if key == "avgMonthlySales":
            rate = row.get("diffRate")
            gap = f"{abs(rate):.0f}% {'높게' if rate > 0 else '낮게'} " if rate is not None else ""
            return ("예상 매출 근거",
                    f"기획서의 예상 매출 {p}은 상권 점포당 평균 월매출 {a}보다 {gap}잡혀 있어요. 좌석 수 × 회전율 × 객단가 × 영업일로 매출을 풀어 쓰고, "
                    f"상권 평균과 다른 이유를 한 줄로 적어 보세요.")
        if key == "sameStoreCount":
            return ("경쟁 점포 파악", f"상권 데이터의 동종 점포는 {a}인데 기획서는 {_euro(p)} 적었어요. 직접 걸어서 확인한 경쟁 점포 목록을 만들고 우리 가게와 다른 점을 비교해 적어 보세요.")
        if key in ("region", "industry"):
            return (f"상권 분석과 기획서의 {label} 차이",
                    f"상권 분석은 {a}인데 기획서는 {_euro(p)} 적혀 있어요. 둘 중 하나로 {label} 기준을 맞추거나, 다른 이유를 한 줄로 적어 보세요.")
        return (f"{label} 차이", f"상권 데이터의 {_josa(label, '은', '는')} {a}인데 기획서는 {_josa(p, '이에요', '예요')}. 차이가 나는 이유를 한 줄로 적어 보세요.")
    if missing:   # 값은 맞지만 근거가 빠진 경우 (근거 보완)
        names = ", ".join(missing[:2])
        return (f"{label} 근거 보완", f"{_josa(label, '은', '는')} 상권 데이터와 맞지만 {_josa(names, '이', '가')} 빠져 있어요. 기획서에 {names}를 한 줄로 적어 두세요.")
    return None


def _area_candidates(area_comparison) -> list[Candidate]:
    if not area_comparison:
        return []
    out: list[Candidate] = []
    for row in area_comparison.get("rows") or []:
        if row.get("grade"):   # 등급이 매겨진 상권 행은 맨 앞 상권 문단(build_area_paragraph)에서 다룬다
            continue
        try:
            got = _area_advice(row)
        except Exception:
            got = None
        if not got:
            continue
        headline, advice = got
        differs = row.get("verdict") in ("DIFF", "BIG_DIFF") or (row.get("group") == "required" and row.get("result") == "DIFF")
        topic = AREA_TOPIC.get(row.get("key"), f"area:{row.get('key')}")
        out.append(Candidate(topic, headline, advice, 85 if differs else 55, "area"))
    return out


def _item_candidates(result) -> list[Candidate]:
    out: list[Candidate] = []
    for item in result.llm.items:
        if item.score >= 4 or not item.gaps:
            continue
        name = ITEM_LABELS.get(item.item_key, item.item_key)
        base = {1: 55, 2: 45, 3: 35}.get(item.score, 35)
        gap = item.gaps[0]
        element = None
        found = re.match(r"(.+?)에 대한 내용이 보이지 않습니다", gap)
        if found and found.group(1) in ELEMENT_ADVICE:
            element = found.group(1)
        # 수치 부족이 첫 번째 gap 이면 그 뒤의 빠진 요소 gap 을 먼저 보여 줄지 정하지 않고 첫 번째 gap 기준으로 쓴다
        if element:
            advice, topic = f"{name}에서는 {ELEMENT_ADVICE[element]}", ELEMENT_TOPIC.get(element, ITEM_TOPIC[item.item_key])
            headline = f"{name}의 {element.split('(')[0]}"
        elif "수치 없이" in gap:
            advice, topic, headline = f"{name}에서는 {NUMBER_ADVICE}", ITEM_TOPIC[item.item_key], f"{name}의 수치 근거"
        elif "찾지 못함" in gap:
            advice, topic, headline = f"{name}를 새로 추가해, 기본 구성을 한 쪽 분량으로 적어 보세요.", ITEM_TOPIC[item.item_key], f"{name} 내용"
        else:
            continue
        out.append(Candidate(topic, headline, advice, base, "item"))
    return out


def collect_candidates(result, plan_text: str, area_comparison, finance_fit) -> list[Candidate]:
    """보완 후보를 모아 (1) 같은 문제는 가장 급한 것 하나로 묶고 (2) 급한 순으로 정렬한다."""
    cands = _finance_candidates(result, finance_fit, plan_text) + _area_candidates(area_comparison) + _item_candidates(result)
    # 5번 개선 제안에서 '높음'으로 지목한 문제는 조금 더 앞으로
    high = [s.problem for s in result.llm.suggestions if s.priority == "높음"]
    for c in cands:
        key = c.headline.split(" ")[0]
        if any(key and key in problem for problem in high):
            c.severity += 5
    merged: dict[str, Candidate] = {}
    for c in cands:
        if c.topic not in merged or c.severity > merged[c.topic].severity:
            merged[c.topic] = c
    return sorted(merged.values(), key=lambda c: -c.severity)


def pick_advice(cands: list[Candidate]) -> list[Candidate]:
    picked, finance_count = [], 0
    for c in cands:
        if c.source == "finance":
            if finance_count >= MAX_FINANCE:
                continue
            finance_count += 1
        picked.append(c)
        if len(picked) >= MAX_ADVICE:
            break
    return picked


def strong_items(result):
    return sorted([i for i in result.llm.items if i.score >= 4], key=lambda i: -i.score)


# ─────────────────────────────────────────
# 규칙 초안 (① 결론 ② 보완 제안 ③ 강점 활용 아이디어 ④ 마무리)
# ─────────────────────────────────────────
def _quote_from_strengths(item) -> str | None:
    # 중간에 잘리지 않은(…로 끝나지 않는) 온전한 문장만 인용한다. 표 조각 같은 짧은 글도 뺀다
    for s in item.strengths:
        found = re.search(r"“(.+?)”", s)
        if found and not found.group(1).endswith("…") and len(found.group(1)) >= QUOTE_MIN:
            return found.group(1).strip()
    return None


def _elements_from_strengths(item) -> str | None:
    for s in item.strengths:
        if s.startswith("다루고 있는 내용:"):
            return s.split(":", 1)[1].strip()
    return None


# ── 상권 문단 (상권을 연결한 보고서의 최종 의견 첫 문단) ──
# 괴리가 큰 순(최우선 → 검토 필요 → 보완) 상위 3건을 계산된 값 그대로 문장으로 옮긴다. 숫자는 비교 행·재산정 결과에 있는 것만 쓴다.
AREA_GAP_MAX = 3
_GRADE_RANK = {"적합": 0, "보완": 1, "검토 필요": 2, "최우선": 3}


def _area_gap_sentence(row: dict, recalc: dict | None) -> str | None:
    key, a, p, g = row.get("key"), row.get("analysisValue") or "", row.get("planValue") or "", row.get("gapText") or ""
    flags = row.get("flags") or []
    if key == "avgMonthlySales":
        text = f"기획서 월 예상 매출 {p}은 상권 점포당 평균 {a}의 {g.split(' (')[0]}예요."
        return text + (f" 상권 평균으로 다시 계산하면 {recalc['summary']}예요." if recalc else "")
    if key == "mainAge":
        return f"주 고객 연령이 상권 상위 연령대와 {g.replace('겹침 ', '')}만 겹쳐요."
    if key == "peakTime":
        return "비중이 가장 큰 고객의 방문 시간대가 상권 매출 상위 시간대와 달라요."
    if key == "topWeekday":
        return "쉬는 요일이 상권에서 매출이 가장 높은 요일과 겹쳐요." if "closed_on_top_day" in flags else f"요일별 방문객 비중이 상권과 달라요({g})."
    if key in ("sameStoreCount", "citedStat"):
        return "기획서가 인용한 상권 수치가 현재 값과 달라요." if key == "citedStat" or "인용값 불일치" in g else "상권의 폐업 흐름에 대한 대응이 기획서에 없어요."
    return None


def build_area_paragraph(area_comparison) -> str | None:
    rows = [r for r in (area_comparison or {}).get("rows") or [] if isinstance(r, dict) and r.get("grade")]
    if not rows:
        return None
    recalc = area_comparison.get("recalc")
    fit = area_comparison.get("fit") or {}
    gaps = sorted((r for r in rows if _GRADE_RANK.get(r["grade"], 0) >= 1),
                  key=lambda r: (-_GRADE_RANK[r["grade"]], -abs(float(r.get("diffRate") or 0))))
    head = f"상권 기준으로 보면 상권 적합도는 {fit['score']}점이에요." if fit.get("score") is not None else "상권 기준으로 보면"
    sentences, shown_recalc = [], False
    for r in gaps[:AREA_GAP_MAX]:
        s = _area_gap_sentence(r, recalc if not shown_recalc else None)
        if s:
            sentences.append(s)
            shown_recalc = shown_recalc or r.get("key") == "avgMonthlySales"
    if not sentences:
        return f"{head} 기획서가 상권 값과 크게 어긋나는 곳은 없어요."
    return f"{head} " + " ".join(sentences)


def build_opinion_draft(result, plan_text: str, area_comparison, finance_fit) -> str:
    picked = pick_advice(collect_candidates(result, plan_text, area_comparison, finance_fit))
    area_par = build_area_paragraph(area_comparison)
    draft = _compose(result, picked, area_par)
    while len(draft) > MAX_DRAFT_LEN and len(picked) > 2:   # 400~600자 안팎: 길면 가장 덜 급한 제안부터 뺀다
        picked = picked[:-1]
        draft = _compose(result, picked, area_par)
    return draft


def _budget_facts(picked: list[Candidate]) -> list[list[str]]:
    """수치 문장은 앞선(급한) 제안부터 채우고, 전체 수치가 MAX_FACT_NUMBERS 를 넘으면 뒤 문장은 뺀다 (수치 없는 기존 문장으로)."""
    left, out = MAX_FACT_NUMBERS, []
    for c in picked:
        kept = []
        for f in c.facts:
            n = len(_NUM.findall(f))
            if n <= left:
                kept.append(f)
                left -= n
        out.append(kept)
    return out


def _compose(result, picked: list[Candidate], area_paragraph: str | None = None) -> str:
    strong = strong_items(result)
    paragraphs: list[str] = []

    # ① 한 줄 결론: 가장 큰 강점 하나 + 가장 큰 약점 하나 (상권을 연결했으면 상권 괴리 문단이 첫 문단이라 생략)
    best = strong[0] if strong else None
    if area_paragraph:
        paragraphs.append(area_paragraph)
    elif picked:
        weak = picked[0].headline
        if best:
            paragraphs.append(f"이 기획서는 {_josa(ITEM_LABELS[best.item_key], '이', '가')} 가장 탄탄하지만, "
                              f"{_josa(weak, '이', '가')} 가장 큰 보완 과제예요.")
        else:
            paragraphs.append(f"이 기획서는 전반적으로 보강이 필요하고, 특히 {_josa(weak, '이', '가')} 가장 큰 보완 과제예요.")
    elif best:
        paragraphs.append(f"이 기획서는 {_josa(ITEM_LABELS[best.item_key], '이', '가')} 가장 탄탄하고, 눈에 띄는 큰 약점은 보이지 않아요.")
    else:
        paragraphs.append("이 기획서는 전체 항목이 고르게 갖춰져 있어요.")

    # ② 보완 제안: 가장 중요한 2~3개 (방법 제안)
    # 재무 보완 → 상권·항목 보완 순으로 문단을 나눠, 서로 다른 이야기가 한 문단에 뭉치지 않게 한다
    if picked:
        texts = [(c.source, c.text(f)) for c, f in zip(picked, _budget_facts(picked))]
        finance_text = " ".join(t for source, t in texts if source == "finance")
        other_text = " ".join(t for source, t in texts if source != "finance")
        paragraphs += [t for t in (finance_text, other_text) if t]

    # ③ 강점을 살린 아이디어 (기획서에 실제로 적힌 문장에서 출발). 항목마다 같은 틀이 되지 않게 시작과 끝을 번갈아 쓴다
    ideas = []
    for n, item in enumerate(strong[:MAX_IDEAS]):
        name = ITEM_LABELS[item.item_key]
        quote = _quote_from_strengths(item)
        elements = _elements_from_strengths(item)
        topic = _josa(name, "은", "는") if n == 0 else _josa(name, "도", "도")
        if quote:
            lead = f"{topic} “{quote}”처럼 구체적으로 적어 두셨어요." if n == 0 else f"{topic} “{quote}”라고 적어 두신 점이 좋아요."
        elif elements:
            lead = f"{topic} {elements}까지 구체적으로 다루고 있어요." if n == 0 else f"{topic} {elements}까지 잘 담겨 있어요."
        else:
            lead = f"{topic} 잘 설계되어 있어요."
        idea = STRENGTH_IDEAS[item.item_key]
        tail = f"이를 활용해 {idea} 시도해 보면 어떨까요?" if n == 0 else f"여기에 더해 {idea} 시도해 봐도 좋겠어요."
        ideas.append(f"{lead} {tail}")
    if ideas:
        paragraphs.append(" ".join(ideas))

    # ④ 마무리: 가장 먼저 할 일 하나
    if picked:
        paragraphs.append(f"가장 먼저 {_josa(picked[0].headline, '을', '를')} 보완하는 것부터 시작해 보세요.")
    elif result.llm.suggestions:
        paragraphs.append(f"가장 먼저 “{result.llm.suggestions[0].problem}”부터 다듬어 보세요.")
    return "\n\n".join(paragraphs)


# ─────────────────────────────────────────
# Gemini 에 넘길 재료 (2~5번 + 강한 항목 + 기획서 원문 일부)
# ─────────────────────────────────────────
def build_opinion_materials(result, plan_text: str, area_comparison, finance_fit) -> str:
    lines = ["<opinion_materials>", "[2번 항목별 평가]"]
    for item in result.llm.items:
        lines.append(f"- {ITEM_LABELS.get(item.item_key, item.item_key)}: {item_score(item.score)}점 / {score_to_grade(item.score)}")
        for s in item.strengths[:2]:
            lines.append(f"    잘된 점: {s}")
        for g in item.gaps[:2]:
            lines.append(f"    보완할 점: {g}")
    lines += ["", "[3번 재무 수치 점검]"]
    for c in result.finance_checks:
        detail = f" (원문 {c.original})" if c.original else ""
        lines.append(f"- {c.label}: {c.result}{detail}" + (f" / 검산 {c.formula}" if c.result == "불일치" and c.formula else ""))
    cands = _finance_candidates(result, finance_fit, plan_text)
    for c in cands:
        if c.severity < 100:
            lines.append(f"- 빠진 내용: {c.advice}")
    facts = [f for c in sorted(cands, key=lambda c: -c.severity) for f in c.facts]
    lines += ["", "[사용 가능한 수치] (최종 의견의 숫자는 아래 문장과 이 재료에 있는 값만 쓴다)"]
    lines += [f"- {f}" for f in facts] or ["- 없음 (수치 없이 쓴다)"]
    lines += ["", "[4번 상권 분석 비교]"]
    flagged = _area_candidates(area_comparison)
    if area_comparison is None:
        lines.append("- 상권 분석을 연결하지 않음")
    fit = (area_comparison or {}).get("fit") or {}
    if fit.get("score") is not None:
        lines.append(f"- 상권 적합도 {fit['score']}점 ({fit.get('formula')})")
    recalc = (area_comparison or {}).get("recalc")
    if recalc:
        lines.append(f"- 상권 평균 기준 재산정: {recalc.get('summary')} ({recalc.get('profitFormula')})")
    for row in (area_comparison or {}).get("rows") or []:
        if row.get("grade"):   # 계산된 비교 결과 (괴리·판정은 코드가 정함)
            lines.append(f"- {row.get('label')}({row.get('basis') or '-'}): 상권 {row.get('analysisValue') or '-'} / 기획서 {row.get('planValue') or '-'} "
                         f"/ 괴리 {row.get('gapText') or '-'} / 판정 {row.get('grade')}")
            continue
        got = _area_advice(row)
        if got:
            lines.append(f"- {row.get('label')}: 상권 {row.get('analysisValue') or '-'} / 기획서 {row.get('planValue') or '-'} → {got[0]}")
    if area_comparison is not None and not flagged and not fit:
        lines.append("- 검토 필요한 차이 없음")
    lines += ["", "[5번 개선 제안 (우선순위 순)]"]
    for s in result.llm.suggestions:
        lines.append(f"- [{s.priority}] {s.problem} → {s.action}")
    if not result.llm.suggestions:
        lines.append("- 없음")
    lines += ["", "[잘된 항목 (점수 4 이상)]"]
    for item in strong_items(result):
        lines.append(f"- {ITEM_LABELS[item.item_key]}: {item_score(item.score)}점 / " + " ; ".join(item.strengths[:2]))
    if not strong_items(result):
        lines.append("- 없음")
    lines += ["", "[기획서 원문 일부]"]
    for item in result.llm.items:
        if item.evidence.quote:
            lines.append(f"- {ITEM_LABELS.get(item.item_key, item.item_key)}: {item.evidence.quote}")
    lines.append("</opinion_materials>")
    return "\n".join(lines)


# ─────────────────────────────────────────
# 상권 연결 여부 문장 (연결 O/X 보고서의 최종 의견이 거의 같아 보이지 않게 반드시 한 문장을 넣는다)
# ─────────────────────────────────────────
AREA_ON_SENTENCE = "상권 비교 결과도 함께 반영했어요."
AREA_OFF_SENTENCE = "이 의견은 기획서 내용을 기준으로 정리했어요."


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def dedupe_opinion_sentences(opinion: str) -> str:
    """최종 의견에서 같은 문장이 두 번 나오지 않게 한다. 문단 구조는 그대로 두고, 앞에서 이미 나온 문장만 뺀다."""
    seen: set[str] = set()
    paragraphs = []
    for para in re.split(r"\n\s*\n", (opinion or "").strip()):
        kept = []
        for sentence in _SENTENCE_SPLIT.split(para.strip()):
            key = re.sub(r"\s+", "", sentence)
            if key and key not in seen:
                seen.add(key)
                kept.append(sentence)
        if kept:
            paragraphs.append(" ".join(kept))
    return "\n\n".join(paragraphs)


def add_area_scope_to_opinion(opinion: str, connected: bool) -> str:
    """연결 O: 맨 끝에 "상권 비교 결과도 함께 반영했어요." / 연결 X: 마지막 문단 앞에 기획서 기준 안내(연결을 권하는 말은 쓰지 않는다).
    이미 들어 있으면 다시 넣지 않는다."""
    text = dedupe_opinion_sentences(opinion)
    if not text:
        return text
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if connected:
        if AREA_ON_SENTENCE not in text:
            paragraphs[-1] = f"{paragraphs[-1].rstrip()} {AREA_ON_SENTENCE}"
    elif "기획서 내용을 기준으로 정리했어요" not in text:
        paragraphs.insert(max(len(paragraphs) - 1, 0), AREA_OFF_SENTENCE)
    return "\n\n".join(paragraphs)
