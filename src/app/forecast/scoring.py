"""항목별 점수 (0~100, 높을수록 좋다). 총점은 가중 평균 (TOTAL_WEIGHTS)

| 항목 | 계산 | 점수 방향 |
|---|---|---|
| 매출 잠재력 | 선택 조건 예측 매출이 같은 업종 상권들 중 몇 %인지 | 높을수록 좋음 |
| 예산 대비 비용 | 예산 ÷ 추정 창업비용(행정동 임대료×면적 + 권리금) | 예산이 비용보다 클수록 좋음 (100 상한) |
| 경쟁 환경 | 같은 행정동 같은 업종 점포 수 백분위 | 점포가 적을수록 좋음 (100 - 백분위) |
| 고객층 적합성 | 선택 성별·연령대 손님 비중(예측 매출 기준) 백분위 | 높을수록 좋음 |
| 시간대 적합성 | 선택 시간대 매출 비중(예측 매출 기준) 백분위 | 높을수록 좋음 |
| 상권 안정성 | 운영 영업 개월 평균 백분위 (같은 업종 상권 기준) | 높을수록 좋음 |

고객층·시간대는 예측표 조합별 예측 매출의 비중이다. 실제 손님 수가 아니다.
총점은 가중치와 점수 구간 기준이 정해지지 않아서 None 이다.
"""
from app.forecast.context import (
    DEPOSIT_MONTHS,
    INTERIOR_WON_PER_M2,
    RIGHTS_CATEGORY_OF_GROUP,
    STORE_SIZE_AREA_M2,
    ContextData,
)
from app.forecast.repository import Condition, PredictionRepository

UNAVAILABLE_REASON = {
    "예산 대비 비용": "추정 창업비용 계산에 필요한 데이터를 불러오지 못해 점수를 내지 않았습니다.",
    "경쟁 환경": "행정동별 같은 업종 점포 수 데이터를 불러오지 못해 점수를 내지 않았습니다.",
    "상권 안정성": "운영·폐업 영업 개월 데이터를 불러오지 못해 점수를 내지 않았습니다.",
}


def _item(name: str, score: float | None, basis: str | None, reason: str | None = None) -> dict:
    return {
        "항목": name,
        "점수": None if score is None else round(score, 1),
        "근거": basis,
        "사유": reason,
    }


def _percentile_below(values: dict, me) -> float:
    """0~100: 나보다 낮은 상권(행정동)의 비율"""
    v = values[me]
    below = sum(1 for x in values.values() if x < v)
    return below / len(values) * 100


def _top_percent(values: dict, me) -> float:
    """상위 X%: 나보다 높은 상권 + 나 자신을 전체로 나눈 비율"""
    v = values[me]
    greater = sum(1 for x in values.values() if x > v)
    return (greater + 1) / len(values) * 100


def sales_potential(repo: PredictionRepository, trdar: int, group: str, cond: Condition,
                    neighbor_avg: int | None = None, neighbor_basis: str | None = None) -> dict:
    sums = repo.group_area_sums(group, cond)
    if trdar not in sums:
        return _item("매출 잠재력", None, None, "이 상권의 예측 데이터가 없습니다.")
    n = len(sums)
    mine = sums[trdar]
    top = _top_percent(sums, trdar)
    if neighbor_avg is None or neighbor_avg <= 0:
        compare = "주변 같은 업종 상권 데이터 없음"
    else:
        diff = (mine / neighbor_avg - 1) * 100
        direction = "높음" if diff >= 0 else "낮음"
        compare = (f"주변 같은 업종 상권 실제 분기 매출 평균 {_won(neighbor_avg)}"
                   f"({neighbor_basis or '주변'}) 대비 {abs(diff):.0f}% {direction}")
    basis = (f"같은 업종 상권 {n}곳 중 상위 {top:.1f}%. "
             f"이 상권 예측 매출 {_won(mine)}, {compare}")
    return _item("매출 잠재력", _percentile_below(sums, trdar), basis)


