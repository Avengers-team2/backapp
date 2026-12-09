import re

from app.schema.report_compare_schema import AreaCompareHighlight, AreaCompareRow
from app.util.report_finance_fit_util import quote_josa   # 인용문 뒤 이라고/라고
from app.util.report_plan_section_util import mapped_check   # 근거 점검: 섹션 매핑 설정
from app.util.report_area_indicator_util import _main_customer, _peak_hour   # 상권 쪽 표시값 계산 재사용 (읽기 전용)

# 상세 조건 비교 (group="detail"). 기획서 글에서 값을 규칙(정규식)으로 뽑아 저장된 상권 분석 값과 맞춰 본다.
# 값을 못 만드는 항목은 행을 만들지 않는다 → 화면이 "데이터 없음"으로 채운다.
#  지금 채우는 항목: mainAge · genderShare · peakTime · topWeekday · avgMonthlySales · sameStoreCount · openCloseRate
#  아직 안 채우는 항목: workResident · franchiseShare (상권 쪽 값이 저장돼 있지 않음)
#  avgRent · avgTicket 은 상권 값 없이 기획서 근거만 점검하는 행 (verdict NO_DATA)

# ── 적합성 판정 (2026-12-04, 문체 가이드 8장 기준) ──
# 판정 값 → 화면 표시: MATCH=적합 / DIFF=검토 필요 / BIG_DIFF=검토 필요(진한 색) / MISSING_IN_PLAN·NO_DATA=확인 불가
# 숫자 항목은 '평균과 비슷한가'가 아니라 '기획서 가정이 상권에서 성립하는가'로 본다.
#  - 방향을 본다: 매출을 평균보다 낮게(보수적으로) 잡은 것은 적합, 높게 잡은 것만 근거가 필요하다.
#  - 기준선은 예전 ±20% · ±50% 를 배수로 옮긴 1.2배 · 1.5배 (프론트 marketCompare.ts 와 같은 기준)
FIT_LIMIT = 1.2    # 이 배수까지는 적합
BIG_LIMIT = 1.5    # 이 배수를 넘으면 검토 필요(진한 색)
SMALL_SAMPLE = 5   # 상권 점포 수가 이보다 적으면 '참고용' 표시 (가이드 4-2 · 8장 표본 부족)

# 항목별 규칙: ratio = 기획서 값 ÷ 상권 값
#  high_only : 높게 잡았을 때만 검토 필요 (예상 매출 · 임대료)
#  low_only  : 낮게 잡았을 때만 검토 필요 (동종 점포 수: 경쟁을 덜 본 경우)
#  both      : 위아래 모두 벗어나면 검토 필요 (객단가)
NUMBER_RULES = {
    "avgMonthlySales": "high_only",
    "avgRent": "high_only",
    "avgTicket": "both",
    "sameStoreCount": "low_only",
}

def _fit_verdict(key: str, ratio: float) -> str:
    rule = NUMBER_RULES.get(key, "both")
    if key == "avgRent" and ratio < 0.5:
        return "DIFF"   # 임대료를 평균의 절반 아래로 잡으면 시세 확인이 필요하다
    over = ratio if rule in ("high_only", "both") else 0.0              # 높게 잡은 정도
    under = (1 / ratio if ratio > 0 else float("inf")) if rule in ("low_only", "both") else 0.0   # 낮게 잡은 정도
    worst = max(over, under)
    if worst <= FIT_LIMIT:
        return "MATCH"
    return "DIFF" if worst <= BIG_LIMIT else "BIG_DIFF"
def format_quarter(value) -> str | None:
    """"20261"·"2026Q1"·"2026-1" 같은 분기 표기를 "2026년 1분기"로. 읽을 수 없으면 원문 그대로, 비었으면 None."""
    text = str(value).strip() if value not in (None, "") else ""
    if not text:
        return None
    m = re.fullmatch(r"(\d{4})\s*[-_./ ]?\s*[Qq]?\s*([1-4])\s*(?:분기|Q|q)?", text)
    return f"{m.group(1)}년 {m.group(2)}분기" if m else text


WEEKDAYS = "월화수목금토일"
CUSTOMER_WORDS = ("타깃", "타겟", "고객", "손님", "연령", "세대")   # 고객 이야기가 있는 줄을 찾는 말

