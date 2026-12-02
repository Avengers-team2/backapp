from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

# VO
class NoticeVO(BaseModel):
    notice_id: int
    admin_id: int
    notice_title: str
    notice_content: str
    notice_is_pinned: bool = False
    notice_view_count: int = 0
    notice_created_at: datetime | None = None
    notice_updated_at: datetime | None = None
    notice_deleted_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


# DTO
# 공지 작성 (관리자)
class NoticeCreateDTO(BaseModel):
    notice_title: str = Field(min_length=1, max_length=200)
    notice_content: str = Field(min_length=1)
    notice_is_pinned: bool = False


# 공지 수정 (관리자)
class NoticeUpdateDTO(BaseModel):
    notice_title: str = Field(min_length=1, max_length=200)
    notice_content: str = Field(min_length=1)
    notice_is_pinned: bool = False


# 공지 목록 한 줄
class NoticeListResponseDTO(BaseModel):
    notice_id: int
    notice_title: str
    notice_is_pinned: bool
    notice_view_count: int
    notice_created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# 공지 상세
class NoticeDetailResponseDTO(NoticeListResponseDTO):
    notice_content: str
    notice_updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)
