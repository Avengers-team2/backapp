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
    verdict: Literal["MATCH", "DIFF", "BIG_DIFF", "MISSING_IN_PLAN", "NO_DATA"] | None = None  # 있으면 화면이 이 판정을 우선 씀
    analysis_number: float | None = None            # 상권 분석 쪽 숫자
    plan_number: float | None = None                # 기획서 쪽 숫자
    unit: str | None = None                         # 숫자 단위 ("만 원" · "곳")
    diff_rate: float | None = None                  # 기획서 ÷ 상권 − 1 (%). 52 = 상권보다 52% 높음
    # 근거 점검 (모두 선택값). 숫자가 적합해도 근거가 빠졌으면 verdict 가 DIFF 가 된다
    plan_quote: str | None = None                   # 판정 근거가 된 기획서 원문 한 줄 (60자 이내)
    basis_missing: list[str] = Field(default_factory=list)  # 빠진 근거 이름 (예: ["좌석 수·회전율", "부가세 기준"])
    fix: str | None = None                          # 수정 방법 문장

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


# 상권 분석 비교 탭 전체
class AreaComparison(BaseModel):
    rows: list[AreaCompareRow] = Field(default_factory=list)
    highlights: list[AreaCompareHighlight] = Field(default_factory=list)
    insight: AreaCompareInsight | None = None
    detail_ready: bool = False                      # 상세 조건 비교가 채워졌는지 (detail 행이 1개 이상)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