def _clip(line: str | None) -> str | None:
    line = (line or "").strip()
    if not line:
        return None
    if len(line) <= 60:
        return line
    for m in re.finditer(r"[.!?](?!\d)", line[:80]):   # 80자 안의 문장 끝(. ! ?)이면 거기까지
        if m.end() >= 10:
            return line[:m.end()]
    # 표 칸을 이어 붙인 글은 마침표가 없다 → 닫는 괄호·쉼표처럼 말이 끝나는 자리에서 자른다 (낱말 중간에서 자르지 않음)
    for pattern in (r"\)(?=\s)", r"[,，](?=\s)"):
        ends = [m.end() for m in re.finditer(pattern, line[:75]) if m.end() >= 15]
        if ends:
            return line[:ends[-1]].rstrip(" ,，") + " …"
    cut = line.rfind(" ", 0, 61)   # 없으면 60자 근처 띄어쓰기에서 (원문 단어는 그대로)
    if cut <= 0:
        cut = line.find(" ", 60)
    return (line[:cut].rstrip() + " …") if cut > 0 else line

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
    quote = next((ln for ln in _lines(text, CUSTOMER_WORDS) if re.search(r"[1-6]0\s*대|[1-6]0[1-6]0", ln)), None)
    return dict(key="mainAge", label="주 연령대", analysis_value=main["value"], analysis_note=main["note"],
                plan_value=plan_value, verdict=verdict, plan_quote=_clip(quote))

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
    quote = next(iter(_lines(text, ("휴무", "휴업", "쉬는", "쉽니다", "무휴"))), None) if closed else None
    return dict(key="topWeekday", label="매출 높은 요일", analysis_value=f"{top}요일", analysis_note="요일별 매출 금액 1위",
                plan_value=plan_value, verdict=verdict, plan_quote=_clip(quote))

# ── 숫자 항목 공통 ──
def _number_row(key: str, label: str, analysis_n: float | None, plan_n: float | None, unit: str, note: str | None,
                quote: str | None = None) -> dict | None:
    if analysis_n is None:
        return None
    row = dict(key=key, label=label, analysis_value=f"{analysis_n:,.0f}{unit}", analysis_note=note,
               analysis_number=float(analysis_n), unit=unit, plan_quote=_clip(quote))
    if plan_n is None:
        return {**row, "plan_value": None, "verdict": "MISSING_IN_PLAN"}
    rate = None if analysis_n == 0 else (plan_n - analysis_n) / abs(analysis_n) * 100
    if rate is None:
        verdict = "MATCH" if plan_n == 0 else "BIG_DIFF"
    else:
        verdict = _fit_verdict(key, plan_n / analysis_n)
    return {**row, "plan_value": f"{plan_n:,.0f}{unit}", "plan_number": float(plan_n), "diff_rate": rate, "verdict": verdict}

# ── 월매출 ──
SALES_LINE_WORDS = ("예상 매출", "예상매출", "월 매출", "월매출", "매출 합계", "매출 총")
MAN_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*만\s*원")

def _plan_monthly_sales(text: str) -> tuple[int, str] | None:
    for ln in _lines(text, SALES_LINE_WORDS):
        nums = [float(n.replace(",", "")) for n in MAN_RE.findall(ln)]
        if nums:
            return round(max(nums)), ln   # 한 줄에 여러 개면(예: 산식 + 결과) 가장 큰 값이 월 합계
    return None