def _won(value: float) -> str:
    """원 단위 금액을 읽기 쉽게 (예: 1억 2,345만 원, 6,410만 원)"""
    value = float(value)
    if abs(value) >= 100_000_000:
        eok, rest = divmod(round(value / 10_000), 10_000)
        return f"{eok:,}억 {rest:,}만 원" if rest else f"{eok:,}억 원"
    return f"{round(value / 10_000):,}만 원"


def _top_text(shares: dict[str, float], label: str) -> str | None:
    """이 상권에서 비중이 가장 큰 값 한 줄 (예: '저녁 매출 비중이 가장 높습니다 (38.2%)')"""
    if not shares:
        return None
    top, share = max(shares.items(), key=lambda kv: kv[1])
    return f"{top} {label} 비중이 가장 높습니다 ({share * 100:.1f}%)"


def _share_item(name: str, shares: dict[int, float], trdar: int, label: str, chosen: bool,
                all_selected: bool, breakdown_text: str | None, hint: str) -> dict:
    """고르지 않았거나 전부 골랐으면 점수 없이 이 상권의 특성을 보여주고, 고르면 점수를 낸다."""
    if not chosen or all_selected:
        basis = breakdown_text
        return _item(name, None, basis, hint)
    if trdar not in shares:
        return _item(name, None, None, "이 상권의 예측 데이터가 없습니다.")
    mine = shares[trdar]
    avg = sum(shares.values()) / len(shares)
    basis = f"이 상권 예측 매출 중 {label} 비중 {mine * 100:.1f}%, 업종 평균 {avg * 100:.1f}%"
    return _item(name, _percentile_below(shares, trdar), basis)


def _profile_fit(area: dict[str, float], avg: dict[str, float]) -> float | None:
    """업종 평균 구성과 얼마나 비슷한지 (0~100). 100 = 완전히 같음."""
    if not area or not avg:
        return None
    keys = set(area) | set(avg)
    gap = 0.5 * sum(abs(area.get(k, 0.0) - avg.get(k, 0.0)) for k in keys)
    return (1 - gap) * 100


def customer_fit(repo: PredictionRepository, trdar: int, group: str, cond: Condition) -> dict:
    """고른 성별·연령대의 손님 비중을 상권끼리 비교한다.
    고르지 않았거나 전부 고르면, 이 상권의 손님 구성이 업종 평균과 얼마나 비슷한지로 점수를 낸다."""
    name = "고객층 적합성"
    all_selected = set(cond.genders) == {"남성", "여성"} and set(cond.ages) == {"청년", "중년", "장년"}
    if cond.customer_chosen and not all_selected:
        shares = repo.group_customer_shares(group, cond.genders, cond.ages)
        return _share_item(name, shares, trdar, cond.customer_label, True, False, None, "")

    gender = repo.area_breakdown(trdar, group, "성별")
    age = repo.area_breakdown(trdar, group, "연령대")
    g_fit = _profile_fit(gender, repo.group_breakdown(group, "성별"))
    a_fit = _profile_fit(age, repo.group_breakdown(group, "연령대"))
    if g_fit is None or a_fit is None:
        return _item(name, None, None, "이 상권의 손님 구성 데이터가 없습니다.")
    score = (g_fit + a_fit) / 2
    text = " / ".join(t for t in (_top_text(gender, "성별 손님"), _top_text(age, "연령대 손님")) if t)
    basis = f"{text}. 업종 평균 손님 구성과 {score:.1f}점 비슷함 (특정 성별·연령대를 고르면 그 기준으로 다시 점수)"
    return _item(name, score, basis)

