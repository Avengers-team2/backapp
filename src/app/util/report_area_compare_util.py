import re

from app.schema.report_compare_schema import AreaCompareHighlight, AreaCompareRow
from app.util.report_area_indicator_util import _main_customer, _peak_hour   # 상권 쪽 표시값 계산 재사용 (읽기 전용)

# 상세 조건 비교 (group="detail"). 기획서 글에서 값을 규칙(정규식)으로 뽑아 저장된 상권 분석 값과 맞춰 본다.
# 값을 못 만드는 항목은 행을 만들지 않는다 → 화면이 "데이터 없음"으로 채운다.
#  지금 채우는 항목: mainAge · genderShare · peakTime · topWeekday · avgMonthlySales · sameStoreCount · openCloseRate
#  아직 안 채우는 항목: workResident · avgRent · avgTicket · franchiseShare (상권 쪽 값이 저장돼 있지 않음)

MATCH_LIMIT = 20   # ±20% 이내 일치
BIG_LIMIT = 50     # ±50% 초과 큰 차이 (프론트 marketCompare.ts 와 같은 기준)
WEEKDAYS = "월화수목금토일"
CUSTOMER_WORDS = ("타깃", "타겟", "고객", "손님", "연령", "세대")   # 고객 이야기가 있는 줄을 찾는 말


def _lines(text: str, words: tuple[str, ...]) -> list[str]:
    return [ln for ln in text.splitlines() if any(w in ln for w in words)]


def _won_to_man(won) -> int | None:
    try:
        return round(float(won) / 10000)
    except (TypeError, ValueError):
        return None


# ── 주 연령대 ──
def _plan_ages(text: str) -> set[int]:
    ages: set[int] = set()
    for ln in _lines(text, CUSTOMER_WORDS):
        for a, b in re.findall(r"([1-6]0)\s*[~\-–∼～]\s*([1-6]0)\s*대", ln):
            ages |= set(range(int(a), int(b) + 1, 10))
        for a in re.findall(r"([1-6]0)\s*대", ln):
            ages.add(int(a))
        for a, b in re.findall(r"(?<!\d)([1-6])0([1-6])0(?!\d)(?!\s*년)", ln):   # "2030" 같은 붙여 쓴 표기 (연도 제외)
            ages |= {int(a) * 10, int(b) * 10}
    return ages


def _age_row(text: str, detail: dict) -> dict | None:
    main = _main_customer(detail)
    if not main:
        return None
    analysis_ages = {int(n) for n in re.findall(r"\d+", main["value"])}
    if "~" in main["value"] and len(analysis_ages) == 2:
        lo, hi = sorted(analysis_ages)
        analysis_ages = set(range(lo, hi + 1, 10))
    plan_ages = _plan_ages(text)
    plan_value = ", ".join(f"{a}대" for a in sorted(plan_ages)) or None
    if not plan_ages:
        verdict = "MISSING_IN_PLAN"
    else:
        verdict = "MATCH" if plan_ages & analysis_ages else "DIFF"
    return dict(key="mainAge", label="주 연령대", analysis_value=main["value"], analysis_note=main["note"],
                plan_value=plan_value, verdict=verdict)


# ── 성별 ──
def _gender_row(text: str, detail: dict) -> dict | None:
    gender = detail.get("customer_by_gender")
    try:
        female, male = float(gender["여"]), float(gender["남"])
    except (TypeError, KeyError, ValueError):
        return None
    if female + male <= 0:
        return None
    female_pct = round(female / (female + male) * 100)
    lines = " ".join(_lines(text, CUSTOMER_WORDS))
    has_f, has_m = "여성" in lines or "여자" in lines, "남성" in lines or "남자" in lines
    if "남녀" in lines or (has_f and has_m):
        plan_value, verdict = "남녀 모두", "MATCH"
    elif has_f:
        plan_value, verdict = "여성 중심", "MATCH" if female_pct >= 50 else "DIFF"
    elif has_m:
        plan_value, verdict = "남성 중심", "MATCH" if female_pct <= 50 else "DIFF"
    else:
        plan_value, verdict = None, "MISSING_IN_PLAN"
    return dict(key="genderShare", label="성별 매출 비중", analysis_value=f"여성 {female_pct}% · 남성 {100 - female_pct}%",
                analysis_note="남녀 매출 금액 비중", plan_value=plan_value, verdict=verdict)