def _sales_row(text: str, analysis, detail: dict | None = None) -> dict | None:
    """동일 업종 평균 월매출.
    상권 쪽 값(analysis_predicted_sales)은 '이 상권·업종 전체 점포의 다음 3개월 예측 합계'다 (분석 엔진 area_sum, 분기 합계).
    그대로 기획서의 월 예상 매출(점포 1곳)과 비교하면 수십 배 차이가 나도 '적합'이 되므로
    '3개월 합계 ÷ 3개월 ÷ 점포 수'로 점포당 월평균을 만들어 비교한다. 점포 수를 모르면 판정하지 않고 참고용(확인 불가)으로 둔다."""
    total_man = _won_to_man(getattr(analysis, "analysis_predicted_sales", None))
    quarter = format_quarter(getattr(analysis, "analysis_predict_quarter", None))
    try:
        stores = int(float((detail or {}).get("store_count")))
    except (TypeError, ValueError):
        stores = None
    found = _plan_monthly_sales(text)
    plan_n, quote = (found[0], found[1]) if found else (None, None)
    when = f"{quarter} 예측" if quarter else "예측"
    if total_man is None:
        return None
    if not stores or stores <= 0:
        # 점포 수를 몰라 점포당 값을 만들 수 없다 → 구역 합계만 알려 주고 판정은 하지 않는다 (참고용)
        return dict(key="avgMonthlySales", label="동일 업종 평균 월매출", analysis_value="점포 1곳 기준 값 없음",
                    analysis_note=f"{when} · 구역 전체 3개월 합계 {total_man:,}만 원이라 점포 1곳과 바로 비교할 수 없어 참고용",
                    plan_value=f"{plan_n:,}만 원" if plan_n is not None else None, plan_quote=_clip(quote),
                    verdict="NO_DATA" if plan_n is not None else "MISSING_IN_PLAN")
    per_store = round(total_man / 3 / stores)
    note = f"{when} · 점포당 월평균(구역 3개월 합계 {total_man:,}만 원 ÷ 3개월 ÷ 점포 {stores}곳) · 참고용"
    if stores < SMALL_SAMPLE:
        note += f" · 점포 {stores}곳 기준이어서 표본 부족"
    row = _number_row("avgMonthlySales", "동일 업종 평균 월매출", per_store, plan_n, "만 원", note, quote=quote)
    # 예측 합계는 사용자가 고른 조건(요일·시간·성별·연령) 기준이라 점포 수와 범위가 완전히 같다고 단정할 수 없다.
    # 그래서 크게 차이가 나도 '검토 필요(진한 색)'까지는 올리지 않고 '검토 필요'로 두며, 참고용임을 note 에 적는다.
    if row and row.get("verdict") == "BIG_DIFF":
        row["verdict"] = "DIFF"
    return row


# ── 동종 점포 수 ──
STORE_RE = re.compile(r"(?:동종|경쟁|같은\s*업종|유사)[^\n\d]{0,15}?(\d{1,4})\s*(?:개|곳|군데|점포)")

def _store_row(text: str, detail: dict) -> dict | None:
    try:
        stores = float(detail.get("store_count"))
    except (TypeError, ValueError):
        return None
    m = STORE_RE.search(text)
    quote = None
    if m:
        all_lines = text.split("\n")
        idx = text.count("\n", 0, m.start())
        quote = all_lines[idx]
        _CTX["sameStoreCount"] = "\n".join(all_lines[max(0, idx - 1): idx + 2])   # 같은 줄 + 앞뒤 줄
    return _number_row("sameStoreCount", "반경 내 동종 점포 수", stores, float(m.group(1)) if m else None, "곳", "같은 업종 점포 수",
                       quote=quote)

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
                analysis_note=f"{format_quarter(last.get('quarter')) or '최근 분기'} 기준",
                plan_value="리스크 대응 언급" if risk_lines else None,
                plan_note=risk_lines[0].strip()[:60] if risk_lines else None,
                plan_quote=_clip(risk_lines[0]) if risk_lines else None,
                verdict="MATCH" if risk_lines else "MISSING_IN_PLAN")

# ── 근거 점검 (2026-12-04) ──
# 숫자 위치가 맞아도 산출 근거가 빠졌으면 '검토 필요(DIFF)'. 기획서 전체 글에서 정규식으로 근거를 찾는다.
# BASIS_RULES[key] = [(빠졌을 때 쓰는 이름, 검사 함수(text) → 있으면 True, 수정 요청 문구('적' 앞까지)), ...]
_CTX: dict[str, str] = {}   # 항목별로 근거를 찾을 글 범위를 좁혀야 할 때 (동종 점포 수: 일치한 줄 앞뒤). build 때마다 비운다.

def _has(pattern: str, flags: int = 0):
    return lambda t: re.search(pattern, t, flags) is not None

def _lunch_dinner_split(t: str) -> bool:
    def prices(word: str) -> set[str]:   # '점심 … 9,000원' 처럼 낱말 바로 뒤의 금액 (한 줄에 점심·저녁이 같이 있어도 구분)
        return set(re.findall(rf"{word}[^\n,;·/]{{0,20}}?([\d,]{{3,}})\s*원", t))
    lunch, dinner = prices("점심"), prices("저녁")
    return bool(lunch and dinner and lunch != dinner)   # 점심·저녁에 서로 다른 객단가

def _store_source(t: str) -> bool:
    return re.search(r"기준|조사|출처|\d{4}년|\d{1,2}월", _CTX.get("sameStoreCount", t)) is not None

