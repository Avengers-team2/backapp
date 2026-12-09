from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel  # snake_case -> camelCase 응답


# 상권 비교 표의 한 줄 (기획서 내용 vs 연결한 상권 분석)
class AreaCompareRow(BaseModel):
    group: Literal["required", "detail"]            # required: 지역·업종(필수 조건), detail: 상세 조건
    key: str                                        # 줄 구분용 키 (예: region, industry, targetAges)
    label: str                                      # 화면에 보일 이름 (예: 지역, 업종)
    analysis_value: str                             # 상권 분석 쪽 값
    analysis_note: str | None = None                # 상권 분석 쪽 보충 설명
    plan_value: str | None = None                   # 기획서 쪽 값 (못 찾으면 null)
    plan_note: str | None = None                    # 기획서 쪽 보충 설명
    result: Literal["MATCH", "DIFF", "MISSING"]     # 일치 / 차이 / 기획서에 없음
    diff_text: str | None = None                    # 차이 표시 (예: "+52%", 없으면 null)
    # 아래는 숫자 항목(월매출·점포 수 등)의 막대·판정용. 글 항목이거나 옛 결과에는 없다 (모두 선택값)
    # MATCH=적합 / SUPPLEMENT=보완 / DIFF=검토 필요 / BIG_DIFF=최우선 (SUPPLEMENT 는 2026-12 추가)
    verdict: Literal["MATCH", "SUPPLEMENT", "DIFF", "BIG_DIFF", "MISSING_IN_PLAN", "NO_DATA"] | None = None  # 있으면 화면이 이 판정을 우선 씀
    analysis_number: float | None = None            # 상권 분석 쪽 숫자
    plan_number: float | None = None                # 기획서 쪽 숫자
    unit: str | None = None                         # 숫자 단위 ("만 원" · "곳")
    diff_rate: float | None = None                  # 기획서 ÷ 상권 − 1 (%). 52 = 상권보다 52% 높음
    # 근거 점검 (모두 선택값). 숫자가 적합해도 근거가 빠졌으면 verdict 가 DIFF 가 된다
    plan_quote: str | None = None                   # 판정 근거가 된 기획서 원문 한 줄 (60자 이내)
    basis_missing: list[str] = Field(default_factory=list)  # 빠진 근거 이름 (예: ["좌석 수·회전율", "부가세 기준"])
    fix: str | None = None                          # 수정 방법 문장
    # 상권 비교 규칙 개편(2026-12)에서 추가. 모두 선택값
    grade: Literal["적합", "보완", "검토 필요", "최우선"] | None = None  # 판정 이름 (verdict 와 짝)
    basis: str | None = None                        # 상권 값의 기준: "매출 기준" / "유동인구 기준"
    formula: str | None = None                      # 계산식 (입력값 + 수식 + 결과)
    plan_section: str | None = None                 # 기획서 값을 읽은 섹션 (예: "3-2")
    gap_text: str | None = None                     # 괴리 크기 표시 (예: "3.8배 (+282%)")
    flags: list[str] = Field(default_factory=list)  # 항목 감점 규칙용 표시 (closed_on_top_day · close_no_response)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 오른쪽 '확인해 볼 차이'
class AreaCompareHighlight(BaseModel):
    key: str
    title: str
    text: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 종합 인사이트 한 덩어리
class AreaCompareInsight(BaseModel):
    title: str
    text: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 상권 평균 매출을 기획서 비용 구조에 넣어 다시 계산한 결과 (모든 값은 코드로 계산, 문자열은 입력값 + 수식 + 결과)
class AreaRecalc(BaseModel):
    sales_won: float                                # 상권 점포당 월평균 매출 (원)
    sales_text: str                                 # "641만 원"
    sales_formula: str                              # "1,193,038,262원 ÷ 3개월 ÷ 62곳 = 641만 원"
    variable_cost_ratio: float                      # 기획서 변동비율 (0.3)
    fixed_cost_won: float
    profit_won: float                               # 재산정 월 순이익 (음수 가능)
    profit_text: str                                # "-475만 원"
    profit_formula: str
    payback_months: float | None = None             # 회수 불가면 null
    payback_text: str                               # "회수 불가" / "약 6.4개월"
    payback_formula: str
    break_even_won: float
    break_even_text: str
    break_even_formula: str
    break_even_gap: float | None = None             # 상권 평균 ÷ 손익분기 (1 미만 = 손익분기 미달)
    break_even_gap_text: str
    summary: str                                    # 한 줄 요약 (개선 제안·최종 의견에 그대로 쓴다)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AreaFitPart(BaseModel):
    key: str
    label: str
    grade: str
    weight: float                                   # 설정 파일 가중치
    points: float                                   # 등급 점수

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 상권 적합도 점수 (상권을 연결했을 때만. 완성도 점수와 별개)
class AreaFit(BaseModel):
    score: int                                      # 0~100
    parts: list[AreaFitPart] = Field(default_factory=list)
    formula: str                                    # "(40×0 + 20×60 + …) ÷ 100 = 49"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 상권 분석 비교 탭 전체
class AreaComparison(BaseModel):
    rows: list[AreaCompareRow] = Field(default_factory=list)
    highlights: list[AreaCompareHighlight] = Field(default_factory=list)
    insight: AreaCompareInsight | None = None
    detail_ready: bool = False                      # 상세 조건 비교가 채워졌는지 (detail 행이 1개 이상)
    recalc: AreaRecalc | None = None                # 상권 평균 기준 재산정 (재무 정보가 있을 때)
    fit: AreaFit | None = None                      # 상권 적합도 점수
    base_quarter_label: str | None = None           # "2025년 4분기"
    forecast_quarter_label: str | None = None       # "2026년 1분기"

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
