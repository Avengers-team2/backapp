from app.schema.report_compare_schema import AreaCompareHighlight, AreaCompareRow


def build_detail_comparison(
    plan_text: str, analysis, analysis_input
) -> tuple[list[AreaCompareRow], list[AreaCompareHighlight], dict | None]:
    """팀장님 작성 예정: 기획서 글에서 타겟 연령대·성별·운영 시간·창업 예산·예상 월매출·프랜차이즈를 뽑아
    상권 분석 값과 비교한 행(group='detail'), 확인해 볼 차이, 종합 인사이트를 돌려준다.

    입력
      plan_text       : 기획서에서 뽑은 전체 글
      analysis        : app.model.analysis_model.Analysis (점수, 예상 매출, analysis_result_detail JSON)
      analysis_input  : app.model.analysis_input.AnalysisInput (타겟 연령·성별, 운영 시간, 예산 등 입력값)

    돌려주는 값 (순서대로)
      1) list[AreaCompareRow]       group="detail" 인 행들. result 는 "MATCH" | "DIFF" | "MISSING"
      2) list[AreaCompareHighlight] '확인해 볼 차이' 카드들
      3) dict | None                종합 인사이트 {"title": str, "text": str}, 없으면 None

    아직 구현 전이므로 빈 값을 돌려준다. (이 경우 areaComparison.detailReady = false)
    """
    return [], [], None