BASIS_RULES: dict[str, list[tuple[str, object, str]]] = {
    "avgMonthlySales": [
        ("좌석 수·회전율", _has(r"좌석|석\b|회전|가동률"), "좌석 수 × 회전율 × 가동률로 방문객을 계산해"),
        ("점심·저녁 객단가 구분", _lunch_dinner_split, "점심과 저녁 객단가를 나눠"),
        ("부가세 기준", _has(r"부가세|부가가치세|VAT|공급가액"), "매출이 부가세 포함인지 제외인지"),
        ("평일·토요일 예상 방문객 구분", lambda t: bool(re.search(r"평일[^\n]*\d\s*명", t) and re.search(r"토요일[^\n]*명", t)),
         "예상 방문객을 평일과 토요일로 나눠서 가정해"),
    ],
    "sameStoreCount": [
        ("점포 수 출처·조사일", _store_source, "점포 수의 출처와 조사 시점을"),
    ],
    "mainAge": [
        ("직장 인구·수요 조사 수치", _has(r"직장\s*인구.*\d|수요\s*조사"), "직장 인구나 수요 조사 수치를"),
    ],
    "topWeekday": [
        ("휴무일 기준", lambda t: _plan_closed_days(t) is not None, "휴무일과 그 기준을"),
        ("토요일 예상 방문객", _has(r"토요일[^\n]*\d\s*명"), "토요일 예상 방문객을 따로 가정해"),
    ],
    "openCloseRate": [
        ("조치 시작 기준 수치", _has(r"\d+\s*개월\s*연속|만\s*원\s*미만|철수|축소 기준"), "철수나 축소를 시작하는 기준 수치를"),
    ],
    "avgRent": [
        ("면적", _has(r"\d\s*(?:㎡|m2|m²|평)"), "임차 면적을"),
        ("층", _has(r"\d\s*층|지하|\bB\d"), "점포가 있는 층을"),
        ("계약 기간", _has(r"계약\s*기간|계약[^\n]{0,10}\d+\s*년|\d+\s*년\s*계약"), "계약 기간을"),
        ("인상 조건", _has(r"인상|상승률|증액"), "임대료 인상 조건을"),
    ],
    "avgTicket": [
        ("가격 조사 근거", _has(r"조사|직접|출처|평균\s*[\d,]+\s*원"), "객단가를 정한 가격 조사 내용을"),
    ],
}
BASIS_RULES["sameStoreCount"] += BASIS_RULES.pop("openCloseRate")   # 경쟁·개폐업 행 하나로 합침 (2026-12)
# fix 둘째 문장에서 '무엇을 확인하지 못했는지'
BASIS_PURPOSE = {
    "avgMonthlySales": "예상 매출의 산출 근거", "sameStoreCount": "경쟁·폐업 대응의 근거", "mainAge": "주 연령대의 근거",
    "topWeekday": "요일별 운영 계획의 근거", "openCloseRate": "폐업 대응 기준", "avgRent": "임대료 조건", "avgTicket": "객단가의 근거",
}
# 기획서에서 상권 값 없이 점검만 하는 항목 (상권 쪽 값이 저장돼 있지 않아 verdict 는 NO_DATA)
PLAN_ONLY = {"avgRent": ("임대료", ("임대료", "월세", "임차료"), "만 원"), "avgTicket": ("객단가", ("객단가",), "원")}

def _josa(word: str, with_batchim: str, without: str) -> str:
    last = word.strip()[-1:]
    if "가" <= last <= "힣":
        return word + (with_batchim if (ord(last) - 0xAC00) % 28 else without)
    return word + with_batchim

def _plan_only_row(key: str, text: str) -> dict:
    label, words, unit = PLAN_ONLY[key]
    quote = value = None
    for ln in _lines(text, words):
        nums = (MAN_RE if unit == "만 원" else re.compile(r"([\d,]+)\s*원")).findall(ln)
        if nums:
            quote, value = ln, (f"{nums[0]}{unit}" if unit == "원" else f"{nums[0]} {unit}")
            break
    return dict(key=key, label=label, analysis_value="", analysis_note="상권 데이터에 값이 없어 기획서 근거만 점검",
                plan_value=value, plan_quote=_clip(quote), verdict="NO_DATA" if value else "MISSING_IN_PLAN")

