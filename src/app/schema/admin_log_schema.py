from datetime import datetime
from pydantic import BaseModel

from app.enum.admin_log_enum import AdminLogAction, AdminLogTarget


# 관리자 작업 기록 한 줄
class AdminLogResponseDTO(BaseModel):
    action: AdminLogAction        # 작업 종류
    acted_at: datetime            # 작업 일시
    admin_id: int
    admin_name: str               # 작업한 관리자 이름
    target_type: AdminLogTarget   # 대상 종류
    target_id: int                # 대상 id (회원·글·문의·공지)
    detail: str | None = None     # 사유·제목·처리 결과 등
