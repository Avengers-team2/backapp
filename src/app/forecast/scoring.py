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
                    neighbor_avg: int | None = None) -> dict:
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
        compare = f"주변 같은 업종 상권 평균 {_won(neighbor_avg)} 대비 {abs(diff):.0f}% {direction}"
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

def budget_fit(ctx: ContextData | None, trdar: int, group: str, budget_max: int | None,
               store_size: str | None = None) -> dict:
    """추정 창업비용 = 보증금 + 인테리어 + 권리금.
    - 보증금 = 행정동 임대료 × 매장 대표 면적 × 12개월
    - 인테리어 = 매장 대표 면적 × 단가 (임시 가정)
    - 권리금 = 업종 대분류 평균 (만원 → 원)
    점수 기준 (예산 ÷ 추정 비용): 0.5배 이하 0점, 1배 50점, 1.5배 이상 100점 (사이는 직선)."""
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
    deposit = area.dong_rent * size_m2 * DEPOSIT_MONTHS
    interior = size_m2 * INTERIOR_WON_PER_M2
    right_fee = rights * 10_000
    cost = deposit + interior + right_fee
    ratio = budget_max / cost
    score = max(0.0, min(100.0, (ratio - 0.5) / 1.0 * 100))

    if ratio >= 1.5:
        verdict = "여유 있음"
    elif ratio >= 1.0:
        verdict = "감당 가능 (빠듯함)"
    else:
        verdict = "부족함"
    def man(won: float) -> str:
        """10만 원 단위로 줄여서 '약 N만원' 형태로 쓴다"""
        return f"약 {round(won / 100_000) * 10:,}만원"

    detail = (f"추정 창업비용 {man(cost)} = 보증금 {man(deposit)}(12개월) "
              f"+ 인테리어 {man(interior)}({store_size}규모 {size_m2}㎡) "
              f"+ 권리금 {man(right_fee)}")
    basis = f"예산 {man(budget_max)}, {verdict}. {detail}"
    return _item(name, score, basis)


def competition(ctx: ContextData | None, trdar: int, group: str) -> dict:
    """같은 행정동 같은 업종 묶음의 점포 수를 행정동끼리 비교한다. 점포가 적을수록 점수가 높다."""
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


def evaluate_items(repo: PredictionRepository, trdar: int, group: str, cond: Condition,
                   ctx: ContextData | None = None, budget_max: int | None = None,
                   store_size: str | None = None, neighbor_avg: int | None = None) -> list[dict]:
    """표의 항목 순서대로 6개 결과를 돌려준다. 데이터가 없는 항목은 점수 None 과 사유를 넣는다."""
    items = [
        sales_potential(repo, trdar, group, cond, neighbor_avg),
        budget_fit(ctx, trdar, group, budget_max, store_size),
        competition(ctx, trdar, group),
        customer_fit(repo, trdar, group, cond),
        time_fit(ctx, trdar, group, cond),
        stability(ctx, trdar, group),
    ]
    return _apply_competition(items)


# 시간대 점수는 주변 경쟁이 심하면 깎는다. 경쟁 점수 0점이면 30% 감점, 100점이면 감점 없음 (기준 숫자, 팀 확정 전)
MAX_COMPETITION_PENALTY = 0.30


def _apply_competition(items: list[dict]) -> list[dict]:
    time_item = next(i for i in items if i["항목"] == "시간대 적합성")
    comp_item = next(i for i in items if i["항목"] == "경쟁 환경")
    if time_item["점수"] is None or comp_item["점수"] is None:
        return items
    raw = time_item["점수"]
    comp = comp_item["점수"]
    factor = 1 - MAX_COMPETITION_PENALTY * (1 - comp / 100)
    time_item["점수"] = round(raw * factor, 1)
    time_item["근거"] = (f"{time_item['근거']}. 주변 경쟁 반영: 경쟁 점수 {comp:.1f}점에 따라 "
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

