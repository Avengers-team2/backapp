from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

from app.enum.inquiry_enum import InquiryType, InquiryStatus


# ===== 요청 =====

# 경고 주기 (관리자)
class WarningCreateDTO(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # 앞뒤 공백 제거 후 길이 검사 (공백만 보내면 422)
    warning_reason: str = Field(..., min_length=1, max_length=500, description="경고 사유")


# 경고 취소 (억울한 경고)
class WarningCancelDTO(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # 앞뒤 공백 제거 후 길이 검사 (공백만 보내면 422)
    cancel_reason: str = Field(..., min_length=1, max_length=500, description="취소 사유")


# 정지 해제
class SanctionReleaseDTO(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # 앞뒤 공백 제거 후 길이 검사 (공백만 보내면 422)
    release_reason: str = Field(..., min_length=1, max_length=500, description="해제 사유")


# ===== 응답 =====

# 회원의 현재 제재 상태
class SanctionStateDTO(BaseModel):
    user_id: int
    warning_count: int = 0                 # 유효 경고 수
    sanction_level: int = 0                # 도달한 단계 (경고 수 // 3)
    is_suspended: bool = False             # 지금 정지 중인지
    is_permanent: bool = False             # 영구정지인지
    suspended_until: datetime | None = None  # 기간 정지 종료 일시
    released_at: datetime | None = None      # 마지막 해제 일시
    release_reason: str | None = None


# 회원용 내 정지 상태 (게시판 글쓰기 버튼 누를 때 팝업용)
class MySanctionDTO(BaseModel):
    is_suspended: bool = False               # 지금 정지 중인지
    is_permanent: bool = False               # 영구정지인지
    suspended_until: datetime | None = None  # 기간 정지 종료 일시 (영구정지·정지 아님이면 None)
    latest_reason: str | None = None         # 가장 최근 유효 경고 사유 (정지 중일 때만)


# 경고 주기 결과
class WarningResultDTO(BaseModel):
    warning_id: int
    user_id: int
    post_id: int
    newly_suspended: bool          # 이번 경고로 정지가 걸렸는지
    state: SanctionStateDTO


# 경고 내역 한 줄
class WarningItemDTO(BaseModel):
    warning_id: int
    post_id: int | None = None
    post_title: str | None = None
    warning_reason: str
    warning_created_at: datetime
    admin_name: str | None = None
    is_cancelled: bool = False
    cancelled_at: datetime | None = None
    cancel_reason: str | None = None
    cancelled_admin_name: str | None = None


# 제재 회원 목록 한 줄 (관리자 '제재 회원' 카테고리)
class SanctionUserListItemDTO(BaseModel):
    user_id: int
    user_nickname: str | None = None
    user_email: str
    user_status: str
    reported_post_count: int = 0     # 신고받은 글 수
    pending_inquiry_count: int = 0   # 답변 대기 중인 문의 수 (이의 신청 확인용)
    state: SanctionStateDTO


# 회원 문의 한 줄 (상세에서 이의 신청 확인용)
class SanctionInquiryItemDTO(BaseModel):
    inquiry_id: int
    inquiry_type: InquiryType
    inquiry_title: str
    inquiry_status: InquiryStatus
    inquiry_created_at: datetime


# 제재 회원 상세
class SanctionUserDetailDTO(BaseModel):
    user_id: int
    user_nickname: str | None = None
    user_email: str
    user_status: str
    state: SanctionStateDTO
    warnings: list[WarningItemDTO] = []
    inquiries: list[SanctionInquiryItemDTO] = []