def _fix_text(r: dict, missing: list[str], asks: list[str], checked: dict | None = None) -> str:
    # 기획서 원문 인용은 표의 '원문:' 줄에 이미 있으므로 여기서는 되풀이하지 않는다
    if r.get("fix"):
        first = ""   # 값 비교로 이미 만든 수정 방법이 있으면 상권 값 안내를 되풀이하지 않는다
    elif r.get("verdict") == "NO_DATA":
        first = f"상권 데이터의 {_josa(r['label'], '은', '는')} 보유한 데이터로 확인할 수 없습니다."
    elif r.get("analysis_number") is not None:
        first = f"상권 데이터의 값은 {r['analysis_value']}입니다."
    else:
        first = ""
    names = ", ".join(missing[:-1] + [_josa(missing[-1], "이", "가")]) if len(missing) > 1 else _josa(missing[0], "이", "가")
    # 어디를 확인했는지 같이 보여 준다 ("3-2, 2-3 확인 결과 없음")
    places = list(dict.fromkeys(w for n in missing for w in (checked or {}).get(n, "").split(", ") if w))
    if len(places) > 1 and "기획서 전체" in places:
        places.remove("기획서 전체")   # 섹션을 확인한 항목이 하나라도 있으면 그 섹션 이름만 보여 준다
    where = f" ({', '.join(places)} 확인 결과 없음)" if places else ""
    second = f"{names} 없어 {_josa(BASIS_PURPOSE.get(r['key'], '판단 근거'), '을', '를')} 확인하지 못했습니다.{where}"
    soft = r.get("verdict") == "MATCH"   # 숫자는 맞고 근거만 빠진 경우는 '보완하면 좋은 점' 톤
    tail = "어 두면 더 좋아요." if soft else "어 주세요."
    third = ("고, ".join(a + " 적" for a in asks) + tail) if len(asks) <= 2 else ("빠진 항목을 기획서에 적어 두면 더 좋아요." if soft else "빠진 항목을 기획서에 적어 주세요.")
    return " ".join(p for p in (first, second, third) if p)

def _apply_basis(r: dict, text: str) -> dict:
    rules = BASIS_RULES.get(r["key"])
    if not rules or r["verdict"] == "MISSING_IN_PLAN":
        return r
    failed, checked = [], {}
    for n, check, a in rules:
        if check(text):
            continue
        found, where = mapped_check(n, text)   # 기존 규칙이 못 찾아도, 매핑된 섹션(표 포함)을 읽고 나서야 '없음'으로 본다
        if found:
            continue
        failed.append((n, a))
        checked[n] = where or "기획서 전체"
    if not failed:
        return r
    missing = [n for n, _ in failed]
    fix = _fix_text(r, missing, [a for _, a in failed], checked)
    if r.get("fix"):   # 값 비교로 이미 만든 수정 방법이 있으면 근거 보완 문장을 뒤에 덧붙인다
        fix = f"{r['fix']} {fix}"
    r = {**r, "basis_missing": missing, "fix": fix}
    return r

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
        lambda: _sales_row(plan_text, analysis, detail),
        lambda: _store_row(plan_text, detail),
        lambda: _open_close_row(plan_text, detail),
        lambda: _plan_only_row("avgRent", plan_text),
        lambda: _plan_only_row("avgTicket", plan_text),
    )
    _CTX.clear()
    rows: list[AreaCompareRow] = []
    for build in builders:
        try:
            r = build()
            if r:
                r = _apply_basis(r, plan_text)
                verdict = r["verdict"]
                result = "MISSING" if verdict in ("MISSING_IN_PLAN", "NO_DATA") else ("MATCH" if verdict == "MATCH" else "DIFF")   # 옛 필드(result)도 함께 채운다
                diff_rate = r.get("diff_rate")
                rows.append(AreaCompareRow(
                    group="detail", result=result,
                    diff_text=None if diff_rate is None else f"{round(diff_rate):+d}%",
                    **r,
                ))
        except Exception:
            continue   # 한 항목이 실패해도 나머지는 계속 (전체 검토는 영향 없음)
    return rows, [], None



# ── 개선 제안에 합칠 상권 보완점 (상권을 연결했을 때만 쓴다) ──
# 상권 비교 행 중 차이가 있는 행을 먼저, 그다음 근거가 빠진 행을 아래 순서로 최대 limit 개 '보통' 우선순위 제안으로 만든다.
AREA_SUGGESTION_ORDER = ["sameStoreCount", "mainAge", "openCloseRate", "topWeekday", "avgMonthlySales"]
AREA_TAG = "[상권] "
_ASK_BY_NAME = {name: ask for rules in BASIS_RULES.values() for name, _, ask in rules}


