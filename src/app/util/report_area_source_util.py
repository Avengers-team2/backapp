import logging
from dataclasses import dataclass, field

from app.util.report_area_util import ensure_log_output

# 상권 비교에 쓰는 상권 값을 저장된 분석(analysis_result_detail)에서 모아 한 덩어리로 만든다.
#  필수 필드(상권명·업종명·기준 분기·예측 분기·분기 매출 합계·점포 수)가 없으면 None → 호출한 쪽이 A 양식(상권 미연결)으로 폴백한다.
#  선택 필드(개업·폐업·연령·성별·요일·시간대·프랜차이즈)는 없으면 그 값만 None 으로 두고, 해당 비교 행은 만들지 않는다.
#  분기 매출 합계 = 요일별 매출 금액의 합 (당월_매출_금액과 같은 값. 이름과 달리 3개월 합계이고 상권×업종 구역 합계다)

log = ensure_log_output(logging.getLogger("report_area_source"))


@dataclass
class AreaStat:
    area_name: str
    industry_name: str
    base_quarter: str
    forecast_quarter: str
    quarter_sales_total: float
    store_count: float
    open_count: float | None = None
    close_count: float | None = None
    franchise_count: float | None = None
    sales_by_age: dict = field(default_factory=dict)      # 매출 기준
    sales_by_gender: dict = field(default_factory=dict)
    sales_by_weekday: dict = field(default_factory=dict)
    sales_by_hour: dict = field(default_factory=dict)
    traffic_by_age: dict = field(default_factory=dict)    # 유동인구 기준
    traffic_by_weekday: dict = field(default_factory=dict)
    traffic_by_hour: dict = field(default_factory=dict)


def _num(v) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n else None


def _clean(d) -> dict:
    return {str(k): n for k, v in (d or {}).items() if (n := _num(v)) is not None} if isinstance(d, dict) else {}


def _detail_dict(analysis) -> dict:
    detail = getattr(analysis, "analysis_result_detail", None)
    detail = detail if isinstance(detail, dict) else {}
    inner = detail.get("analysis_result_detail")
    if isinstance(inner, dict):
        detail = {**detail, **inner}
    return detail


def _required_values(analysis, area_name: str | None, industry_name: str | None):
    """필수 필드 판정의 단일 기준. (detail, 요일별 매출, 시간대별 매출, 분기 매출 합계, 점포 수, 빠진 필드 목록)"""
    detail = _detail_dict(analysis)
    sales_by_weekday = _clean(detail.get("sales_by_weekday"))
    sales_by_hour = _clean(detail.get("sales_by_hour"))
    # 분기 매출 합계: 요일별 합 (없으면 시간대별 합). 두 값은 같은 총액을 나눈 것이다
    total = sum(sales_by_weekday.values()) if sales_by_weekday else (sum(sales_by_hour.values()) if sales_by_hour else None)
    store_count = _num(detail.get("store_count"))

    missing = []
    if not area_name:
        missing.append("상권명")
    if not industry_name:
        missing.append("업종명")
    if not getattr(analysis, "analysis_data_quarter", None):
        missing.append("기준 분기")
    if not getattr(analysis, "analysis_predict_quarter", None):
        missing.append("예측 분기")
    if not total or total <= 0:
        missing.append("분기 매출 합계")
    if store_count is None:
        missing.append("점포 수")
    return detail, sales_by_weekday, sales_by_hour, total, store_count, missing


def check_comparable(analysis, area_name: str | None, industry_name: str | None) -> tuple[bool, str | None]:
    """상권 기반(B) 비교를 만들 수 있는지. (가능 여부, 불가 사유). 목록·검토 시작에서 쓰며 로그는 남기지 않는다."""
    *_, missing = _required_values(analysis, area_name, industry_name)
    if not missing:
        return True, None
    if "분기 매출 합계" in missing or "점포 수" in missing:
        return False, "이 업종의 매출 데이터 없음"
    return False, "상권 정보가 부족해 비교할 수 없음"


def load_area_stat(analysis, area_name: str | None, industry_name: str | None) -> tuple[AreaStat | None, str | None]:
    """(상권 값, 실패 사유). 실패 사유가 있으면 상권 값은 None."""
    detail, sales_by_weekday, sales_by_hour, total, store_count, missing = _required_values(analysis, area_name, industry_name)
    trend = detail.get("open_close_trend") or []
    last = trend[-1] if trend and isinstance(trend[-1], dict) else {}
    traffic = detail.get("foot_traffic") or {}

    if missing:
        reason = "필수 필드 없음: " + ", ".join(missing)
        log.warning("상권 값을 만들 수 없어 A 양식으로 폴백: %s", reason)
        return None, reason

    hour_total = sum(sales_by_hour.values())
    if hour_total and sales_by_weekday and abs(hour_total - total) > 1:
        log.warning("요일별 매출 합(%s)과 시간대별 매출 합(%s)이 다름", f"{total:,.0f}", f"{hour_total:,.0f}")
    stat = AreaStat(
        area_name=area_name, industry_name=industry_name,
        base_quarter=str(analysis.analysis_data_quarter), forecast_quarter=str(analysis.analysis_predict_quarter),
        quarter_sales_total=total, store_count=store_count,
        open_count=_num(last.get("open")), close_count=_num(last.get("close")),
        franchise_count=_num(detail.get("franchise_count")),
        sales_by_age=_clean(detail.get("customer_by_age")), sales_by_gender=_clean(detail.get("customer_by_gender")),
        sales_by_weekday=sales_by_weekday, sales_by_hour=sales_by_hour,
        traffic_by_age=_clean(traffic.get("age")), traffic_by_weekday=_clean(traffic.get("weekday")),
        traffic_by_hour=_clean(traffic.get("hour")),
    )
    log.info("상권 값: %s · %s · 기준 %s · 분기 매출 %s · 점포 %s · 개업 %s 폐업 %s", area_name, industry_name, stat.base_quarter,
             f"{total:,.0f}", f"{store_count:,.0f}", stat.open_count, stat.close_count)
    return stat, None