def time_fit(ctx: ContextData | None, trdar: int, group: str, cond: Condition) -> dict:
    """운영 시간대의 평균 유동인구가 같은 업종 상권들 중 몇 %인지.
    사람이 많은 시간에 운영할수록 점수가 높고, 한가한 곳에서 긴 시간 운영하면 낮아진다.
    시간대를 고르지 않았거나 전부 고르면 하루 전체 평균으로 비교한다."""
    name = "시간대 적합성"
    if ctx is None:
        return _item(name, None, None, UNAVAILABLE_REASON.get(name, "시간대별 유동인구 데이터를 불러오지 못했습니다."))
    all_slots = ("새벽", "오전", "오후", "저녁")
    chosen = cond.slots if cond.slots_chosen and set(cond.slots) != set(all_slots) else all_slots

    def mean_traffic(area) -> float | None:
        vals = [area.traffic[t] for t in chosen if area.traffic.get(t) is not None]
        return sum(vals) / len(vals) if len(vals) == len(chosen) else None

    values = {}
    for (t, g), area in ctx.by_area_group.items():
        if g != group:
            continue
        v = mean_traffic(area)
        if v is not None:
            values[t] = v
    area = ctx.by_area_group.get((str(trdar), group))
    key = str(trdar)
    if area is None or key not in values:
        return _item(name, None, None, "이 상권의 시간대별 유동인구 데이터가 없습니다.")
    mine = values[key]
    label = "+".join(chosen) if cond.slots_chosen and set(cond.slots) != set(all_slots) else "하루 전체"
    basis = (f"{label} 평균 유동인구 {mine:,.0f}명, 같은 업종 상권 중 "
             f"{_percentile_below(values, key):.1f}%보다 많음")
    return _item(name, _percentile_below(values, key), basis)

# 업종별 설비 추가 금액 (원). 데이터 없음 → 전부 0원. 팀에서 금액이 오면 여기만 채운다.
EQUIPMENT_EXTRA_WON: dict[str, int] = {}
OPERATING_MONTHS = 3  # 초기 운영 자금 = 월 임대료 × 3개월 (임시)
# 예산 ÷ 필요 자금 → 점수: 0.7 이하 0점, 1.0 70점 (딱 맞음), 1.3 이상 90점 (사이는 부드럽게)
# 최고점은 90점: 추가 비용(설비 등)이 더 있을 수 있어 예산이 넉넉해도 100점은 주지 않는다
BUDGET_POINTS = ((0.7, 0.0), (1.0, 70.0), (1.3, 90.0))


def _budget_score(ratio: float) -> float:
    """기준점 사이를 부드럽게 잇는다 (각 기준점에서 기울기 0 → 꺾이는 점이 없음). 기준점 값은 BUDGET_POINTS."""
    pts = BUDGET_POINTS
    if ratio <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if ratio <= x1:
            t = (ratio - x0) / (x1 - x0)
            smooth = 3 * t * t - 2 * t ** 3  # smoothstep: 0→1, 양끝 기울기 0
            return y0 + (y1 - y0) * smooth
    return pts[-1][1]


