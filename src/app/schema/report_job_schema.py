from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel  # JS 카멜 -> Snake로 변경해서 받기

from app.enum.report_enum import ReportStatus

# VO
class ReportJobVO(BaseModel):
    report_job_id: int
    user_id: int
    report_job_file_name: str
    report_job_file_type: str
    report_job_file_size: int
    report_job_file_path: str
    report_job_created_at: datetime | None = None
    report_job_completed_at: datetime | None = None
    report_job_status: ReportStatus = ReportStatus.PENDING
    report_job_error_message: str | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


# DTO
# 업로드·상태 조회·목록 응답 (파일 저장 경로와 해시는 화면에 내보내지 않는다)
class ReportJobResponseDTO(BaseModel):
    report_job_id: int
    report_job_file_name: str
    report_job_file_type: str
    report_job_file_size: int
    report_job_page_count: int | None = None
    report_job_status: ReportStatus
    report_job_error_message: str | None = None
    report_job_created_at: datetime | None = None
    report_job_completed_at: datetime | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)



# 검토 시작(202) 응답: 기존 job 필드 + 안내 문구 (없으면 빈 배열)
class ReportStartResponseDTO(ReportJobResponseDTO):
    area_notices: list[str] = Field(default_factory=list)
    reused: bool = False   # True면 같은 파일·같은 상권으로 끝난 검토를 그대로 돌려준 것 (report_job_id는 그 검토 번호)


# 검토 시작 요청 (본문은 선택. 상권 분석을 연결할 때만 보낸다)
class ReportStartRequestDTO(BaseModel):
    analysis_id: int | None = None
    force: bool = False

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 연결한 상권 분석 목록 한 줄
class ReportAnalysisOptionDTO(BaseModel):
    analysis_id: int
    title: str                          # 예: "가로수길 · 양식음식점"
    region: str                         # 예: "강남구 신사동"
    region_detail: str | None = None    # 예: "가로수길" (상권 이름)
    industry_code: str                  # 예: "CS100004"
    industry_name: str                  # 예: "양식음식점"
    score: float | None = None          # 종합 점수 (소수점 그대로, 없으면 null)
    created_at: datetime | None = None
    comparable: bool = True             # 기획서와 상권 비교(B 양식)를 만들 수 있는지 (매출·점포 수 등 필수 값이 있는지)
    not_comparable_reason: str | None = None   # comparable=false 일 때 사유 (예: "이 업종의 매출 데이터 없음")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 409 응답 data (기획서와 연결한 상권이 다를 때)
class AreaMismatchDTO(BaseModel):
    plan_region: str
    plan_industry: str
    analysis_region: str
    analysis_industry: str
    region_mismatch: bool
    industry_mismatch: bool

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# 409 응답 data (상권 연결 없이 시작하는데 기획서의 항목·재무 내용이 부족할 때). 키는 명세대로 snake_case 그대로 내린다
class PlanItemStatusDTO(BaseModel):
    key: str
    label: str
    enough: bool


class PlanInsufficientDTO(BaseModel):
    kind: str = "plan_insufficient"
    items: list[PlanItemStatusDTO]
    finance_note: str | None = None
