import logging
import re

from app.util import report_area_metrics_util as M
from app.schema.report_compare_schema import AreaCompareRow, AreaComparison, AreaFit, AreaRecalc
from app.util.report_area_compare_util import _apply_basis, _clip, _plan_monthly_sales, format_quarter
from app.util.report_area_source_util import AreaStat, load_area_stat
from app.util.report_area_util import ensure_log_output
from app.util.report_finance_util import VARIABLE_COST_PATTERN
from app.util.report_plan_section_util import find_sections, sections_label, sections_text

# 상권 비교 행 만들기 (docs/area-report-prompt.md 3단계 "비교 판정 규칙").
#  행마다: 상권 값(기준 표기) · 기획서 값(섹션 표기) · 괴리 크기 · 판정 · 한 줄 수정 방법 · 계산식(입력값 + 수식 + 결과)
#  상권 값이 없는 선택 항목은 행을 만들지 않는다. 기획서에 없는 항목은 "기획서에 없음"(MISSING_IN_PLAN) 행으로 남긴다.
#  모든 계산은 report_area_metrics_util 의 함수로 하고, 여기서는 기획서 글을 읽어 입력값을 넘기고 문장을 만든다.

log = ensure_log_output(logging.getLogger("report_area_rows"))
WEEKDAYS = "월화수목금토일"
DAY_NAMES = {d: d + "요일" for d in WEEKDAYS}
BASIS_SALES, BASIS_TRAFFIC = "매출 기준", "유동인구 기준"
AGE_LABEL = {"10": "10대", "20": "20대", "30": "30대", "40": "40대", "50": "50대", "60_이상": "60대 이상"}
AGE_DECADE = {"10": 10, "20": 20, "30": 30, "40": 40, "50": 50, "60_이상": 60}


def _row(key, label, analysis_value, grade, *, analysis_note=None, plan_value=None, plan_section=None, plan_quote=None,
         basis=None, formula=None, gap_text=None, fix=None, analysis_number=None, plan_number=None, unit=None, diff_rate=None, flags=None) -> dict:
    verdict = "MISSING_IN_PLAN" if grade is None else M.GRADE_TO_VERDICT[grade]
    return dict(key=key, label=label, analysis_value=analysis_value, analysis_note=analysis_note, plan_value=plan_value,
                plan_section=plan_section, plan_quote=_clip(plan_quote), basis=basis, formula=formula, gap_text=gap_text, fix=fix,
                grade=grade, verdict=verdict, analysis_number=analysis_number, plan_number=plan_number, unit=unit, diff_rate=diff_rate, flags=flags or [])


def _age_range(ages: list[int]) -> str:
    return f"{ages[0]}~{ages[-1]}대" if len(ages) > 1 else f"{ages[0]}대"


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


def _signed_man(won: float) -> str:
    man = round(won / 10000)
    return f"{man:,}만 원" if man >= 0 else f"-{abs(man):,}만 원"


# ── 기획서 읽기 ──
def _customer_segments(text: str) -> tuple[list[dict], str | None]:
    """2-1 고객 유형표 → [{line, ages, weight}], 섹션 표기. 줄 끝의 'N%'를 예상 비중으로 읽는다."""
    secs = find_sections(text, r"고객|타깃|타겟")
    segs = []
    for ln in sections_text(secs).split("\n"):
        m = re.search(r"(\d{1,3})\s*%\s*$", ln.strip())
        if m:
            segs.append(dict(line=ln.strip(), ages=M.expand_ages(ln), weight=float(m.group(1))))
    return segs, sections_label(secs)


