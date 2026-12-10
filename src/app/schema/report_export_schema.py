from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel  # JS 카멜 -> Snake로 변경해서 받기

from app.schema.report_compare_schema import AreaComparison

# VO
class ReportExportVO(BaseModel):
    export_id: int
    report_job_id: int
    export_file_path: str
    export_created_at: datetime | None = None
    export_result_json: dict | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# DTO
# 검토 보고서 PDF 다운로드 링크 응답
class ReportExportDownloadDTO(BaseModel):
    download_url: str       # S3 임시 다운로드 주소
    file_name: str          # 내려받을 파일 이름
    expires_in: int         # 링크 유효 시간(초)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# 결과 화면용 항목 점수 한 줄
class ReportResultItemDTO(BaseModel):
    item_key: str
    label: str              # 평가 항목 이름 (예: 시장성 및 고객 분석)
    short_label: str        # 카드용 짧은 이름 (예: 시장·고객)
    score: int              # 100점 환산 (1~5단계 × 20)
    grade: str              # 우수 / 보통 / 미흡 / 매우 미흡
    judgment: str
    strengths: list[str] = []
    gaps: list[str] = []

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ReportResultSuggestionDTO(BaseModel):
    priority: str           # 높음 / 보통 / 낮음
    problem: str
    action: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ReportResultFinanceDTO(BaseModel):
    label: str
    original: str | None = None
    formula: str | None = None
    result: str             # 일치 / 불일치 / 근거 누락
    # 내용 기준 적합성 (모두 선택값. 예전 결과에는 없다)
    fit: Literal["FIT", "REVIEW", "UNKNOWN"] | None = None   # 적합 / 검토 필요 / 확인 불가
    fit_reason: str | None = None                            # 짧은 한 줄 (예: "계산은 맞음 · 고정비·변동비 구분 없음")
    fix: str | None = None                                   # 수정 방법 문장
    # 근거 누락일 때 기획서에 실제로 없는 값과 안내 문장 (예전 결과에는 없어서 빈 목록 / null)
    missing_inputs: list[str] = []                           # 예: ["하루 고객 수", "월 영업일"]
    missing_note: str | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 내용 부족·불일치 안내 한 건 (백엔드 notices). 예전 결과에는 없음 → 빈 목록
class ReportResultNoticeDTO(BaseModel):
    type: str               # ITEM_MISSING / UNREADABLE_CONTENT / FINANCE_MISSING / FINANCE_MISMATCH / ITEM_TOO_SHORT / NO_NUMBERS / HEADING_MISMATCH
    item_key: str | None = None
    target: str             # 평가 항목 이름 또는 재무 검산 항목 이름
    message: str
    guide: str = ""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 기획서에서 빠졌거나 근거가 약한 평가 항목 한 줄 (예전 결과에는 없음 → 빈 목록)
class ReportResultItemNoticeDTO(BaseModel):
    item_key: str
    label: str
    guide: str              # "이런 내용을 적어 주세요" 한 문장

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 연결한 상권 분석의 세부 점수
class LinkedAnalysisSubScoresDTO(BaseModel):
    sales: float | None = None
    competition: float | None = None
    customer: float | None = None
    time: float | None = None
    closure: float | None = None
    stability: float | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 연결한 상권 분석에 사용자가 입력한 조건
class LinkedAnalysisInputsDTO(BaseModel):
    target_ages: str | None = None
    target_gender: str | None = None
    opening_time: str | None = None         # "09:00"
    closing_time: str | None = None
    operating_days: str | None = None
    is_franchise: bool | None = None
    franchise_brand: str | None = None
    store_size: str | None = None
    deposit_budget: int | None = None
    monthly_rent_max: int | None = None
    interior_budget_max: int | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 상권 적합도 카드의 지표 한 줄 (예: 주 고객층 / 20~30대)
class KeyIndicatorDTO(BaseModel):
    key: str
    label: str
    value: str
    note: str | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 기획서와 연결한 상권 분석 요약
class LinkedAnalysisDTO(BaseModel):
    analysis_id: int
    input_id: int                           # 결과 화면 주소용 (analysis_id 아님)
    area_code: str                          # 상권 코드 (input_trdar_cd)
    area_name: str | None = None            # 상권 이름 (예: 역삼역), 못 찾으면 null
    region: str
    industry: str                           # 업종 이름 (예: 양식음식점)
    industry_code: str | None = None        # 업종 코드 (예: CS100004)
    saved_at: datetime | None = None
    score: float | None = None              # 종합 적합도
    grade: str | None = None
    sub_scores: LinkedAnalysisSubScoresDTO
    predicted_sales: int | None = None
    predict_quarter: str | None = None
    inputs: LinkedAnalysisInputsDTO
    key_indicators: list[KeyIndicatorDTO] = []   # 계산할 수 없으면 빈 배열

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 결과 화면 응답 (GET /reports/jobs/{id}/result)
class ReportResultDTO(BaseModel):
    report_job_id: int
    file_name: str                  # 원본 기획서 이름
    file_type: str                  # pdf / docx
    business_item: str              # 사업 아이템 한 줄 요약 (화면 제목용)
    reviewed_at: datetime | None    # 검토 완료 일시
    total_score: int | None         # 종합 점수 (100점)
    total_grade: str | None = None  # 종합 등급 (우수 / 보통 / 미흡 / 매우 미흡)
    summary: str
    key_strengths: list[str] = []
    items: list[ReportResultItemDTO] = []
    suggestions: list[ReportResultSuggestionDTO] = []
    finance_checks: list[ReportResultFinanceDTO] = []
    # 아래 다섯은 예전 결과에는 없다 (기본값이면 화면은 이전과 같게 나온다)
    notices: list[ReportResultNoticeDTO] = []                # 유형별 안내 통합 목록 (화면 박스·팝업이 이것을 쓴다)
    missing_items: list[ReportResultItemNoticeDTO] = []      # 기획서에서 찾지 못한 항목
    short_items: list[ReportResultItemNoticeDTO] = []        # 항목 키워드는 있으나 한두 문장뿐이라 평가하기 어려운 항목
    weak_items: list[ReportResultItemNoticeDTO] = []         # 문단은 있으나 숫자·기간 근거가 없는 항목
    finance_empty: bool = False                              # 재무 값이 하나도 없음 → 검산 카드 대신 안내
    finance_checklist: list[str] = []                        # finance_empty 일 때 적어야 할 값 목록
    finance_missing_summary: str | None = None               # "재무 검산 7개 중 N개는 기획서에 값이 없어 …"
    final_opinion: str = ""
    pdf_file_name: str              # 검토 보고서 PDF 이름
    pdf_size: int | None = None     # 검토 보고서 PDF 용량(바이트)
    original_url: str | None = None # 원본 미리보기 주소 (PDF만, 1시간 유효)
    pdf_preview_url: str | None = None  # 검토 보고서 PDF 미리보기 주소 (inline, 1시간 유효)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 아래 둘은 상권 분석을 연결하지 않았으면 null
    linked_analysis: LinkedAnalysisDTO | None = None
    area_comparison: AreaComparison | None = None
