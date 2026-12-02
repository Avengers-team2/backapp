from datetime import datetime
from pydantic import BaseModel, ConfigDict

from app.enum.post_enum import PostCategoryEnum
from app.enum.post_report_enum import PostReportStatus
from app.schema.user_schema import UserSummaryDTO


# 관리자 글 관리 목록 한 줄
class AdminPostListResponseDTO(BaseModel):
    post_id: int
    post_category: PostCategoryEnum
    post_title: str
    post_view_count: int | None = 0
    post_created_at: datetime
    user: UserSummaryDTO          # 작성자

    report_count: int = 0          # 받은 신고 수 (전체)
    pending_report_count: int = 0  # 아직 처리 안 한 신고 수 (> 0 이면 화면에 "신고됨")

    model_config = ConfigDict(from_attributes=True)


# 신고 처리 요청 (관리자)
class AdminReportProcessDTO(BaseModel):
    post_report_status: PostReportStatus  # RESOLVED(처리 완료) 또는 REJECTED(반려)