def _closed_days(text: str) -> tuple[set[str], str, str | None] | None:
    """휴무 요일. 영업·운영 섹션을 먼저, 없으면 기획서 전체에서 '월요일 휴무' / '휴무일은 월요일' 꼴만 읽는다.
    (다른 말 속의 요일, 예: '로스팅은 월요일과 수요일'은 휴무일로 읽지 않는다)"""
    day = rf"[{WEEKDAYS}]\s*요일"
    before = re.compile(rf"((?:{day}\s*(?:과|와|및|·|,)?\s*)+)\s*(?:은\s*|는\s*)?(?:정기\s*)?휴(?:무|업)")
    after = re.compile(rf"휴(?:무|업)(?:일)?\s*(?:은|는|인|:|：)?\s*((?:{day}\s*(?:과|와|및|·|,)?\s*)+)")
    scoped = find_sections(text, r"영업|운영")
    for body, sec in [(sc["body"], sc["num"]) for sc in scoped] + [(text, None)]:
        for ln in body.split("\n"):
            if "무휴" in ln:
                return set(), "연중무휴", sec
            for pat in (before, after):
                m = pat.search(ln)
                if m:
                    days = set(re.findall(rf"([{WEEKDAYS}])\s*요일", m.group(1)))
                    if days:
                        return days, "휴무: " + "·".join(DAY_NAMES[d] for d in sorted(days, key=WEEKDAYS.index)), sec
            if re.search(r"주말\s*휴(?:무|업)", ln):
                return {"토", "일"}, "휴무: 토요일·일요일", sec
    return None


_PEOPLE = r"(?:하루\s*|1일\s*|일\s*)?(?:평균\s*)?(\d[\d,]*)\s*명"
_WEEKEND_DAYS = r"\(\s*토\s*[·ㆍ,/~\-]?\s*일\s*\)"


def _weekday_weekend_people(body: str) -> tuple[int, float, float] | None:
    """(평일 일수, 평일 하루 인원, 주말 하루 인원). 두 가지 표기를 읽는다.
    ① "평일(화~금) 130명, 주말(토·일) 160명"   ② "평일 하루 85명(화~금)과 주말 하루 130명(토 · 일)" """
    day = f"[{WEEKDAYS}]"
    forms = [
        (rf"(?:평일|주중)\s*\(\s*({day})\s*[~\-–]\s*({day})\s*\)\s*{_PEOPLE}", rf"주말\s*\(\s*토\s*[·ㆍ,/~\-]?\s*일\s*\)\s*{_PEOPLE}"),
        (rf"(?:평일|주중)\s*{_PEOPLE}\s*\(\s*({day})\s*[~\-–]\s*({day})\s*\)", rf"주말\s*{_PEOPLE}\s*{_WEEKEND_DAYS}"),
    ]
    for n, (wd_re, we_re) in enumerate(forms):
        wd, we = re.search(wd_re, body), re.search(we_re, body)
        if not (wd and we):
            continue
        first, last, people = (wd.group(1), wd.group(2), wd.group(3)) if n == 0 else (wd.group(2), wd.group(3), wd.group(1))
        days = WEEKDAYS.index(last) - WEEKDAYS.index(first) + 1
        if days > 0:
            return days, float(people.replace(",", "")), float(we.group(1).replace(",", ""))
    return None


def _plan_weekend_share(text: str) -> tuple[float, str, str | None] | None:
    """3-2 '평일(화~금) 130명, 주말(토·일) 160명' → 주말 방문객 비중 = 주말 일수×주말 인원 ÷ (평일 일수×평일 인원 + 주말 일수×주말 인원)."""
    secs = find_sections(text, r"매출|방문객|수요")
    for body, sec in [(sc["body"], sc["num"]) for sc in secs] + [(text, None)]:
        got = _weekday_weekend_people(body)
        if got:
            days, w_people, e_people = got
            weekend, weekday = 2 * e_people, days * w_people
            share = weekend / (weekday + weekend)
            formula = f"(2일×{e_people:,.0f}명) ÷ ({days}일×{w_people:,.0f}명 + 2일×{e_people:,.0f}명) = {_pct(share)}"
            log.info("기획서 주말 방문객 비중 = %s", formula)
            return share, formula, sec
    return None


CITE_PATTERNS = {
    "점포 수": r"(?:전문점|점포|매장|카페|음료점)[은는이가]?\s*(\d{1,4})\s*곳",
    "프랜차이즈": r"프랜차이즈[은는이가]?\s*(\d{1,3})\s*곳",
    "개업": r"(?:새로\s*연|개업(?:한)?|신규(?:\s*개업)?)\s*(?:곳|점포)?[은는이가]?\s*(\d{1,3})\s*곳",
    "폐업": r"(?:문을\s*닫은|폐업(?:한)?)\s*(?:곳|점포)?[은는이가]?\s*(\d{1,3})\s*곳",
}


