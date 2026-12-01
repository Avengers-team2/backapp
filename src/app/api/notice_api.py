from fastapi import APIRouter, Depends, Query

from app.schema.common_schema import ApiResponseDTO, PageResponseDTO
from app.schema.notice_schema import NoticeListResponseDTO, NoticeDetailResponseDTO
from app.service.notice_service import NoticeService, get_notice_service

# 회원 사이트용 공지 (로그인 없이 볼 수 있음)
router = APIRouter()


# 1. 공지 목록 (GET /notices)
@router.get("", summary="공지 목록", response_model=ApiResponseDTO[PageResponseDTO[NoticeListResponseDTO]])
async def get_notices(
    page: int = Query(1, ge=1, description="페이지 번호"),
    size: int = Query(10, ge=1, le=50, description="페이지당 개수"),
    keyword: str | None = Query(None, description="제목·내용 검색어"),
    service: NoticeService = Depends(get_notice_service)
):
    data = await service.get_notice_list(page, size, keyword)
    return ApiResponseDTO(success=True, message="공지 목록 조회 성공", data=data)


# 2. 공지 상세 (GET /notices/{notice_id}) - 조회수 +1
@router.get("/{notice_id}", summary="공지 상세", response_model=ApiResponseDTO[NoticeDetailResponseDTO])
async def get_notice(
    notice_id: int,
    service: NoticeService = Depends(get_notice_service)
):
    data = await service.get_notice_detail(notice_id, increase_view=True)
    return ApiResponseDTO(success=True, message="공지 상세 조회 성공", data=data)