def budget_fit(ctx: ContextData | None, trdar: int, group: str, budget_max: int | None,
               store_size: str | None = None) -> dict:
    """필요 자금 = 보증금 + 인테리어 + 권리금 + 설비 추가 + 초기 운영 자금.
    - 보증금 = 행정동 월 임대료 × 12개월
    - 인테리어 = 매장 대표 면적 × 단가 (임시 가정)
    - 권리금 = 업종 대분류 평균 (만원 → 원)
    - 설비 추가 = 업종별 금액 (데이터 없음, 0원)
    - 초기 운영 자금 = 월 임대료 × 3개월 (임시)
    점수 기준 (예산 ÷ 필요 자금): 0.7배 0점, 1배 70점, 1.3배 이상 90점 (100점 없음)."""
    name = "예산 대비 비용"
    if ctx is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    area = ctx.by_area_group.get((str(trdar), group))
    if area is None:
        return _item(name, None, None, "이 상권의 임대료 데이터가 없습니다.")
    if area.dong_rent is None:
        return _item(name, None, None, "이 상권의 행정동 임대료 데이터가 없습니다.")
    category = RIGHTS_CATEGORY_OF_GROUP[group]
    rights = ctx.rights_manwon.get(category)
    if rights is None:
        return _item(name, None, None, f"권리금 데이터({category})가 없습니다.")
    if store_size not in STORE_SIZE_AREA_M2:
        return _item(name, None, None, "매장 규모를 입력하지 않아 점수를 내지 않았습니다.")
    if budget_max is None or budget_max <= 0:
        return _item(name, None, None, "예산을 입력하지 않아 점수를 내지 않았습니다.")

    size_m2 = STORE_SIZE_AREA_M2[store_size]
    deposit = area.dong_rent * DEPOSIT_MONTHS
    interior = size_m2 * INTERIOR_WON_PER_M2
    right_fee = rights * 10_000
    equipment = EQUIPMENT_EXTRA_WON.get(group, 0)
    operating = area.dong_rent * OPERATING_MONTHS
    cost = deposit + interior + right_fee + equipment + operating
    ratio = budget_max / cost
    score = _budget_score(ratio)

    def man(won: float) -> str:
        """10만 원 단위로 줄여서 '약 N만원' 형태로 쓴다"""
        return f"약 {round(won / 100_000) * 10:,}만원"

    pct = round(ratio * 100)
    if ratio >= 1.0:
        verdict = f"약 {round((ratio - 1) * 100)}% 여유가 있습니다."
    else:
        verdict = f"약 {round((1 - ratio) * 100)}% 부족합니다."
    parts = [f"보증금 {man(deposit)}(12개월)", f"인테리어 {man(interior)}({store_size}규모 {size_m2}㎡)",
             f"권리금 {man(right_fee)}", f"초기 운영 자금 {man(operating)}(3개월)"]
    if equipment:
        parts.insert(2, f"설비 {man(equipment)}")
    basis = (f"입력하신 예산 {man(budget_max)}은 이 지역 평균 데이터 기준 필요 자금"
             f"(보증금, 권리금, 인테리어, 초기 운영 자금 포함, {man(cost)})의 약 {pct}%입니다. {verdict} "
             f"(내역: {' + '.join(parts)})")
    return _item(name, score, basis)


def competition(ctx: ContextData | None, trdar: int, group: str) -> dict:
    """같은 행정동 같은 업종 묶음의 점포 수를 행정동끼리 비교한다. 점포가 적을수록 점수가 높다.
    점수가 낮으면 주변에 비슷한 상권이 많다는 뜻이고, 매출 잠재력·시간대 점수를 깎는 데 쓴다."""
    name = "경쟁 환경"
    if ctx is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    area = ctx.by_area_group.get((str(trdar), group))
    if area is None or area.dong_code is None:
        return _item(name, None, None, "이 상권의 행정동 정보가 없어 점수를 내지 않았습니다.")
    dong = area.dong_code
    counts = {d: n for (d, g), n in ctx.dong_store_totals.items() if g == group}
    if dong not in counts:
        return _item(name, None, None, "같은 행정동의 같은 업종 점포 수 데이터가 없습니다.")
    mine = counts[dong]
    below = _percentile_below(counts, dong)  # 나보다 점포가 적은 행정동 비율
    basis = f"비슷한 업종 점포 {mine}개, 같은 업종 행정동 중 {below:.1f}%보다 많음"
    return _item(name, 100 - below, basis)


def stability(ctx: ContextData | None, trdar: int, group: str) -> dict:
    """운영 영업 개월 평균을 같은 업종 상권들과 비교한다. 서울 평균과 함께 보여준다."""
    name = "상권 안정성"
    if ctx is None:
        return _item(name, None, None, UNAVAILABLE_REASON[name])
    area = ctx.by_area_group.get((str(trdar), group))
    if area is None or area.operate_months is None or area.close_months is None:
        return _item(name, None, None, "이 상권의 운영·폐업 영업 개월 데이터가 없습니다.")
    operate = {t: a.operate_months for (t, g), a in ctx.by_area_group.items()
               if g == group and a.operate_months is not None}
    if str(trdar) not in operate:
        return _item(name, None, None, "같은 업종 상권의 운영 개월 데이터가 없습니다.")
    key = str(trdar)
    basis = (f"운영 평균 {area.operate_months:.1f}개월 (서울 평균 {area.seoul_operate_months:.1f}개월), "
             f"폐업 평균 {area.close_months:.1f}개월 (서울 평균 {area.seoul_close_months:.1f}개월)")
    return _item(name, _percentile_below(operate, key), basis)