# ── 피크 시간대 ↔ 영업시간 ──
TIME_RE = re.compile(
    r"(오전|오후|새벽|밤)?\s*(\d{1,2})\s*(?::\s*\d{2}|시)(?:\s*\d{1,2}\s*분)?\s*(?:~|-|–|∼|～|부터|에서)\s*"
    r"(오전|오후|새벽|밤|익일)?\s*(\d{1,2})\s*(?::\s*\d{2}|시)?"
)


def _hour(h: int, ampm: str | None) -> int:
    if ampm in ("오후", "밤") and h < 12:
        return h + 12
    return h


def _plan_hours(text: str) -> tuple[int, int] | None:
    for ln in _lines(text, ("영업", "운영")):
        m = TIME_RE.search(ln)
        if not m:
            continue
        start = _hour(int(m.group(2)), m.group(1))
        end = _hour(int(m.group(4)), m.group(3))
        if end <= start:
            end += 24   # 자정 넘김 (예: 11~02시)
        return start, end
    return None


def _peak_row(text: str, detail: dict) -> dict | None:
    peak = _peak_hour(detail)
    if not peak:
        return None
    ps, pe = (int(n) for n in re.findall(r"\d+", peak["value"])[:2])
    hours = _plan_hours(text)
    if hours is None:
        plan_value, verdict = None, "MISSING_IN_PLAN"
    else:
        plan_value = f"{hours[0]}~{hours[1] % 24 or 24}시 영업"
        verdict = "MATCH" if hours[0] <= ps and pe <= hours[1] else "DIFF"
    return dict(key="peakTime", label="피크 시간대", analysis_value=peak["value"], analysis_note=peak["note"],
                plan_value=plan_value, verdict=verdict)


# ── 매출 높은 요일 ↔ 휴무일 ──
def _top_weekday(detail: dict) -> str | None:
    vals = {}
    for k, v in (detail.get("sales_by_weekday") or {}).items():
        try:
            if float(v) > 0:
                vals[k] = float(v)
        except (TypeError, ValueError):
            pass
    return max(vals, key=vals.get) if vals else None


def _plan_closed_days(text: str) -> tuple[set[str], str] | None:
    for ln in _lines(text, ("휴무", "휴업", "쉬는", "쉽니다", "무휴")):
        if "무휴" in ln:
            return set(), "연중무휴"
        days = set(re.findall(rf"([{WEEKDAYS}])\s*요일", ln))
        if "주말" in ln:
            days |= {"토", "일"}
        if days:
            return days, "휴무: " + "·".join(d + "요일" for d in sorted(days, key=WEEKDAYS.index))
    return None


def _weekday_row(text: str, detail: dict) -> dict | None:
    top = _top_weekday(detail)
    if not top:
        return None
    closed = _plan_closed_days(text)
    if closed is None:
        plan_value, verdict = None, "MISSING_IN_PLAN"
    else:
        plan_value, verdict = closed[1], "DIFF" if top in closed[0] else "MATCH"
    return dict(key="topWeekday", label="매출 높은 요일", analysis_value=f"{top}요일", analysis_note="요일별 매출 금액 1위",
                plan_value=plan_value, verdict=verdict)


# ── 숫자 항목 공통 ──
def _number_row(key: str, label: str, analysis_n: float | None, plan_n: float | None, unit: str, note: str | None) -> dict | None:
    if analysis_n is None:
        return None
    row = dict(key=key, label=label, analysis_value=f"{analysis_n:,.0f}{unit}", analysis_note=note,
               analysis_number=float(analysis_n), unit=unit)
    if plan_n is None:
        return {**row, "plan_value": None, "verdict": "MISSING_IN_PLAN"}
    rate = None if analysis_n == 0 else (plan_n - analysis_n) / abs(analysis_n) * 100
    if rate is None:
        verdict = "MATCH" if plan_n == 0 else "BIG_DIFF"
    else:
        verdict = "MATCH" if abs(rate) <= MATCH_LIMIT else ("DIFF" if abs(rate) <= BIG_LIMIT else "BIG_DIFF")
    return {**row, "plan_value": f"{plan_n:,.0f}{unit}", "plan_number": float(plan_n), "diff_rate": rate, "verdict": verdict}


# ── 월매출 ──
SALES_LINE_WORDS = ("예상 매출", "예상매출", "월 매출", "월매출", "매출 합계", "매출 총")
MAN_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*만\s*원")


def _plan_monthly_sales(text: str) -> int | None:
    for ln in _lines(text, SALES_LINE_WORDS):
        nums = [float(n.replace(",", "")) for n in MAN_RE.findall(ln)]
        if nums:
            return round(max(nums))   # 한 줄에 여러 개면(예: 산식 + 결과) 가장 큰 값이 월 합계
    return None


