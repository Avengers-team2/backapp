"""상권 연결 보고서 파이프라인(AI 검토 이후 단계)을 서버·Gemini·DB 없이 돌려 보는 테스트용 도우미.
run_report_review 의 3단계(상권 비교 → 점수 반영 → 개선 제안 → 최종 의견 → PDF)를 같은 함수로 순서대로 부른다."""
import copy
from types import SimpleNamespace
from typing import get_args

from app.schema.report_compare_schema import AreaCompareRow
from app.schema.report_ai_schema import Evidence, ItemKey, ItemReview, ReportAiLlmOutput, ReportAiResult, Suggestion
from app.service.analysis_insights import _result_detail
from app.util.report_area_compare_util import build_area_suggestions
from app.util.report_area_rows_util import assemble_comparison, build_area_detail
from app.util.report_finance_extract_util import extract_finance
from app.util.report_finance_fit_util import build_finance_fit
from app.util.report_finance_util import build_finance_checks, build_finance_suggestions, build_grades, calc_total_score, total_to_grade
from app.util.report_final_opinion_util import add_area_scope_to_opinion, build_opinion_draft
from app.util.report_paragraph_util import split_finance_paragraphs
from app.util.report_pdf_util import build_report_pdf
from app.util.report_score_util import apply_area_adjustment, apply_finance_cap, apply_verification_caps
from tests.fixture_util import load_fixture_text

TRDAR, INDUSTRY = "3110759", "CS100010"   # 문래예술촌(문래창작촌) · 커피-음료


def real_detail() -> dict:
    return copy.deepcopy(_result_detail(TRDAR, INDUSTRY))


def distort(detail: dict) -> dict:
    """T3 왜곡 fixture: 매출을 실데이터의 1/3로 줄이고, 피크 시간대를 06~11시로, 매출 1위 요일을 월요일로 바꾼다."""
    d = copy.deepcopy(detail)
    for key in ("sales_by_weekday", "sales_by_hour", "customer_by_age", "customer_by_gender"):
        d[key] = {k: v / 3 for k, v in d[key].items()}
    # 시간대: 값이 큰 순서대로 06~11 · 00~06 · 21~24 · 17~21 · 11~14 · 14~17 에 다시 배정 → 피크 06~11, 상위 2구간에 기획서 시간대(14~17)가 없다
    values = sorted(d["sales_by_hour"].values(), reverse=True)
    d["sales_by_hour"] = dict(zip(["06~11", "00~06", "21~24", "17~21", "11~14", "14~17"], values))
    days = d["sales_by_weekday"]
    top = max(days, key=days.get)
    days["월"], days[top] = days[top], days["월"]
    return d


def remove_optional(detail: dict) -> dict:
    """T4: 선택 필드(연령·요일, 유동인구 대체값 포함)를 모두 없앤다."""
    d = copy.deepcopy(detail)
    d["customer_by_age"], d["sales_by_weekday"] = {}, {}
    d["foot_traffic"] = {"hour": d["foot_traffic"]["hour"]}
    return d


def run(detail: dict | None = None, plan_text: str | None = None, pdf: bool = False, item_samples: dict | None = None) -> dict:
    """item_samples: {item_key: (점수 1~5, 평가 의견)} — 디자인 확인용으로 항목 점수·평가 의견을 실제처럼 채울 때 쓴다."""
    text = plan_text or load_fixture_text()
    detail = detail or real_detail()
    finance = extract_finance([(s, p) for _, s, p in split_finance_paragraphs(text)])
    checks = build_finance_checks(finance)
    samples = item_samples or {}
    items = [ItemReview(item_key=k, score=samples.get(k, (4, "테스트"))[0], evidence=Evidence(judgment=samples.get(k, (4, "테스트"))[1]),
                        strengths=["강점"], gaps=[]) for k in get_args(ItemKey)]
    llm = ReportAiLlmOutput(status="OK", unavailable_reason="", guide="", business_item="커피", startup_type="x", summary="s",
                            key_strengths=[], items=items, finance=finance, suggestions=build_finance_suggestions(checks), final_opinion="")
    result = ReportAiResult(llm=llm, grades=build_grades(items), total_score=calc_total_score(items),
                            total_grade=total_to_grade(calc_total_score(items)), finance_checks=checks)
    result = apply_finance_cap(result)
    result = apply_verification_caps(result, text)
    analysis = SimpleNamespace(analysis_data_quarter="20254", analysis_predict_quarter="20261", analysis_result_detail=detail)
    built = build_area_detail(text, analysis, "문래예술촌(문래창작촌)", "커피-음료", finance)
    out = dict(text=text, finance=finance, result=result, built=built, area=None, adjustment=None)
    if built["reason"]:   # 필수 필드 없음 → 상권 미연결(A 양식)과 같은 흐름
        finance_fit = build_finance_fit(finance, checks, text)
        result.llm.final_opinion = add_area_scope_to_opinion(build_opinion_draft(result, text, None, finance_fit), False)
        out.update(opinion=result.llm.final_opinion, finance_fit=finance_fit)
        if pdf:
            out["pdf"] = build_report_pdf(result, "문래로스터스 사업계획서.docx", finance_fit=finance_fit)
        return out
    # 서비스(build_area_comparison)가 만드는 필수 조건 행 (지역·업종)과 같은 모양
    required = [
        AreaCompareRow(group="required", key="region", label="지역", analysis_value="영등포구 문래동", analysis_note="문래예술촌(문래창작촌)",
                       plan_value="영등포구 문래동3가", result="MATCH"),
        AreaCompareRow(group="required", key="industry", label="업종", analysis_value="커피-음료", plan_value="커피 전문점", result="MATCH")]
    area = assemble_comparison(required, built).model_dump(mode="json", by_alias=True)
    out["area"] = area
    base_total = result.total_score
    out["adjustment"] = apply_area_adjustment(result, area)
    extra = [Suggestion(**s) for s in build_area_suggestions(area["rows"], recalc=area.get("recalc"))]
    prio = {"높음": 0, "보통": 1, "낮음": 2}
    result.llm.suggestions = sorted(result.llm.suggestions + extra, key=lambda s: (prio[s.priority], not s.problem.startswith("[상권]")))
    finance_fit = build_finance_fit(finance, checks, text)
    opinion = add_area_scope_to_opinion(build_opinion_draft(result, text, area, finance_fit), True)
    result.llm.final_opinion = opinion
    out.update(opinion=opinion, base_total=base_total, finance_fit=finance_fit)
    if pdf:
        out["pdf"] = build_report_pdf(result, "문래로스터스 사업계획서.docx", finance_fit=finance_fit, area_comparison=area,
                                      area_adjustment=out["adjustment"], data_quarter=area["baseQuarterLabel"], predict_quarter=area["forecastQuarterLabel"])
    return out
