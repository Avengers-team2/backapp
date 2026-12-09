import json
import logging
import re
from functools import lru_cache
from pathlib import Path

from app.util.report_area_util import ensure_log_output

# 상권 비교의 계산 함수 모음 (docs/area-report-prompt.md 3단계 계산 공식).
#  - 모든 수치 계산은 여기서 코드로 한다. 내부 계산은 원 단위 숫자 그대로 두고, 반올림은 표시할 때만 한다.
#  - 계산 때마다 입력값·수식·결과를 로그로 남긴다 (중간값 확인용).
#  - 임계값은 data/report_ai/area_fit_config.json 에서 읽는다.

log = ensure_log_output(logging.getLogger("report_area_metrics"))
CONFIG_PATH = Path(__file__).resolve().parent.parent / "data" / "report_ai" / "area_fit_config.json"

# 판정 등급 (표시 이름) ↔ 비교 행 verdict
GRADE_TO_VERDICT = {"적합": "MATCH", "보완": "SUPPLEMENT", "검토 필요": "DIFF", "최우선": "BIG_DIFF"}
GRADE_RANK = {"적합": 0, "보완": 1, "검토 필요": 2, "최우선": 3}
BANDS = ["00~06", "06~11", "11~14", "14~17", "17~21", "21~24"]   # 매출 시간대 구간
AGE_KEYS = ["10", "20", "30", "40", "50", "60_이상"]


@lru_cache(maxsize=1)
def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


# ── 표시 ──
def fmt_man(won: float | None) -> str:
    return "-" if won is None else f"{round(won / 10000):,}만 원"


def fmt_multiple(x: float | None) -> str:
    return "-" if x is None else f"{x:.1f}배"


def fmt_pct(x: float | None, digits: int = 0) -> str:
    return "-" if x is None else f"{x * 100:.{digits}f}%"


def fmt_months(x: float | None) -> str:
    return "-" if x is None else f"약 {x:.1f}개월"


# ── 점포당 월매출·배수·개폐업률 ──
def avg_monthly_sales_per_store(quarter_sales_total: float | None, store_count: float | None) -> float | None:
    """점포당 월평균 매출(원) = 분기 매출 합계 ÷ 3 ÷ 점포 수. 점포 수가 0이거나 없으면 None (매출 비교 행 전체 생략)."""
    if quarter_sales_total is None or not store_count or store_count <= 0:
        log.warning("점포당 월매출 계산 불가: 분기 매출 %s, 점포 수 %s → 매출 비교 행 생략", quarter_sales_total, store_count)
        return None
    value = quarter_sales_total / 3 / store_count
    log.info("점포당 월매출 = %s ÷ 3 ÷ %s = %.0f원", f"{quarter_sales_total:,.0f}", f"{store_count:,.0f}", value)
    return value


def sales_multiple(plan_monthly_sales: float | None, avg_sales: float | None) -> float | None:
    """기획서 월 예상 매출 ÷ 상권 점포당 월평균 매출."""
    if not plan_monthly_sales or not avg_sales or avg_sales <= 0:
        return None
    value = plan_monthly_sales / avg_sales
    log.info("매출 배수 = %.0f ÷ %.0f = %.3f", plan_monthly_sales, avg_sales, value)
    return value


def rate(count: float | None, store_count: float | None) -> float | None:
    """개업률·폐업률 = 개업(폐업) 점포 수 ÷ 점포 수."""
    if count is None or not store_count or store_count <= 0:
        return None
    return count / store_count


# ── 기획서 가정으로 상권 평균 매출 재산정 ──
def recalc(avg_sales: float | None, plan_monthly_sales: float | None, plan_variable_cost: float | None,
           plan_fixed_cost: float | None, startup_cost: float | None) -> dict | None:
    """상권 평균 매출을 기획서의 비용 구조에 대입해 순이익·회수 기간·손익분기 대비를 다시 계산한다.
    variable_cost_ratio = 변동비 ÷ 기획서 월 매출, profit = 매출 × (1 − 변동비율) − 고정비, payback = 창업 비용 ÷ profit (profit ≤ 0이면 회수 불가)."""
    if None in (avg_sales, plan_monthly_sales, plan_variable_cost, plan_fixed_cost) or not plan_monthly_sales:
        return None
    ratio = plan_variable_cost / plan_monthly_sales
    if not 0 <= ratio < 1:
        log.warning("재산정 불가: 변동비율 %.3f", ratio)
        return None
    profit = avg_sales * (1 - ratio) - plan_fixed_cost
    payback = (startup_cost / profit) if (startup_cost is not None and profit > 0) else None
    break_even = plan_fixed_cost / (1 - ratio)
    gap = avg_sales / break_even if break_even > 0 else None
    out = dict(sales=avg_sales, variable_cost_ratio=ratio, fixed_cost=plan_fixed_cost, profit=profit,
               startup_cost=startup_cost, payback_months=payback, payback_possible=payback is not None,
               break_even_sales=break_even, break_even_gap=gap)
    log.info("재산정: 변동비율 %.3f(=%.0f÷%.0f), 순이익 = %.0f×(1−%.3f)−%.0f = %.0f원, 회수 %s, 손익분기 %.0f, 대비 %s",
             ratio, plan_variable_cost, plan_monthly_sales, avg_sales, ratio, plan_fixed_cost, profit,
             "불가" if payback is None else f"{payback:.1f}개월", break_even, "-" if gap is None else f"{gap:.2f}")
    return out


# ── 판정 ──
def grade_sales_multiple(multiple: float) -> str:
    c = load_config()["sales_multiple"]
    if multiple >= c["critical_min"]:
        return "최우선"
    if multiple >= c["supplement_max"]:
        return "검토 필요"
    if multiple > c["fit_max"]:
        return "보완"
    return "적합"