def _cited_stats(text: str) -> tuple[dict, str | None, str | None]:
    """기획서가 'StartFit 상권 분석 …'을 인용한 문장에서 점포 수·프랜차이즈·개업·폐업 수를 읽는다."""
    secs = find_sections(text, r"경쟁")
    for body, sec in [(sc["body"], sc["num"]) for sc in secs] + [(text, None)]:
        for ln in body.split("\n"):
            if re.search(r"상권\s*분석", ln) and re.search(r"\d+\s*곳", ln):
                found = {k: int(m.group(1)) for k, p in CITE_PATTERNS.items() if (m := re.search(p, ln))}
                if found:
                    return found, sec, ln
    return {}, None, None


# ── 행 만들기 ──
def _plan_sales(text: str) -> tuple[int, str, str | None] | None:
    """기획서 월 예상 매출 (만 원, 원문 줄, 섹션). 매출 섹션의 '객단가 × 고객 수 × 영업일 = N만 원' 줄을 먼저 읽는다."""
    for sc in find_sections(text, r"매출"):
        for ln in sc["body"].split("\n"):
            m = re.search(r"=\s*([\d,]+)\s*만\s*원", ln)
            if m and "×" in ln:
                return int(m.group(1).replace(",", "")), ln, sc["num"]
        found = _plan_monthly_sales(sc["body"])
        if found:
            return found[0], found[1], sc["num"]
    found = _plan_monthly_sales(text)
    return (found[0], found[1], None) if found else None


def _sales_row(text: str, stat: AreaStat, avg: float | None, recalc_out: dict | None) -> dict | None:
    if avg is None:
        return None
    found = _plan_sales(text)
    plan_man, quote, sec = found if found else (None, None, None)
    avg_text = M.fmt_man(avg)
    formula = f"{stat.quarter_sales_total:,.0f}원 ÷ 3개월 ÷ {stat.store_count:,.0f}곳 = {avg_text}"
    note = f"{format_quarter(stat.base_quarter)} · 점포당 월평균 (구역 분기 매출 합계 ÷ 3개월 ÷ 점포 수)"
    common = dict(basis=BASIS_SALES, formula=formula, analysis_number=round(avg / 10000), unit="만 원")
    if plan_man is None:
        return _row("avgMonthlySales", "동일 업종 평균 월매출", avg_text, None, analysis_note=note, **common)
    m = M.sales_multiple(plan_man * 10000, avg)
    if m is None:
        return None
    grade = M.grade_sales_multiple(m)
    formula += f" / 배수 = {plan_man:,}만 원 ÷ {avg_text} = {M.fmt_multiple(m)}"
    fix = None
    if grade != "적합":
        tail = f" 상권 평균 기준으로 다시 계산하면 {recalc_out['summary']}." if recalc_out else ""
        fix = (f"기획서 월 예상 매출이 상권 점포당 평균의 {M.fmt_multiple(m)}예요.{tail} 매출 가정을 낮추거나, "
               "평균보다 높게 잡는 근거(좌석 수·회전율·객단가)를 적어 주세요.") if grade in ("검토 필요", "최우선") else \
              f"상권 평균({avg_text})보다 {M.fmt_multiple(m)} 높게 잡았어요. 높게 잡은 이유를 한 줄로 적어 주세요."
    return _row("avgMonthlySales", "동일 업종 평균 월매출", avg_text, grade, analysis_note=note, plan_value=f"{plan_man:,}만 원",
                plan_section=sec, plan_quote=quote, gap_text=f"{M.fmt_multiple(m)} ({(m - 1) * 100:+.0f}%)", fix=fix,
                plan_number=float(plan_man), diff_rate=(m - 1) * 100, **{**common, "formula": formula})


def _by_basis(stat: AreaStat, sales: dict, traffic: dict, label: str, grand_total: float | None):
    """매출 기준 분포를 먼저 쓰고, 정규화할 수 없으면(없거나 미분류가 많음) 유동인구 기준으로 대신한다. (분포, 미분류 안내, 기준 이름)"""
    got = M.normalize_shares(sales, grand_total, label)
    if got:
        return got[0], got[2], BASIS_SALES
    got = M.normalize_shares(traffic, None, label)
    if got:
        log.info("%s: 매출 기준 값이 없어 유동인구 기준으로 대신함", label)
        return got[0], got[2], BASIS_TRAFFIC
    return None


