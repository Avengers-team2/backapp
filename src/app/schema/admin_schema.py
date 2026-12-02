from datetime import datetime
from pydantic import BaseModel, ConfigDict

# VO
class AdminVO(BaseModel):
    admin_id: int
    admin_login_id: str
    admin_password: str
    admin_name: str
    admin_created_at: datetime | None = None
    admin_last_login_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# DTO
# 관리자 로그인 요청 (POST /admin/login)
class AdminLoginRequestDTO(BaseModel):
    admin_login_id: str
    admin_password: str


# 관리자 정보 응답 (비밀번호 제외)
class AdminResponseDTO(BaseModel):
    admin_id: int
    admin_login_id: str
    admin_name: str
    admin_last_login_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# 관리자 JWT 토큰에 담는 정보
class AdminClaimDTO(BaseModel):
    admin_id: int
    admin_login_id: str


# 목록 등에서 쓰는 관리자 요약 (답변자·처리자 표시용)
class AdminSummaryDTO(BaseModel):
    admin_id: int
    admin_name: str

    model_config = ConfigDict(from_attributes=True)
