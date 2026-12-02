from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

from app.enum.post_report_enum import PostReportReason, PostReportStatus
from app.schema.user_schema import UserSummaryDTO
from app.schema.admin_schema import AdminSummaryDTO

# VO
class PostReportVO(BaseModel):
    post_report_id: int
    post_report_reason: PostReportReason
    post_report_detail: str | None = None
    post_report_status: PostReportStatus = PostReportStatus.PENDING
    post_report_created_at: datetime | None = None
    post_report_processed_at: datetime | None = None
    user_id: int
    post_id: int
    post_report_processed_by: int | None = None

    model_config = ConfigDict(from_attributes=True)


# DTO
# 게시글 신고 (회원)
class PostReportCreateDTO(BaseModel):
    post_report_reason: PostReportReason
    post_report_detail: str | None = Field(default=None, max_length=500)  # 화면 기준 500자


# 신고 처리 (관리자)
class PostReportProcessDTO(BaseModel):
    post_report_status: PostReportStatus


# 신고 결과 응답 (회원)
class PostReportResponseDTO(BaseModel):
    post_report_id: int
    post_id: int
    post_report_reason: PostReportReason
    post_report_status: PostReportStatus
    post_report_created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# 신고된 글 요약 (관리자 신고 목록에서 글 제목 표시용)
class PostReportPostSummaryDTO(BaseModel):
    post_id: int
    post_title: str

    model_config = ConfigDict(from_attributes=True)


# 신고 목록 한 줄 (관리자)
class PostReportAdminResponseDTO(PostReportResponseDTO):
    post_report_detail: str | None = None
    post_report_processed_at: datetime | None = None
    user: UserSummaryDTO                         # 신고한 회원
    post: PostReportPostSummaryDTO               # 신고된 글
    processed_admin: AdminSummaryDTO | None = None

    model_config = ConfigDict(from_attributes=True)