def _sales_row(text: str, analysis) -> dict | None:
    man = _won_to_man(getattr(analysis, "analysis_predicted_sales", None))
    quarter = getattr(analysis, "analysis_predict_quarter", None)
    return _number_row("avgMonthlySales", "동일 업종 평균 월매출", man, _plan_monthly_sales(text), "만 원",
                       f"{quarter} 예측 월매출" if quarter else "예측 월매출")


# ── 동종 점포 수 ──
STORE_RE = re.compile(r"(?:동종|경쟁|같은\s*업종|유사)[^\n\d]{0,15}?(\d{1,4})\s*(?:개|곳|군데|점포)")


def _store_row(text: str, detail: dict) -> dict | None:
    try:
        stores = float(detail.get("store_count"))
    except (TypeError, ValueError):
        return None
    m = STORE_RE.search(text)
    return _number_row("sameStoreCount", "반경 내 동종 점포 수", stores, float(m.group(1)) if m else None, "곳", "같은 업종 점포 수")


# ── 개업 · 폐업 ──
def _open_close_row(text: str, detail: dict) -> dict | None:
    trend = detail.get("open_close_trend") or []
    if not trend:
        return None
    last = trend[-1]
    if last.get("open") is None or last.get("close") is None:
        return None
    risk_lines = _lines(text, ("폐업", "리스크", "위험"))
    return dict(key="openCloseRate", label="개업 · 폐업률",
                analysis_value=f"개업 {int(last['open'])}곳 · 폐업 {int(last['close'])}곳",
                analysis_note=f"{last.get('quarter', '최근 분기')} 기준",
                plan_value="리스크 대응 언급" if risk_lines else None,
                plan_note=risk_lines[0].strip()[:60] if risk_lines else None,
                verdict="MATCH" if risk_lines else "MISSING_IN_PLAN")


def build_detail_comparison(
    plan_text: str, analysis, analysis_input
) -> tuple[list[AreaCompareRow], list[AreaCompareHighlight], dict | None]:
    """기획서 글 vs 저장된 상권 분석(analysis_result_detail)을 비교한 상세 조건 행(group="detail")을 만든다.

    입력
      plan_text       : 기획서에서 뽑은 전체 글
      analysis        : app.model.analysis_model.Analysis (예상 매출, analysis_result_detail JSON)
      analysis_input  : app.model.analysis_input.AnalysisInput (지금은 쓰지 않음)

    돌려주는 값 (순서대로)
      1) list[AreaCompareRow]       group="detail" 행. 값을 못 만든 항목은 빠진다 (화면이 "데이터 없음"으로 채움)
      2) list[AreaCompareHighlight] '확인해 볼 차이' 카드들 (화면이 행으로 직접 만들어서 지금은 빈 목록)
      3) dict | None                종합 인사이트 (지금은 None)
    """
    # PDF에서 읽은 글은 단어 사이가 탭일 수 있어서 공백 하나로 맞춘다 ("월\t예상\t매출" → "월 예상 매출")
    plan_text = re.sub(r"[ \t\u00a0]+", " ", plan_text or "")

    detail = getattr(analysis, "analysis_result_detail", None)
    detail = detail if isinstance(detail, dict) else {}
    # 저장된 값은 {"점수": …, "analysis_result_detail": {customer_by_age, store_count, …}} 처럼 한 겹 더 안쪽에 있다
    inner = detail.get("analysis_result_detail")
    if isinstance(inner, dict):
        detail = {**detail, **inner}

    builders = (
        lambda: _age_row(plan_text, detail),
        lambda: _gender_row(plan_text, detail),
        lambda: _peak_row(plan_text, detail),
        lambda: _weekday_row(plan_text, detail),
        lambda: _sales_row(plan_text, analysis),
        lambda: _store_row(plan_text, detail),
        lambda: _open_close_row(plan_text, detail),
    )
    rows: list[AreaCompareRow] = []
    for build in builders:
        try:
            r = build()
            if r:
                verdict = r["verdict"]
                result = "MISSING" if verdict == "MISSING_IN_PLAN" else ("MATCH" if verdict == "MATCH" else "DIFF")   # 옛 필드(result)도 함께 채운다
                diff_rate = r.get("diff_rate")
                rows.append(AreaCompareRow(
                    group="detail", result=result,
                    diff_text=None if diff_rate is None else f"{round(diff_rate):+d}%",
                    **r,
                ))
        except Exception:
            continue   # 한 항목이 실패해도 나머지는 계속 (전체 검토는 영향 없음)
    return rows, [], None