def _age_row(text: str, stat: AreaStat) -> dict | None:
    pick = _by_basis(stat, stat.sales_by_age, stat.traffic_by_age, "연령", stat.quarter_sales_total)
    if not pick:
        return None
    shares, note, basis = pick
    top = M.top_keys(shares)
    top_ages = sorted(AGE_DECADE[k] for k in top)
    analysis_value = " · ".join(f"{AGE_LABEL[k]} {_pct(shares[k])}" for k in top) + " (상위 2구간)"
    analysis_note = " · ".join(x for x in (basis, note) if x)
    segs, sec = _customer_segments(text)
    aged = [(s["ages"], s["weight"]) for s in segs]
    if not any(ages for ages, _ in aged):
        ages = M.expand_ages("\n".join(ln for ln in text.splitlines() if re.search(r"타깃|타겟|고객|손님|연령|세대", ln)))
        aged, sec = ([(ages, 100.0)] if ages else []), None
        segs = []
    got = M.age_overlap(aged, top_ages)
    if not got:
        return _row("mainAge", "주 연령대", analysis_value, None, analysis_note=analysis_note, basis=basis)
    overlap, total = got
    grade = M.grade_age_overlap(overlap)
    parts = [f"{w:g}%×{len(set(a) & set(top_ages))}/{len(a)}" for a, w in aged if a]
    formula = f"({' + '.join(parts)}) ÷ {total:g}% = {_pct(overlap, 0)} (상권 상위 {'·'.join(f'{a}대' for a in top_ages)}와 겹침)"
    plan_value = " · ".join(f"{_age_range(sg['ages'])} {sg['weight']:g}%" for sg in segs if sg["ages"]) or _age_range(aged[0][0])
    fix = None
    if grade != "적합":
        fix = (f"기획서 주 고객 연령이 상권 상위 구간({'·'.join(f'{a}대' for a in top_ages)})과 {_pct(overlap, 0)}만 겹쳐요. "
               "고객 유형표의 연령 비중을 상권 값에 맞추거나, 다른 연령을 주 고객으로 잡은 근거를 적어 주세요.")
    return _row("mainAge", "주 연령대", analysis_value, grade, analysis_note=analysis_note, plan_value=plan_value, plan_section=sec,
                plan_quote=next((s["line"] for s in segs if s["ages"]), None), basis=basis, formula=formula,
                gap_text=f"겹침 {_pct(overlap, 0)}", fix=fix)


def _peak_row(text: str, stat: AreaStat) -> dict | None:
    pick = _by_basis(stat, stat.sales_by_hour, stat.traffic_by_hour, "시간대", stat.quarter_sales_total)
    if not pick:
        return None
    shares, note, basis = pick
    top = M.top_keys(shares)
    analysis_value = " · ".join(f"{k}시 {_pct(shares[k])}" for k in top) + " (상위 2구간)"
    analysis_note = " · ".join(x for x in (basis, note) if x)
    segs, sec = _customer_segments(text)
    lead = max(segs, key=lambda s: s["weight"]) if segs else None
    bands = M.time_bands(lead["line"]) if lead else []
    if not lead or not bands:
        return _row("peakTime", "피크 시간대", analysis_value, None, analysis_note=analysis_note, basis=basis)
    hit = [b for b in bands if b in top]
    grade = "적합" if hit else "보완"
    formula = f"1위 고객({lead['weight']:g}%)의 방문 시간대 {'·'.join(bands)}시 ∩ 상권 상위 {'·'.join(top)}시 = {'·'.join(hit) or '없음'}"
    fix = None if hit else ("기획서에서 비중이 가장 큰 고객의 방문 시간대가 상권 매출 상위 시간대와 달라요. "
                           "그 시간대에 고객이 오는 근거를 적거나, 상권 피크 시간대를 겨냥한 운영 계획을 더해 주세요.")
    return _row("peakTime", "피크 시간대", analysis_value, grade, analysis_note=analysis_note,
                plan_value=f"1위 고객 방문 시간대 {'·'.join(bands)}시", plan_section=sec, plan_quote=lead["line"], basis=basis,
                formula=formula, gap_text="포함" if hit else "미포함", fix=fix)