def grade_age_overlap(overlap: float) -> str:
    c = load_config()["age_overlap"]
    if overlap >= c["fit_min"]:
        return "적합"
    if overlap >= c["supplement_min"]:
        return "보완"
    return "검토 필요"


# ── 비중 ──
def normalize_shares(values: dict, grand_total: float | None = None, label: str = "") -> tuple[dict, float, str | None] | None:
    """{이름: 금액·인원} → ({이름: 비중}, 미분류 비중, 안내 문구). 비중 합이 허용 범위(share_sum) 밖이면 정규화를 시도하고,
    미분류가 max_unknown_share 를 넘거나 합이 상한을 넘으면 경고 로그 후 None (그 행은 생략).
    grand_total 이 있으면 (예: 분기 매출 합계) 그 대비 분류된 비중을 보고, 없으면 값끼리의 합을 100%로 본다."""
    c = load_config()
    nums = {k: float(v) for k, v in (values or {}).items() if v is not None}
    classified = sum(nums.values())
    if not nums or classified <= 0:
        return None
    total = grand_total if grand_total and grand_total > 0 else classified
    coverage = classified / total
    if coverage > c["share_sum"]["max"]:
        log.warning("%s 비중 합 %.3f > %.2f → 행 생략", label, coverage, c["share_sum"]["max"])
        return None
    unknown = max(0.0, 1 - coverage)
    note = None
    if coverage < c["share_sum"]["min"]:
        if unknown > c["max_unknown_share"]:
            log.warning("%s 비중 합 %.3f (미분류 %.1f%% > %.0f%%) → 행 생략", label, coverage, unknown * 100, c["max_unknown_share"] * 100)
            return None
        note = f"{label} 미상 {unknown * 100:.1f}% 제외".strip()
        log.warning("%s 비중 합 %.3f → 분류된 합계 기준으로 정규화 (%s)", label, coverage, note)
    shares = {k: v / classified for k, v in nums.items()}
    return shares, unknown, note


def top_keys(shares: dict, n: int | None = None) -> list[str]:
    n = n or load_config()["top_n_bands"]
    return [k for k, _ in sorted(shares.items(), key=lambda kv: kv[1], reverse=True)[:n]]


# ── 기획서 표기 해석 ──
def expand_ages(text: str) -> list[int]:
    """"30~50대" → [30, 40, 50], "20대" → [20], "10~30대" → [10, 20, 30]. 60대 이상은 60으로 본다."""
    ages: set[int] = set()
    for a, b in re.findall(r"([1-6]0)\s*[~\-–∼～]\s*([1-6]0)\s*대", text or ""):
        ages |= set(range(int(a), int(b) + 1, 10))
    stripped = re.sub(r"([1-6]0)\s*[~\-–∼～]\s*([1-6]0)\s*대", " ", text or "")
    for a in re.findall(r"(?<!\d)([1-6]0)\s*대", stripped):
        ages.add(int(a))
    return sorted(ages)


def time_bands(text: str) -> list[str]:
    """방문 시간대 낱말("평일 점심 후 · 오후") → 매출 시간대 구간(["14~17"]). 앞에서 맞은 규칙의 낱말은 지우고 다음 규칙을 본다."""
    rest, out = text or "", []
    for rule in load_config()["time_keywords"]:
        if re.search(rule["pattern"], rest):
            out += [b for b in rule["bands"] if b not in out]
            rest = re.sub(rule["pattern"], " ", rest)
    return sorted(out, key=BANDS.index)


def age_overlap(segments: list[tuple[list[int], float]], top_ages: list[int]) -> tuple[float, float] | None:
    """(겹침 비중, 연령이 적힌 비중 합). segments = [(연령 목록, 기획서 비중)].
    각 고객 유형의 비중을 적힌 연령 구간에 똑같이 나눠 배분하고, 상권 상위 구간과 겹치는 몫을 합산해 연령이 적힌 비중 합으로 나눈다."""
    aged = [(ages, w) for ages, w in segments if ages and w > 0]
    total = sum(w for _, w in aged)
    if total <= 0:
        return None
    overlap = sum(w * len(set(ages) & set(top_ages)) / len(ages) for ages, w in aged)
    log.info("연령 겹침 = Σ(비중×겹치는 구간/전체 구간) = %.2f ÷ %.0f = %.3f (상권 상위 %s)", overlap, total, overlap / total, top_ages)
    return overlap / total, total


# ── 상권 적합도 점수 ──
def fit_score(rows: list[dict]) -> dict | None:
    """상권 적합도 = 비교 행 등급 점수의 가중 평균 (0~100). 등급 점수·가중치는 설정 파일.
    판정할 수 없는 행(기획서에 없음·상권 값 없음)과 가중치가 없는 행은 빼고 남은 가중치로 다시 100%로 환산한다."""
    c = load_config()["fit_score"]
    parts = []
    for r in rows:
        grade, weight = r.get("grade"), c["weights"].get(r.get("key"))
        if grade in c["grade_points"] and weight:
            parts.append(dict(key=r["key"], label=r.get("label") or r["key"], grade=grade, weight=float(weight),
                              points=float(c["grade_points"][grade])))
    total_weight = sum(p["weight"] for p in parts)
    if not parts or total_weight <= 0:
        return None
    score = sum(p["weight"] * p["points"] for p in parts) / total_weight
    formula = "(" + " + ".join(f"{p['weight']:g}×{p['points']:g}" for p in parts) + f") ÷ {total_weight:g} = {score:.1f}"
    log.info("상권 적합도: %s", formula)
    return dict(score=round(score), parts=parts, formula=formula)