def evaluate_items(repo: PredictionRepository, trdar: int, industry: str, group: str, cond: Condition,
                   ctx: ContextData | None = None, budget_max: int | None = None,
                   store_size: str | None = None, neighbor_avg: int | None = None,
                   neighbor_basis: str | None = None) -> list[dict]:
    """표의 항목 순서대로 6개 결과를 돌려준다. 예측 표는 소분류(industry), 상권 통계 기준은 묶음(group)을 쓴다."""
    items = [
        sales_potential(repo, trdar, industry, cond, neighbor_avg, neighbor_basis),
        budget_fit(ctx, trdar, group, budget_max, store_size),
        competition(ctx, trdar, group),
        customer_fit(repo, trdar, industry, cond),
        time_fit(ctx, trdar, group, cond),
        stability(ctx, trdar, group),
    ]
    sums = repo.group_area_sums(industry, cond)
    sales_above_avg = bool(neighbor_avg and neighbor_avg > 0 and trdar in sums and sums[trdar] >= neighbor_avg)
    return _apply_competition(items, sales_above_avg)


# 주변 경쟁이 심하면 깎는다. 경쟁 점수 0점이면 감점 최대, 100점이면 감점 없음 (기준 숫자, 팀 확정 전)
MAX_TIME_PENALTY = 0.30    # 시간대 적합성 최대 감점
MAX_SALES_PENALTY = 0.20   # 매출 잠재력 최대 감점: 예상매출이 주변 같은 업종 평균 이상일 때만 적용


def _apply_competition(items: list[dict], sales_above_avg: bool) -> list[dict]:
    comp_item = next(i for i in items if i["항목"] == "경쟁 환경")
    if comp_item["점수"] is None:
        return items
    comp = comp_item["점수"]
    rules = [("시간대 적합성", MAX_TIME_PENALTY, "주변 경쟁 반영")]
    if sales_above_avg:
        rules.append(("매출 잠재력", MAX_SALES_PENALTY,
                      "예상매출은 주변 평균 이상이지만 주변 경쟁 반영(이미 자리 잡은 같은 업종이 많음)"))
    for name, max_penalty, reason in rules:
        item = next(i for i in items if i["항목"] == name)
        if item["점수"] is None:
            continue
        raw = item["점수"]
        factor = 1 - max_penalty * (1 - comp / 100)
        item["점수"] = round(raw * factor, 1)
        item["근거"] = (f"{item['근거']}. {reason}: 경쟁 점수 {comp:.1f}점에 따라 "
                        f"{(1 - factor) * 100:.0f}% 감점 (감점 전 {raw:.1f}점)")
    return items


# 총점 가중치 (임시 값, 팀 확정 전). 점수가 있는 항목만 골라 가중 평균을 낸다.
TOTAL_WEIGHTS = {
    "매출 잠재력": 25,
    "예산 대비 비용": 20,
    "경쟁 환경": 15,
    "고객층 적합성": 15,
    "시간대 적합성": 15,
    "상권 안정성": 10,
}


def total_score(*, items: list[dict] | None = None) -> float | None:
    """총점 = 점수가 있는 항목의 가중 평균 (없는 항목의 가중치는 나머지 항목에 비례 배분)."""
    scored = [(TOTAL_WEIGHTS[i["항목"]], i["점수"]) for i in (items or []) if i.get("점수") is not None]
    if not scored:
        return None
    total_w = sum(w for w, _ in scored)
    return round(sum(w * v for w, v in scored) / total_w, 1)