def _weekday_row(text: str, stat: AreaStat) -> dict | None:
    pick = _by_basis(stat, stat.sales_by_weekday, stat.traffic_by_weekday, "요일", stat.quarter_sales_total)
    if not pick:
        return None
    shares, note, basis = pick
    top = M.top_keys(shares, 1)[0]
    weekend = sum(shares.get(d, 0) for d in "토일")
    analysis_value = f"{DAY_NAMES[top]} {_pct(shares[top])} (1위) · 주말 비중 {_pct(weekend)}"
    analysis_note = " · ".join(x for x in (basis, note) if x)
    closed = _closed_days(text)
    plan_weekend = _plan_weekend_share(text)
    if closed is None and plan_weekend is None:
        return _row("topWeekday", "매출 높은 요일", analysis_value, None, analysis_note=analysis_note, basis=basis)
    grade, fixes, plan_parts, formulas, gaps, flags = "적합", [], [], [], [], []
    sec = None
    if closed is not None:
        days, closed_text, sec = closed
        plan_parts.append(closed_text)
        if top in days:
            grade = "검토 필요"
            flags.append("closed_on_top_day")
            fixes.append(f"매출이 가장 높은 {DAY_NAMES[top]}에 쉬는 걸로 되어 있어요. 휴무일을 바꾸거나 쉬는 요일의 매출 손실을 어떻게 메울지 적어 주세요.")
        formulas.append(f"상권 1위 {DAY_NAMES[top]} ∈ 휴무 {'·'.join(DAY_NAMES[d] for d in sorted(days, key=WEEKDAYS.index)) or '없음'} → {'겹침' if top in days else '겹치지 않음'}")
    if plan_weekend is not None:
        share, formula, sec2 = plan_weekend
        gap_pp = abs(share - weekend) * 100
        plan_parts.append(f"주말 방문객 비중 {_pct(share)}")
        formulas.append(f"기획서 {formula} vs 상권 주말 {_pct(weekend)} → 차이 {gap_pp:.1f}%p")
        gaps.append(f"주말 비중 차 {gap_pp:.1f}%p")
        sec = ", ".join(x for x in dict.fromkeys([sec, sec2]) if x) or None
        if gap_pp >= load_cfg("weekend_share_gap_pp") and M.GRADE_RANK[grade] < M.GRADE_RANK["보완"]:
            grade = "보완"
        if gap_pp >= load_cfg("weekend_share_gap_pp"):
            fixes.append(f"기획서의 주말 방문객 비중({_pct(share)})이 상권({_pct(weekend)})과 {gap_pp:.0f}%p 차이 나요. 요일별 방문객 가정의 근거를 적어 주세요.")
    if closed is not None and top in closed[0]:
        gaps.insert(0, "휴무일과 겹침")
    return _row("topWeekday", "매출 높은 요일", analysis_value, grade, analysis_note=analysis_note, plan_value=" · ".join(plan_parts),
                plan_section=sec, plan_quote=None, basis=basis, formula=" / ".join(formulas), gap_text=" · ".join(gaps) or "겹침 없음",
                fix=" ".join(fixes) or None, flags=flags)


def load_cfg(key: str):
    return M.load_config()[key]