GRADE_RANK = {"적합": 0, "보완": 1, "검토 필요": 2, "최우선": 3}


def _gap_size(r: dict) -> float:
    """괴리 크기 (정렬용): 매출은 기획서가 상권보다 얼마나 큰지(%), 나머지는 0."""
    try:
        return abs(float(r.get("diffRate") or 0))
    except (TypeError, ValueError):
        return 0.0


def build_area_suggestions(rows: list[dict], limit: int = 4, recalc: dict | None = None) -> list[dict]:
    """상권 비교 행(areaComparison.rows, camelCase dict) → [{priority, problem, action}].
    검토 필요 이상은 '높음', 보완·근거 보완은 '보통'. 판정이 높은 것·괴리가 큰 것부터. 매출 행에는 상권 평균 기준 재산정 결과를 넣는다."""
    order = {key: i for i, key in enumerate(AREA_SUGGESTION_ORDER + ["peakTime", "citedStat"])}
    graded, missing_rows = [], []
    for r in rows or []:
        grade, key = r.get("grade"), r.get("key")
        is_diff = r.get("group") == "required" and r.get("result") == "DIFF"
        if grade in ("보완", "검토 필요", "최우선") and r.get("planValue"):
            graded.append(r)
        elif is_diff and r.get("analysisValue") and r.get("planValue"):
            graded.append({**r, "grade": "검토 필요"})
        elif r.get("basisMissing"):
            missing_rows.append(r)
    graded.sort(key=lambda r: (-GRADE_RANK[r["grade"]], -_gap_size(r), order.get(r.get("key"), 99)))
    missing_rows.sort(key=lambda r: order.get(r.get("key"), 99))

    out = []
    for r in graded + missing_rows:
        label, a, p, gap = r.get("label") or "", r.get("analysisValue") or "", r.get("planValue") or "", r.get("gapText") or ""
        grade = r.get("grade")
        if r in graded:
            priority = "높음" if grade in ("검토 필요", "최우선") else "보통"
            if r.get("key") == "avgMonthlySales":
                problem = f"{AREA_TAG}예상 매출이 상권 점포당 평균의 {gap.split(' (')[0]} (기획서 {p} / 상권 {a})"
                if recalc:
                    action = (f"상권 평균 {recalc.get('salesText')} 기준 재산정 시 {recalc.get('summary')}예요. 매출 가정을 낮추거나, "
                              "평균보다 높게 잡는 근거(좌석 수·회전율·객단가)를 적어 주세요.")
                else:
                    action = r.get("fix") or "좌석 수 × 회전율 × 객단가 × 영업일로 매출을 풀어 쓰고, 상권 평균보다 높게 잡은 이유를 적어 주세요."
            elif r.get("key") == "citedStat" or (r.get("key") == "sameStoreCount" and "인용값 불일치" in gap):   # 인용값이 틀린 경우는 경쟁·개폐업 행 하나에 합쳐 있다
                problem = f"{AREA_TAG}기획서가 인용한 상권 수치 갱신 필요 (기획서 {p} / 상권 {a})"
                action = r.get("fix") or "인용한 상권 수치를 현재 값으로 고쳐 적어 주세요."
            else:
                tail = f" ({gap})" if gap else ""
                problem = f"{AREA_TAG}{_josa(label, '이', '가')} 상권 분석과 다름{tail} (기획서 {p} / 상권 {a})"
                action = r.get("fix") or "차이가 나는 이유를 한 줄로 적거나, 기획서 내용을 상권 분석 값에 맞춰 보세요."
        else:
            priority = "보통"
            names = " · ".join((r.get("basisMissing") or [])[:2])
            problem = f"{AREA_TAG}{_josa(names, '이', '가')} 없음 ({label})"
            asks = [_ASK_BY_NAME[n] for n in (r.get("basisMissing") or []) if n in _ASK_BY_NAME]
            action = ("고, ".join(a + " 적" for a in asks) + "어 두세요.") if 0 < len(asks) <= 2 else "빠진 항목을 기획서에 적어 두세요."
        out.append(dict(priority=priority, problem=problem, action=action))
        if len(out) >= limit:
            break
    return out
