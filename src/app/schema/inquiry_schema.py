from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

from app.enum.inquiry_enum import InquiryType, InquiryStatus
from app.schema.user_schema import UserSummaryDTO
from app.schema.admin_schema import AdminSummaryDTO

# VO
class InquiryVO(BaseModel):
    inquiry_id: int
    inquiry_type: InquiryType
    inquiry_title: str
    inquiry_content: str
    inquiry_status: InquiryStatus = InquiryStatus.WAITING
    inquiry_answer: str | None = None
    inquiry_answered_at: datetime | None = None
    inquiry_created_at: datetime | None = None
    user_id: int
    inquiry_answered_by: int | None = None

    model_config = ConfigDict(from_attributes=True)


# DTO
# 문의 작성 (회원)
class InquiryCreateDTO(BaseModel):
    inquiry_type: InquiryType
    inquiry_title: str = Field(min_length=1, max_length=100)
    inquiry_content: str = Field(min_length=1, max_length=2000)  # 화면 기준 2,000자


# 문의 답변 작성 (관리자)
class InquiryAnswerDTO(BaseModel):
    inquiry_answer: str = Field(min_length=1)


# 내 문의 내역 한 줄 (회원)
class InquiryListResponseDTO(BaseModel):
    inquiry_id: int
    inquiry_type: InquiryType
    inquiry_title: str
    inquiry_status: InquiryStatus
    inquiry_created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# 문의 상세 (회원)
class InquiryDetailResponseDTO(InquiryListResponseDTO):
    inquiry_content: str
    inquiry_answer: str | None = None
    inquiry_answered_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# 문의 관리 목록 한 줄 (관리자)
class InquiryAdminListResponseDTO(InquiryListResponseDTO):
    user: UserSummaryDTO

    model_config = ConfigDict(from_attributes=True)


# 문의 상세 (관리자)
class InquiryAdminDetailResponseDTO(InquiryDetailResponseDTO):
    user: UserSummaryDTO
    answered_admin: AdminSummaryDTO | None = None

    model_config = ConfigDict(from_attributes=True)