def _competition_rows(text: str, stat: AreaStat) -> list[dict]:
    """경쟁·개폐업 행(sameStoreCount). 기획서가 StartFit 수치를 잘못 인용했으면 같은 행의 판정(보완)·수정 방법에 함께 담는다."""
    close_rate, open_rate = M.rate(stat.close_count, stat.store_count), M.rate(stat.open_count, stat.store_count)
    actual = {"점포 수": stat.store_count, "프랜차이즈": stat.franchise_count, "개업": stat.open_count, "폐업": stat.close_count}
    parts = [f"점포 {stat.store_count:,.0f}곳"]
    if stat.franchise_count is not None:
        parts.append(f"프랜차이즈 {stat.franchise_count:,.0f}곳")
    if stat.open_count is not None:
        parts.append(f"개업 {stat.open_count:,.0f}곳")
    if stat.close_count is not None:
        parts.append(f"폐업 {stat.close_count:,.0f}곳")
    analysis_value = " · ".join(parts)
    formula = ""
    if close_rate is not None:
        formula = f"폐업률 = {stat.close_count:,.0f} ÷ {stat.store_count:,.0f} = {_pct(close_rate)}"
        if open_rate is not None:
            formula += f" / 개업률 = {stat.open_count:,.0f} ÷ {stat.store_count:,.0f} = {_pct(open_rate)}"
    cited, cite_sec, cite_line = _cited_stats(text)
    risk = find_sections(text, r"위험|리스크")
    risk_has_close = bool(re.search(r"폐업|철수|문을\s*닫", sections_text(risk) or ""))
    rows = []
    wrong = [f"{k} {v}곳(실제 {actual[k]:,.0f}곳)" for k, v in cited.items() if actual.get(k) is not None and v != actual[k]]
    if not cited and close_rate is None:
        return []
    fixes, flags = [], []
    # 기획서가 상권 수치를 인용하지 않았으면 '기획서에 없음', 인용했는데 값이 다르면 보완, 맞으면 적합
    grade = None if not cited else ("보완" if wrong else "적합")
    plan_value = (" · ".join(f"{k} {v}곳" for k, v in cited.items()) + " (StartFit 상권 분석 인용)") if cited else None
    if wrong:
        fixes.append("기획서가 인용한 상권 수치를 현재 값으로 고쳐 적어 주세요 (" + ", ".join(wrong) + ").")
    if close_rate is not None and close_rate >= load_cfg("close_rate_warn") and not risk_has_close:
        grade = "보완"
        flags.append("close_no_response")
        fixes.append(f"상권 폐업률이 {_pct(close_rate)}인데 위험관리에 폐업 대응이 없어요. 폐업이 늘 때의 대응 기준을 적어 주세요.")
    rows.append(_row("sameStoreCount", "경쟁 · 개폐업", analysis_value, grade, analysis_note=f"{format_quarter(stat.base_quarter)} · 매출 기준 아님(점포 수 집계)",
                     plan_value=plan_value, plan_section=cite_sec, plan_quote=cite_line, formula=formula,
                     gap_text=("인용값 불일치 " + str(len(wrong)) + "건") if wrong else ("인용값 일치" if cited else None),
                     fix=" ".join(fixes) or None, analysis_number=stat.store_count, unit="곳", flags=flags))
    return rows   # 인용값이 틀린 경우도 이 행 하나에 합쳐 보여 준다 (별도 'StartFit 인용값' 행은 같은 값을 반복하므로 두지 않는다)


# ── 재산정 ──
def _recalc(finance, stat: AreaStat, avg: float | None, plan_sales_won: float | None) -> dict | None:
    if finance is None or avg is None:
        return None
    sales = finance.monthly_sales or plan_sales_won
    var = sum(i.amount for i in finance.monthly_costs if i.amount and re.search(VARIABLE_COST_PATTERN, i.name))
    fixed = sum(i.amount for i in finance.monthly_costs if i.amount and not re.search(VARIABLE_COST_PATTERN, i.name))
    startup_items = [i for i in finance.startup_costs if i.amount]
    startup_ok = finance.startup_row_count is None or finance.startup_row_count == len(startup_items)
    startup = (sum(i.amount for i in startup_items) if startup_items and startup_ok else None) or finance.startup_cost_total
    if not sales or not var or not fixed:
        log.info("재산정 생략: 기획서 월 매출·변동비·고정비를 읽지 못함 (매출 %s, 변동비 %s, 고정비 %s)", sales, var, fixed)
        return None
    r = M.recalc(avg, sales, var, fixed, startup)
    if r is None:
        return None
    ratio_text = f"{r['variable_cost_ratio'] * 100:.0f}%"
    profit_formula = f"{M.fmt_man(avg)} × (1 - {ratio_text}) - {M.fmt_man(fixed)} = {_signed_man(r['profit'])}"
    if r["payback_months"] is None:
        payback_text = "회수 불가"
        payback_formula = f"월 순이익 {_signed_man(r['profit'])}(0 이하)이라 창업 비용 {M.fmt_man(startup)}을 회수할 수 없음" if startup else "월 순이익이 0 이하라 회수할 수 없음"
    else:
        payback_text = M.fmt_months(r["payback_months"])
        payback_formula = f"{M.fmt_man(startup)} ÷ {_signed_man(r['profit'])} = {payback_text}"
    be = r["break_even_sales"]
    plan_be = finance.break_even_sales
    be_match = f" (기획서 값 {M.fmt_man(plan_be)}과 {'일치' if abs(plan_be - be) <= be * 0.05 else '다름'})" if plan_be else ""
    be_formula = f"{M.fmt_man(fixed)} ÷ (1 - {ratio_text}) = {M.fmt_man(be)}{be_match}"
    gap = r["break_even_gap"]
    gap_text = (f"상권 평균 {M.fmt_man(avg)} ÷ 손익분기 {M.fmt_man(be)} = {M.fmt_multiple(gap)} " +
                ("(손익분기 미달)" if gap < 1 else "(손익분기 이상)")) if gap is not None else "-"
    summary = (f"월 순이익 {_signed_man(r['profit'])}, {'손익분기 미달' if gap is not None and gap < 1 else '손익분기 이상'}, "
               f"{'회수 불가' if r['payback_months'] is None else payback_text}")
    return dict(sales_won=avg, sales_text=M.fmt_man(avg),
                sales_formula=f"{stat.quarter_sales_total:,.0f}원 ÷ 3개월 ÷ {stat.store_count:,.0f}곳 = {M.fmt_man(avg)}",
                variable_cost_ratio=r["variable_cost_ratio"], fixed_cost_won=fixed, profit_won=r["profit"],
                profit_text=_signed_man(r["profit"]), profit_formula=profit_formula, payback_months=r["payback_months"],
                payback_text=payback_text, payback_formula=payback_formula, break_even_won=be, break_even_text=M.fmt_man(be),
                break_even_formula=be_formula, break_even_gap=gap, break_even_gap_text=gap_text, summary=summary)


# ── 진입점 ──
def build_area_detail(plan_text: str, analysis, area_name: str | None, industry_name: str | None, finance=None) -> dict:
    """상권 비교 상세 행·재산정·상권 적합도를 만든다.
    돌려주는 값: {"rows": [dict], "recalc": dict|None, "fit": dict|None, "stat": AreaStat|None, "reason": str|None}
    필수 필드가 없으면 rows 는 비고 reason 에 사유가 들어간다 → 호출한 쪽이 A 양식(상권 미연결)으로 폴백한다."""
    plan_text = re.sub(r"[ \t ]+", " ", plan_text or "")
    stat, reason = load_area_stat(analysis, area_name, industry_name)
    if stat is None:
        return dict(rows=[], recalc=None, fit=None, stat=None, reason=reason)
    avg = M.avg_monthly_sales_per_store(stat.quarter_sales_total, stat.store_count)
    found = _plan_sales(plan_text)
    recalc_out = _recalc(finance, stat, avg, found[0] * 10000 if found else None)

    rows: list[dict] = []
    for name, build in (("매출", lambda: _sales_row(plan_text, stat, avg, recalc_out)), ("연령", lambda: _age_row(plan_text, stat)),
                        ("피크 시간대", lambda: _peak_row(plan_text, stat)), ("요일", lambda: _weekday_row(plan_text, stat)),
                        ("경쟁·개폐업", lambda: _competition_rows(plan_text, stat))):
        try:
            got = build()
        except Exception:
            log.exception("%s 행 생성 실패 → 이 행만 생략", name)
            continue
        for r in (got if isinstance(got, list) else [got] if got else []):
            rows.append(_apply_basis(r, plan_text))
    rows = [r for r in rows if r]
    return dict(rows=rows, recalc=recalc_out, fit=M.fit_score(rows), stat=stat, reason=None)


def assemble_comparison(required_rows: list, built: dict) -> AreaComparison:
    """필수 조건 행(지역·업종) + build_area_detail 결과 → 화면·PDF 가 쓰는 AreaComparison."""
    detail_rows = []
    for r in built["rows"]:
        verdict = r["verdict"]
        result = "MISSING" if verdict in ("MISSING_IN_PLAN", "NO_DATA") else ("MATCH" if verdict == "MATCH" else "DIFF")   # 옛 필드(result)도 함께 채운다
        rate = r.get("diff_rate")
        detail_rows.append(AreaCompareRow(group="detail", result=result, **{**r, "diff_text": None if rate is None else f"{round(rate):+d}%"}))
    stat = built["stat"]
    return AreaComparison(
        rows=list(required_rows) + detail_rows,
        detail_ready=len(detail_rows) >= 1,
        recalc=AreaRecalc(**built["recalc"]) if built["recalc"] else None,
        fit=AreaFit(**built["fit"]) if built["fit"] else None,
        base_quarter_label=format_quarter(stat.base_quarter), forecast_quarter_label=format_quarter(stat.forecast_quarter),
    )
